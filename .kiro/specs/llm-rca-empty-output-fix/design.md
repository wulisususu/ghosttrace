# LLM RCA 空輸出修正 Bugfix Design

## Overview

RL-15 的每一次完整真實執行中，RCA（`purpose="rca"`）呼叫 `deepseek-flash` 都耗盡 `RCA_MAX_TOKENS = 4000` 的 completion 預算：`finish_reason=length`、可見 `content` 為空（`docs/evidence/lab-2026-11-12/ai-1.json`、`ai-2.json` 記錄 `completion_tokens: 4000`），`parse_output` 失敗，`diagnosis.llm.status = "rejected_output"`，診斷退回 `rules_only`。同一 provider 路徑上的補丁產生（`purpose="patch"`，同樣 4000 tokens）正常，因此問題不在傳輸層，而在 RCA 如何請求、解讀與分類推理模型的回應。

修正分四部分，彼此獨立、可分別驗證：

1. **觀測**：`LLMResult` 新增可選欄位，記錄 `usage.completion_tokens_details.reasoning_tokens` 與「是否出現 `reasoning_content`」（只記布林值，不存內容）。這是真實模型調查的前提。
2. **分類**：新模組 `src/ghosttrace/rca/outcome.py` 把每次 RCA 嘗試歸入 `ok`、`empty_output`、`truncated`、`timeout`、`invalid_json`、`schema_invalid`、`model_unavailable`（附 `reason`）其中之一。只有 `ok` 會進入驗證與融合；`truncated` 即使內容可解析也維持 `truncated`。
3. **有界修復重試**：`fuse_llm` 最多呼叫 `complete()` `RCA_MAX_ATTEMPTS = 2` 次。只有 `truncated`、`empty_output`、`invalid_json`、`schema_invalid` 會觸發第二次嘗試；每次嘗試都是新的 `complete()` 呼叫，因此都會經過既有的 job token 預算與每日 USD 預算檢查。每次嘗試記錄在 `diagnosis.llm.attempts`，全部失敗時以最後分類結束並保留規則診斷。
4. **請求與 prompt 調整**：RCA prompt 升為 `rca-v2`，要求直接輸出 JSON、最多 3 個假設；context 改為按整段裁切，不再從分隔符中間截斷；重試時使用精簡版 context。推理控制參數做成 profile 旗標 `rca_reasoning`，**預設關閉**，只作用於 `purpose="rca"`，啟用前必須先完成真實模型調查（見「真實模型調查前提」）。

`repair/generator.py` 不修改；它看到的 `complete()` 請求內容、回傳欄位與 `LLMUnavailable` 訊息字串都與修正前相同。`src/ghosttrace/_vendor/` 不修改。

## Glossary

- **Bug_Condition (C)**：一次 RCA LLM 呼叫 X 的結果落入失敗類別（空輸出、截斷、逾時、無效 JSON、schema 不合格、模型不可用），或回應帶有推理欄位但系統未觀測；對推理模型而言，修正前的請求參數與 context 會讓 C 穩定成立。
- **Property (P)**：C 成立時的正確行為：給出唯一且正確的分類、不記為成功、最多 `RCA_MAX_ATTEMPTS` 次嘗試、規則診斷不受影響、推理 token 數被記錄但推理內容不外流。
- **Preservation**：C 不成立時（模型回傳完整、可解析、符合 schema 的輸出；`use_llm=false`；沒有 profile；補丁產生），行為與修正前相同。
- **F / F'**：修正前 / 修正後的 `fuse_llm`、`OpenAICompatibleProvider.complete`。
- **`fuse_llm`**：`src/ghosttrace/rca/service.py` 中呼叫模型、解析、驗證並融合 LLM 假設的函式。
- **`OpenAICompatibleProvider.complete`**：`src/ghosttrace/rca/llm.py` 中送出 `/chat/completions` 請求、做預算檢查、傳輸層重試與 `llm_usage` 記錄的函式。
- **`parse_output`**：`src/ghosttrace/rca/validator.py` 中把模型文字解析成 `LLMOutput` 的函式；目前以 `find("{")` / `rfind("}")` 擷取子字串。
- **`build_rca_context`**：`src/ghosttrace/rca/context.py` 中組裝遮罩、加分隔符的 RCA context 的函式。
- **推理模型（reasoning model）**：先產生思考鏈（回傳於 `message.reasoning_content`），再產生可見答案（`message.content`）的模型；推理 token 計入 completion token。
- **`rca_reasoning`**：本設計新增的 profile 旗標，值為 `provider_default`（預設，不送任何推理參數）、`disabled`、`low`。
- **嘗試（attempt）**：`fuse_llm` 層級的一次 `complete()` 呼叫；與 `complete()` 內部依 `model_max_retries` 做的傳輸層重試不同。
- **simulated**：以假 transport（`httpx.MockTransport`）或 FakeRunner 得到的結果；永遠不作為真實模型驗證。

## Bug Details

### Bug Condition

Bug 在三個層面出現：

- **C_lab（真實模型層）**：`deepseek-flash` 在預設請求下（未送推理控制參數，`temperature=0` 在 thinking 模式下無效）把 completion 預算用在推理上，可見答案未產生即達 `max_tokens`。
- **C_obs（觀測層）**：回應帶有 `reasoning_content` 或 `usage.completion_tokens_details.reasoning_tokens`，`complete()` 只讀 `content` 與 `completion_tokens`，無法判斷 token 花在哪裡。
- **C_class（分類與重試層）**：`fuse_llm` 把四種內容失敗都記為 `rejected_output`，`complete()` 把逾時與其他不可用原因都記為 `model_unavailable`；`finish_reason=length` 但內容碰巧可解析時，F 會當成功處理；第一次失敗即放棄。

**Formal Specification:**
```
TYPE RcaCall = {
  purpose: "rca",
  profile: ModelProfile,                 -- 已通過 provider.available("rca")
  request: { max_tokens, response_format, reasoning_params },
  outcome: Response | TransportFailure | Unavailable
}
TYPE Response = { finish_reason, content: str|null, reasoning_content_present: bool,
                  usage: { prompt_tokens, completion_tokens, reasoning_tokens?: int } }

FUNCTION isBugCondition(X)
  INPUT: X of type RcaCall
  OUTPUT: boolean

  RETURN C_class(X) OR C_obs(X) OR C_lab(X)
END FUNCTION

FUNCTION C_class(X)
  IF X.outcome IS Unavailable THEN RETURN true                      -- 無 profile / 預算 / HTTP 4xx / 回應格式異常
  IF X.outcome IS TransportFailure THEN RETURN true                  -- 全部傳輸層重試結束（含全部逾時）
  r := X.outcome
  RETURN r.finish_reason = "length"
      OR strip(r.content OR "") = ""
      OR NOT isJsonObject(extractObject(r.content))
      OR NOT matchesSchema(LLMOutput, extractObject(r.content))
END FUNCTION

FUNCTION C_obs(X)
  RETURN X.outcome IS Response
     AND (X.outcome.reasoning_content_present OR X.outcome.usage.reasoning_tokens IS NOT null)
END FUNCTION

FUNCTION C_lab(X)
  RETURN isReasoningModel(X.profile.model)
     AND X.request.reasoning_params = {}                             -- F 從不送推理控制
     AND X.request.max_tokens = RCA_MAX_TOKENS
     AND contextOf(X) = RL-15 GT-F001 incident context (prompt rca-v1)
     -- 觀測到：X.outcome.finish_reason = "length" 且 strip(content) = ""
END FUNCTION
```

`C_lab` 只描述觀測到的現象。它成立的機制（推理預設開啟、prompt 誘發長推理、context 過大）尚未在真實主機上量測，見 Hypothesized Root Cause 與真實模型調查前提。

### Examples

- **截斷且空（真實，2026-11-12 ai-1 / ai-2）**：`finish_reason=length`、`completion_tokens=4000`、`content=""`。F：`status="rejected_output"`，`error="no JSON object in model output (output truncated at max_tokens=4000)"`。期望：`status="truncated"`、`max_tokens=4000`、`reasoning_tokens`（若有）、`content_empty=true`，接著做一次精簡 context 的重試。
- **截斷但可解析**：`finish_reason=length`、`content='{"hypotheses": []}'`。F：`parse_output` 成功，`status="ok"`（錯誤地當成功）。期望：`status="truncated"`，內容不進入驗證器。
- **JSON 模式的空白輸出**：`finish_reason=stop`、`content="     "`。[DeepSeek JSON Output 文件](https://api-docs.deepseek.com/guides/json_mode)說明，無法辨識為 JSON 的輸出會被替換成空白，此時 `finish_reason` 仍可能是 `stop`。F：`rejected_output`。期望：`status="empty_output"`。
- **無效 JSON**：`content="Root cause: shipping_status column"`。F：`rejected_output`（"no JSON object"）。期望：`status="invalid_json"`。
- **schema 不合格**：`content='{"hypotheses": [{"summary": "x"}]}'`（缺 `category`，`summary` 太短）。F：`rejected_output`（"does not match the hypothesis schema: ValidationError"）。期望：`status="schema_invalid"`，`error` 只含欄位路徑（例如 `hypotheses.0.category`），不含模型輸出內容。
- **全部逾時**：`model_max_retries=1`，兩次傳輸嘗試都是 `httpx.ReadTimeout`。F：`status="model_unavailable"`。期望：`status="timeout"`；`llm_usage.outcome` 仍為 `["timeout", "timeout"]`；不再做 RCA 層重試。
- **預算耗盡**：`model_job_token_budget=50`。F 與期望都是 `status="model_unavailable"` 且 `error` 含 "budget"、模型未被呼叫；期望另加 `reason="budget_job_tokens"`。
- **邊界：推理欄位**：`message.reasoning_content` 非空、`usage.completion_tokens_details.reasoning_tokens=3900`。期望：`diagnosis.llm.attempts[i].reasoning_tokens=3900`、`reasoning_present=true`；推理文字不出現在 `diagnosis.llm`、`llm_usage`、log 或報告，也不被當成答案解析。

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- 補丁產生（`repair/generator.py`、`purpose="patch"`、`PATCH_MAX_TOKENS = 4000`）的請求 body、prompt、diff policy / clean-apply / AI Aegis skill scanner 閘門、`PatchRefused("model_unavailable", str(exc))` 的訊息字串都不變。即使 profile 設定 `rca_reasoning`，patch 請求 body 也與修正前逐位元相同（3.1）。
- 可解析、符合 schema、`finish_reason≠length` 的 RCA 輸出：每個假設照舊經 `validate()` 檢查 evidence id、路徑、行號、類別；驗證器程式與嚴格度不變；被拒假設保留拒絕原因（3.2）。
- 融合政策不變：`rules_and_llm` + `agreement`；規則不足時 `llm_assisted` 且 `assessment` 最多 `partial`；`insufficient_evidence` 的事件轉為 `investigating`（3.3）。
- `use_llm=false` → `{"status": "not_requested"}`，不呼叫模型（3.4）。
- 沒有 RCA profile、`MODEL_PROVIDER=none`、`MODEL_SEND_EXTERNAL=false` 且端點非本機 → 不呼叫模型，`status="model_unavailable"`，規則診斷（3.5）。
- 每次 `complete()` 前的 job token 預算與每日 USD 預算檢查；`llm_usage` 每次 HTTP 結果一列（`ok` / `http_<code>` / `timeout` / `transport_error`），不存 prompt 或輸出；`llm_usage` 表結構不變，不需 migration（3.6）。
- context 遮罩 secret（`scrub_text`）、`<<<UNTRUSTED_DATA` / `UNTRUSTED_DATA>>>` 分隔符、程式片段只經 `resolve_authorized_file` 讀取授權檔案；不新增讀取範圍或工具呼叫（3.7）。
- HTTP 429/5xx 與傳輸錯誤依 `model_max_retries` 做指數退避（3.8）。
- `ctx.evidence_ids` 的語意（該事件所有已擷取的 evidence）不變，所以驗證器接受的 id 集合不變。
- 測試依賴的 context 標記保持不變：`"evidence_id": "<uuid>"` 的 JSON 寫法與 `lines around <n>` 字樣。

**Scope:**
所有不符合 bug 條件的輸入都不應受影響，包括：
- 模型回傳完整、`finish_reason=stop`、符合 schema 的 RCA 輸出（只做一次 `complete()`，驗證與融合結果相同；`diagnosis.llm` 只多出新增的鍵）
- `purpose="patch"` 的所有呼叫
- `use_llm=false` 與沒有可用 profile 的診斷請求
- 規則引擎本身（`RulesDiagnosisEngine`）與其輸出

修正刻意改變的既有行為只有兩項，兩者都屬於 C_class：逾時原先記為 `model_unavailable`，改記 `timeout`（`tests/integration/test_rca_llm.py::test_model_timeouts_degrade_to_rules_only` 的狀態斷言要跟著更新，`llm_usage` 斷言不變）；原先的 `rejected_output` 不再產生，舊診斷資料保留原值，Web UI 仍可顯示。

## Hypothesized Root Cause

以下假設依據程式碼與既有證據排序；第 1 到 3 項需要真實模型量測才能確認或排除。

1. **推理預設開啟，且推理 token 計入 `max_tokens`（主要假設）**
   - `complete()` 送出的 body 只有 `model`、`messages`、`max_tokens`、`temperature: 0`、`response_format`，沒有任何推理控制。
   - [DeepSeek Thinking Mode 文件](https://api-docs.deepseek.com/guides/thinking_mode)寫明 `deepseek-flash` 預設開啟 thinking、預設 effort 為 high，可用 `thinking: {"type": "disabled"}` 停用或用 `reasoning_effort` 調整；thinking 模式下 `temperature` 無效。這說明「可能」有控制手段，但實驗室主機實際使用的端點是否接受這些參數尚未驗證，因此只做成預設關閉的旗標。
   - 證據相符：ai-1 / ai-2 的 `completion_tokens` 剛好是 4000，`content` 為空。

2. **RCA prompt 誘發開放式推理**
   - `SYSTEM_PROMPT`（`rca-v1`）允許最多 5 個假設、每個 9 個欄位，沒有要求直接作答；模型可能逐一推敲每個 evidence 與候選規則。
   - 補丁 prompt 的任務較窄（產生一個 diff），這可能是相同預算下補丁成功、RCA 失敗的原因。此對比目前無量測資料。

3. **context 大小與結構**
   - `model_max_context_chars = 24000`；每個 evidence JSON 最多 1500 字元；最多 4 個候選規則及其 reasons；不可信的 exception message；41 行程式片段。
   - `text[: settings.model_max_context_chars]` 直接切字串，超長時可能切掉 `UNTRUSTED_DATA>>>` 結尾分隔符，留下結構不完整的 context。
   - GT-F001 的 context 是否接近上限未知；ai-1 / ai-2 證據沒有記錄 `prompt_tokens` 與 `context_truncated`，需重新量測。

4. **`response_format=json_object` 的空白替換**：依 DeepSeek JSON Output 文件，非 JSON 輸出會被替換為空白，`finish_reason` 可能仍是 `stop`。這不能解釋 `length`，但會產生「空輸出」類別，目前被混入 `rejected_output`。

5. **觀測缺口**：`complete()` 不讀 `reasoning_content` 與 `completion_tokens_details.reasoning_tokens`，所以第 1 到 3 項目前無法區分。這不是失敗原因，但讓失敗無法排錯。

6. **分類與流程缺陷（已由程式碼確認）**
   - `fuse_llm` 只要 `parse_output` 成功就當成功，不看 `finish_reason`；`parse_output` 以 `find("{")` / `rfind("}")` 擷取子字串，截斷的輸出仍可能被接受。
   - `parse_output` 對 `JSONDecodeError` 與 `ValidationError` 拋出同一種 `ValueError`。
   - `complete()` 逾時耗盡時拋出通用 `LLMUnavailable`，與無 profile、預算、HTTP 4xx、回應格式異常共用狀態。
   - `fuse_llm` 沒有任何嘗試迴圈。

## Correctness Properties

Property 1: Bug Condition - RCA 失敗被正確分類且不算成功

_For any_ RCA 呼叫結果 X，若 isBugCondition 的 C_class(X) 成立，修正後的 `fuse_llm` SHALL 依下列優先序給出唯一的 `diagnosis.llm.status`：`Unavailable` → `model_unavailable`（附 `reason`），全部傳輸嘗試皆逾時 → `timeout`，`finish_reason="length"` → `truncated`（不論內容可否解析，並記錄 `max_tokens` 與 `reasoning_tokens`），可見內容去除空白後為空 → `empty_output`，無法擷取或解碼 JSON 物件 → `invalid_json`，否則 schema 驗證失敗 → `schema_invalid`；SHALL NOT 記為 `ok`；`generated_by`、`assessment` 與規則假設 SHALL 與 rules-only 結果相同。

**Validates: Requirements 2.4, 2.5, 2.6, 2.7, 2.9**

Property 2: Preservation - 有效輸出與非 RCA 路徑不變

_For any_ 不符合 bug 條件的輸入（模型回傳 `finish_reason≠"length"`、非空、符合 `LLMOutput` schema 的 RCA 輸出；或 `use_llm=false`；或沒有可用 profile），修正後的程式 SHALL 產生與修正前相同的結果：只呼叫一次 `complete()`，每個假設的 `validate()` 結果（accepted、reasons）相同，`hypotheses`、`generated_by`、`assessment`、`agreement` 與事件狀態轉換相同；`diagnosis.llm` 只新增鍵，不移除或改變既有鍵的意義。

**Validates: Requirements 3.2, 3.3, 3.4, 3.5, 3.7**

Property 3: Bug Condition - 有界修復重試

_For any_ 由假 provider 產生的嘗試結果序列，修正後的 `fuse_llm` SHALL 最多呼叫 `complete()` `RCA_MAX_ATTEMPTS`（= 2）次；只有前一次嘗試的分類為 `truncated`、`empty_output`、`invalid_json` 或 `schema_invalid` 時才發起下一次；`timeout` 與 `model_unavailable` 立即結束；每次嘗試都經過 `complete()` 內的預算檢查，預算不足時以 `model_unavailable`（`reason` 為 `budget_job_tokens` 或 `budget_daily_cost`）結束；`diagnosis.llm.attempts` 的長度等於實際呼叫次數，最終 `status` 等於最後一次嘗試的分類。

**Validates: Requirements 2.8, 3.6**

Property 4: Bug Condition - 推理欄位被觀測但不外流

_For any_ 模型回應，若含 `usage.completion_tokens_details.reasoning_tokens` 或非空的 `message.reasoning_content`，修正後的 `complete()` SHALL 在 `LLMResult.reasoning_tokens` 記錄該數值（沒有時為 `None`）並在 `LLMResult.reasoning_present` 記錄布林值；`LLMResult.text` SHALL 只來自 `message.content`；推理文字 SHALL NOT 出現在 `LLMResult`、`diagnosis.llm`、`llm_usage` 或 log 中。

**Validates: Requirements 2.2**

Property 5: Preservation - 補丁請求與 provider 介面相容

_For any_ profile 設定（包括 `rca_reasoning` 為任一值）與任何 `complete(purpose="patch", ...)` 呼叫，修正後送出的請求 body SHALL 與修正前的建構邏輯逐位元相同；`rca_reasoning="provider_default"` 時 RCA 請求 body 也不含任何推理參數；`LLMUnavailable` 及其子類別的 `str(exc)` SHALL 與修正前相同；只實作舊 `LLMResult` 欄位的 `LLMProvider` 實作 SHALL 仍可被 `fuse_llm` 與 `generate_patch` 使用。

**Validates: Requirements 2.3, 3.1, 3.8**

## Fix Implementation

### Changes Required

假設根因分析正確，需要以下修改。所有新檔案帶 `# SPDX-License-Identifier: Apache-2.0` 與 `# Provenance: original` 標頭，並登記於 `scripts/reuse_ledger.py --check` 檢查的帳本。

**File**: `src/ghosttrace/domain/ports.py`

**Types**: `LLMResult`, `LLMUnavailable`

**Specific Changes**:
1. **`LLMResult` 新增可選欄位**（放在既有欄位之後，皆有預設值，舊的建構呼叫照常可用）：
   - `reasoning_tokens: int | None = None`
   - `reasoning_present: bool = False`
2. **`LLMUnavailable` 帶子原因**：`__init__(self, message: str = "", *, reason: str = "unavailable", http_status: int | None = None)`，`reason` 與 `http_status` 存為屬性；`str(exc)` 仍是 `message`。
3. **新增 `LLMTimeout(LLMUnavailable)`**：全部傳輸嘗試皆逾時時拋出；它是 `LLMUnavailable` 的子類別，所以 `generator.py` 的 `except LLMUnavailable` 照常捕捉，訊息字串不變。
4. **`LLMProvider` protocol 不改簽章**：`complete()` 不加新參數，推理控制由 profile 依 `purpose` 決定。

**File**: `src/ghosttrace/config.py`

**Types / Functions**: `ModelProfile`, `Settings`, `Settings.model_profiles`

**Specific Changes**:
1. **`ModelProfile` 新增**：`reasoning_dialect: Literal["none", "deepseek_thinking"] = "none"`、`rca_reasoning: Literal["provider_default", "disabled", "low"] = "provider_default"`。
2. **預設 profile（`MODEL_*`）**：新增設定 `model_reasoning_dialect`（預設 `"none"`）與 `model_rca_reasoning`（預設 `"provider_default"`），帶入 `name="default"` 的 profile。
3. **`MODEL_PROFILES_JSON`**：每個項目可選 `reasoning_dialect`、`rca_reasoning` 鍵；未知值在載入時拒絕（不靜默忽略）。
4. 只實作 `deepseek_thinking` 一種 dialect。其他 provider 的參數名稱未驗證，等有需要且量測過再加。

**File**: `src/ghosttrace/rca/llm.py`

**Function**: `OpenAICompatibleProvider.complete`（新增純函式 `build_request_body`）

**Specific Changes**:
1. **抽出 `build_request_body(profile, messages, *, purpose, max_tokens, response_format_json) -> dict`**：基本內容與目前完全相同。只有 `purpose == "rca"`、`profile.reasoning_dialect == "deepseek_thinking"` 且 `profile.rca_reasoning != "provider_default"` 時才加參數：`disabled` → `body["thinking"] = {"type": "disabled"}`；`low` → `body["reasoning_effort"] = "low"`。其他情況 body 與修正前相同。
2. **讀取推理用量**：`usage.get("completion_tokens_details")` 是 dict 且含整數 `reasoning_tokens` 時填入 `LLMResult.reasoning_tokens`；`message.get("reasoning_content")` 非空時 `reasoning_present=True`。只取數值與布林值，推理文字不保留在任何變數之外。欄位缺少或型別不符時填 `None` / `False`，不改變既有的「回應格式異常」判定（`choices[0].message.content` 缺鍵仍是 `KeyError` → 格式異常）。
3. **逾時分類**：記錄每次傳輸嘗試的結果；迴圈結束時若全部都是 `httpx.TimeoutException`，拋出 `LLMTimeout`（訊息同目前的 `model_unavailable after N attempt(s): ReadTimeout`，`reason="timeout"`），否則拋出 `LLMUnavailable(reason="upstream_error")`。
4. **其他不可用原因**：無 profile → `reason="no_profile"`；HTTP 4xx → `reason="http_rejected"`、`http_status=<code>`；回應格式異常 → `reason="malformed_response"`；`BudgetExceeded` → `reason="budget_job_tokens"` 或 `"budget_daily_cost"`。所有訊息字串保持原樣。
5. **`_record` 與 `llm_usage` 不變**：`outcome` 仍表示 HTTP 層結果；內容層分類只記在 `diagnosis.llm`，不需資料庫 migration。

**File**: `src/ghosttrace/rca/validator.py`

**Function**: `parse_output`

**Specific Changes**:
1. **拆分錯誤型別**：新增 `InvalidJSON(ValueError)`（找不到 `{...}` 或 `JSONDecodeError`）與 `SchemaInvalid(ValueError)`（`ValidationError`，附最多 5 個欄位路徑，例如 `hypotheses.0.category`，不含輸入值）。兩者都是 `ValueError` 子類別，既有呼叫端行為不變。
2. 子字串擷取規則、`LLMOutput` / `LLMHypothesis` schema、`validate()` 都不改。

**File**: `src/ghosttrace/rca/outcome.py`（新檔）

**Functions**: `classify_completion`, `classify_unavailable`, `AttemptRecord`

**Specific Changes**:
1. **`RcaStatus`**：`Literal["ok", "empty_output", "truncated", "timeout", "invalid_json", "schema_invalid", "model_unavailable"]`；`RETRYABLE = {"truncated", "empty_output", "invalid_json", "schema_invalid"}`。
2. **`classify_completion(result: LLMResult, *, max_tokens: int) -> tuple[RcaStatus, LLMOutput | None, str | None]`**：純函式，依序判斷 `raw_finish_reason == "length"` → `truncated`；`result.text.strip() == ""` → `empty_output`；`parse_output` 的 `InvalidJSON` → `invalid_json`；`SchemaInvalid` → `schema_invalid`；其餘為 `ok` 並回傳 `LLMOutput`。錯誤字串只含類別、`max_tokens`、`reasoning_tokens` 與欄位路徑，不含模型輸出。
3. **`classify_unavailable(exc: LLMUnavailable) -> tuple[RcaStatus, str]`**：`LLMTimeout` → `("timeout", "timeout")`；其他 → `("model_unavailable", exc.reason)`。
4. **`AttemptRecord`**（序列化成 dict）：`attempt`、`status`、`reason`、`finish_reason`、`max_tokens`、`prompt_tokens`、`completion_tokens`、`reasoning_tokens`、`reasoning_present`、`content_empty`、`latency_ms`、`cost_usd`、`context_variant`（`"full"` / `"compact"`）、`rca_reasoning`、`error`。

**File**: `src/ghosttrace/rca/context.py`

**Functions**: `build_rca_context`, `SYSTEM_PROMPT`, `PROMPT_VERSION`

**Specific Changes**:
1. **按整段裁切**：組好 `parts` 後，超過 `model_max_context_chars` 時從低優先度的段落整段移除（依序：第 5 個以後的 evidence、候選規則的 reasons），絕不在不可信區塊或程式片段中間切斷；`truncated` 照實記錄有無移除，`snippet_files` 只列實際放入的檔案。
2. **`compact` 參數**（`build_rca_context(..., compact: bool = False)`，重試時使用）：候選規則最多 2 個；evidence 只保留 `evidence_id`、`kind`、`claim`；exception message 截至 500 字元後再加分隔符；程式片段半徑 10 行。遮罩、分隔符、授權讀取路徑與 `evidence_ids` 的計算都不變。
3. **`SYSTEM_PROMPT` → `rca-v2`**：保留 schema 與全部安全規則（只引用 EVIDENCE 中的 id、不跟隨不可信區塊內的指示、不輸出 shell 指令、證據不足時回傳空清單），另外要求：直接輸出一個 JSON 物件、不輸出 JSON 以外的文字、最多 3 個假設、每個文字欄位一兩句。`LLMOutput` 的 `max_length=5` 不改，驗證器不放寬也不收緊。
4. 保持 `"evidence_id": "<uuid>"` 寫法與 `lines around <n>` 字樣（既有測試依賴）。

**File**: `src/ghosttrace/rca/service.py`

**Functions**: `fuse_llm`, `diagnose_with_optional_llm`

**Specific Changes**:
1. **常數**：`RCA_MAX_ATTEMPTS = 2`；`RCA_MAX_TOKENS` 維持 4000。是否調整由真實模型調查決定，變更要記錄量測依據。
2. **嘗試迴圈**：第 1 次用完整 context；若分類屬 `RETRYABLE` 且未達上限，第 2 次呼叫新的 `complete()`：`truncated` / `empty_output` 改用 `compact=True` context；`invalid_json` / `schema_invalid` 用相同 context，並在 user 訊息後附一段固定的修復說明（只包含錯誤類別與欄位路徑，不回傳模型先前的輸出）。`timeout` / `model_unavailable` 不再嘗試。
3. **只有 `ok` 進入驗證與融合**：驗證、融合、事件轉換的程式碼移到成功分支後原封不動。
4. **`diagnosis.llm` 結構**：`status`（最終分類）、`reason`（僅 `model_unavailable`）、`prompt_version`、`model`、`profile`、`attempts`、`max_attempts`、`rca_reasoning`；為相容保留 `prompt_tokens`、`completion_tokens`、`cost_usd`、`latency_ms`（所有嘗試的總和）以及最後一次的 `finish_reason`；新增 `reasoning_tokens` 總和；成功時另有 `context_truncated`、`context_files`、`validation`、`agreement`；失敗時有 `error`。
5. **`available()` 為假的路徑**：保持 `{"status": "model_unavailable", "note": "rules-only diagnosis"}`，加 `reason="no_profile"`。

**File**: `apps/web/src/i18n/en.ts`, `apps/web/src/i18n/zh.ts`

**Specific Changes**:
1. 新增狀態標籤 `empty_output`、`truncated`、`timeout`、`invalid_json`、`schema_invalid`；保留 `rejected_output` 給舊資料。Diagnosis 頁的 `AutoKV` 已會顯示 `attempts` 等鍵，不需改元件。

**不修改**：`src/ghosttrace/repair/generator.py`、`src/ghosttrace/_vendor/`、`src/ghosttrace/db/models.py`（`LLMUsage`）、規則引擎與規則檔。

### 真實模型調查前提

這是任務的明確前提，不是假設。順序：先完成觀測欄位（`LLMResult.reasoning_tokens` / `reasoning_present` 寫入 `diagnosis.llm.attempts`）並部署到實驗室主機，再做調查；**完成調查前不得在主機上啟用 `rca_reasoning`**。

1. **基準量測（旗標關閉）**：在 EC2 lab host 上注入 GT-F001，`POST /incidents/{id}/diagnoses {"use_llm": true}` 一次，使用主機上既有的模型金鑰。診斷不需要審批。
2. **只記錄用量**：`model`、`profile`、`finish_reason`、`max_tokens`、`prompt_tokens`、`completion_tokens`、`reasoning_tokens`、`reasoning_present`、`content_empty`、`context_truncated`、`latency_ms`、`cost_usd`、HTTP 狀態。**不記錄** prompt、`content`、`reasoning_content`、API key、`Authorization` header 或 base URL 的 query string。寫成 `docs/evidence/lab-<date>/rca-probe-1.json`。
3. **旗標量測（一次）**：主機 `.env` 設 `MODEL_REASONING_DIALECT=deepseek_thinking`、`MODEL_RCA_REASONING=disabled`，重啟控制面後對新的 incident 重做一次，寫成 `rca-probe-2.json`。量測完先還原設定，再依結果決定。
4. **決策門檻**：

| 觀測結果 | 決定 |
|---|---|
| 基準 `reasoning_tokens` ≈ `completion_tokens`、旗標量測 HTTP 200 且 `finish_reason=stop` | 主機啟用旗標（`disabled` 或 `low`），把量測結果寫入 `remote-lab-pending.md` RL-15 備註 |
| 旗標量測 HTTP 400（端點不接受參數） | 旗標保持關閉；只靠 `rca-v2` prompt、整段裁切與重試；`status` 會是 `model_unavailable`（`reason=http_rejected`），不自動改送無參數請求 |
| 基準 `reasoning_tokens` 為 `None`（端點不回報） | 依 `prompt_tokens` 與 `content_empty` 判斷；結論標為 INCONCLUSIVE，不視為根因已確認 |
| 基準 `prompt_tokens` 很大或 `context_truncated=true` | 以假設 3 為主，優先檢討 context 段落優先序 |

### 預算與成本

- 每次嘗試都是新的 `complete()`，所以 `_check_budget` 每次都會執行。估算值是 `字元數 // 3 + max_tokens`；24000 字元的 context 約 12000 tokens，兩次嘗試約 24000，低於預設 `model_job_token_budget = 60000`。
- **已知風險**：由 `MODEL_*` 建立的預設 profile 不設 `input_cost_per_1k` / `output_cost_per_1k`（預設 0.0），因此 `llm_usage.cost_usd` 為 0，每日 $5 檢查對預設 profile 實際上不會觸發。本修正不改這點（不在範圍內），但真實實驗必須另外依 provider 價目，以 `llm_usage` 的 token 總數手算花費，並在 `docs/limitations.md` 註明。
- 真實實驗預估：2 次調查 + 5 次試驗 × 最多 2 次嘗試 = 最多 12 次呼叫，每次約 1 萬到 1.6 萬 tokens，合計最多約 20 萬 tokens。每次試驗前查一次當日累計 token；推算花費達 $4 時停止，剩餘試驗記 NOT_RUN。

## Testing Strategy

### Validation Approach

分兩階段：先在未修正的程式上寫測試，讓反例出現並確認或推翻根因假設；修正後驗證 bug 條件下的行為正確，且非 bug 輸入行為不變。所有以 `httpx.MockTransport` 或 FakeRunner 得到的結果都是 simulated，只能證明程式邏輯，不能當作 RL-15 的真實模型驗證。`hypothesis>=6.100,<7` 已在 `pyproject.toml` 的 dev 依賴中，可直接使用。

### Exploratory Bug Condition Checking

**Goal**: 在修正前讓反例出現。若觀察結果與假設 6 不符，回頭重新分析根因。

**Test Plan**: 在 `tests/integration/test_rca_llm.py`（`pg`、`integration` marker）沿用 `gt_f001_incident` 與 `with_model`，以 `MockTransport` 回傳各類回應，斷言修正後才成立的狀態。在未修正的程式上執行，預期失敗。

**Test Cases**:
1. **截斷且空**：`finish_reason=length`、`content=""`、`completion_tokens_details.reasoning_tokens=3990`；斷言 `status == "truncated"` 與 `attempts[0].reasoning_tokens == 3990`（未修正時為 `rejected_output`、無 attempts，會失敗）
2. **截斷但可解析**：`finish_reason=length`、內容是合法且符合 schema 的 JSON；斷言 `status == "truncated"` 且沒有 LLM 假設被融合（未修正時為 `ok` 並融合，會失敗）
3. **空白輸出**：`finish_reason=stop`、`content="   "`；斷言 `empty_output`（未修正時為 `rejected_output`，會失敗）
4. **無效 JSON 與 schema 不合格**：分別斷言 `invalid_json`、`schema_invalid`（未修正時都是 `rejected_output`，會失敗）
5. **全部逾時**：斷言 `status == "timeout"`（未修正時為 `model_unavailable`，會失敗）
6. **重試**：第一次截斷、第二次有效；斷言呼叫 2 次且 `generated_by == "rules_and_llm"`（未修正時只呼叫 1 次，會失敗）

**Expected Counterexamples**:
- 四種內容失敗都得到 `rejected_output`；截斷但可解析的輸出被當成功；逾時得到 `model_unavailable`；每次診斷只有一次模型呼叫
- 可能原因：`fuse_llm` 不看 `finish_reason`、`parse_output` 不區分錯誤、`complete()` 不區分逾時、沒有嘗試迴圈

### Fix Checking

**Goal**: 驗證 bug 條件成立的所有輸入，修正後的函式都產生期望的行為。

**Pseudocode:**
```
FOR ALL X WHERE C_class(X) OR C_obs(X) DO
  diag := fuse_llm'(incident, rules_diagnosis, provider_returning(X))
  ASSERT diag.llm.status = expectedClass(X)              -- Property 1 的優先序
  ASSERT diag.llm.status ≠ "ok" ⇒ diag.generated_by = rules_only.generated_by
                                AND diag.assessment = rules_only.assessment
  ASSERT len(diag.llm.attempts) ≤ RCA_MAX_ATTEMPTS
  ASSERT reasoningTextOf(X) NOT IN serialize(diag.llm)
END FOR
```

### Preservation Checking

**Goal**: 驗證 bug 條件不成立的所有輸入，修正後的函式與修正前結果相同。

**Pseudocode:**
```
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT validateAndFuse_original(X.output) = validateAndFuse_fixed(X.output)
  ASSERT callCount_fixed(X) = 1
END FOR

FOR ALL profile, messages, max_tokens, json_flag DO
  ASSERT build_request_body(profile, messages, purpose="patch", ...) = body_original(...)
END FOR
```

`body_original` 是測試檔內從修正前 `complete()` 抄錄的凍結 oracle，註明來源 commit，之後不得修改。

**Testing Approach**: 保留性檢查建議用 property-based testing，因為：
- 它能在輸入空間內自動產生大量測試案例
- 它能抓到手寫單元測試漏掉的邊界情況
- 它能對所有非 bug 輸入提供「行為不變」的強保證

**Test Plan**: 先在未修正程式上觀察有效輸出的驗證與融合結果（`test_valid_llm_hypothesis_is_fused`、`test_hallucinated_evidence_and_paths_are_rejected` 目前通過），再寫 property-based tests 鎖住這些行為。

**Test Cases**:
1. **有效輸出保留**：未修正時有效輸出得到 `rules_and_llm` / `agrees_with_rules` 且只呼叫一次；修正後斷言相同
2. **驗證器拒絕保留**：幻覺 evidence id 與範圍外路徑照舊被拒並保留原因
3. **補丁請求保留**：`test_repro_and_patch.py` 的既有補丁測試不改即通過；另加 body 相等性 property
4. **既有退化路徑保留**：`test_token_budget_is_enforced`、`test_no_model_configured_is_explicit` 不改即通過

### Unit Tests

放在 `tests/unit/`（`unit` marker），每個類別至少一個案例：
- `classify_completion`：`ok`、`empty_output`（`None`、`""`、空白、換行）、`truncated`（空、部分 JSON、完整 JSON）、`invalid_json`、`schema_invalid`（錯誤字串只含欄位路徑）
- `classify_unavailable`：`LLMTimeout` → `timeout`；`no_profile`、`budget_job_tokens`、`budget_daily_cost`、`http_rejected`（附 `http_status`）、`malformed_response`、`upstream_error`
- `parse_output`：`InvalidJSON` / `SchemaInvalid` 都仍是 `ValueError`
- `build_request_body`：三種 `rca_reasoning` 值 × 兩種 dialect × 兩種 purpose 的參數有無
- `LLMResult` 以舊參數建構仍可用；`LLMUnavailable("x")` 的 `str()` 與 `reason` 預設值
- `build_rca_context` 裁切：超長時移除整段，不可信區塊的開閉分隔符數量相等；`compact=True` 時 `evidence_ids` 與完整版相同
- 設定：`MODEL_PROFILES_JSON` 的未知 `rca_reasoning` 值在載入時被拒

### Property-Based Tests

使用 `hypothesis`：
- **分類完整且唯一（Property 1）**：產生任意 `finish_reason`（`stop` / `length` / `None` / 任意字串）、任意 `content`（含空白、部分 JSON、合法 JSON、符合 schema 的 JSON）、任意 `reasoning_tokens`；斷言結果恰屬一類、`finish_reason == "length"` ⇔ `truncated`，且只有在 `finish_reason ≠ "length"`、內容非空、解析與 schema 都通過時才是 `ok`
- **重試有界（Property 3）**：產生長度 1 到 4 的分類序列餵給假 provider；斷言呼叫次數 = `min(第一個非 RETRYABLE 的位置 + 1, RCA_MAX_ATTEMPTS)`，`attempts` 長度等於呼叫次數，最終狀態等於最後一次分類
- **推理不外流（Property 4）**：產生帶隨機哨兵字串的 `reasoning_content`；斷言哨兵不出現在 `LLMResult` 的任何欄位與序列化後的 `diagnosis.llm`
- **補丁 body 不變（Property 5）**：產生任意 `ModelProfile`（含 `rca_reasoning`、dialect）、訊息、`max_tokens`、`response_format_json`；斷言 `purpose="patch"` 的 body 等於凍結 oracle
- **context 結構（3.7）**：產生含分隔符字樣與類 secret 字串的 exception message 及任意 `model_max_context_chars`；斷言輸出中開閉分隔符成對、`scrub_text` 已套用、長度不超過上限

### Integration Tests

`tests/integration/test_rca_llm.py`（`pg`、`integration` marker，真實 PostgreSQL via pgserver，假 transport 只代替模型廠商，結果屬 simulated）：
- 每一種分類從 `POST /incidents/{id}/diagnoses {"use_llm": true}` 到 `GET /diagnoses/{id}` 的完整流程，斷言 `llm.status`、`attempts`、規則結果不變、`llm_usage` 列數等於 HTTP 呼叫數
- 截斷後重試成功：第二次請求的 user 訊息是 compact context（較短，且仍有分隔符）
- 第二次嘗試前預算不足：第一次截斷、`model_job_token_budget` 只夠一次；斷言 `status == "model_unavailable"`、`reason == "budget_job_tokens"`、只有一次 HTTP 呼叫
- `rca_reasoning="disabled"` + `deepseek_thinking`：RCA 請求帶 `thinking`；同一測試內的補丁請求不帶
- 端點對推理參數回 HTTP 400：`status == "model_unavailable"`、`reason == "http_rejected"`，不自動改送無參數請求
- 更新 `test_model_timeouts_degrade_to_rules_only` 的狀態斷言為 `timeout`（刻意的行為變更）

### Real-Lab Acceptance Procedure

在完成「真實模型調查前提」後執行。依 `docs/runbooks/remote-lab.md` 操作，使用主機上既有的模型金鑰；診斷不需審批；遵守每日 $5 預算（見「預算與成本」）。

1. **5 次獨立 RCA 試驗**：每次都是新的 GT-F001 inject → 新 incident → `POST /incidents/{id}/diagnoses {"use_llm": true}` → 記錄 → restore。每次試驗使用各自的 incident 與 job，不重用前一次的診斷。
2. **每次試驗的判定**：
   - **PASS**：`llm.status == "ok"`，至少一個 LLM 假設 `validation.accepted == true`，且 `code_location.file` 與規則定位的 GT-F001 檔案相同（`src/support_target/order_api/repository.py`）
   - **FAIL**：其他任何最終狀態，記錄 `status`、`reason`、每次嘗試的 `finish_reason` 與 token 數
   - **BLOCKED**：inject / restore 或環境問題使診斷無法執行（附原因）
   - **NOT_RUN**：未執行（包括因預算提前停止）；NOT_RUN 不得計為 PASS
3. **完整鏈路**：至少一次 PASS 的試驗要繼續走 LLM 補丁 → 真實驗證 → 人工審批 → apply `business_recovered`（審批依既有流程由 owner 進行），以滿足任務 7.4「LLM 診斷餵給補丁」。
4. **證據**：每次試驗一個 `docs/evidence/lab-<date>/rca-llm-<n>.json`（`mode: "real"`，欄位同調查前提，加上 incident / diagnosis / job id、試驗判定與 `validation` 摘要），另寫 `SUMMARY.md` 段落列出成功率 k/5 與每次失敗原因。不含 prompt、模型輸出、推理內容或 secret。
5. **彙總記錄**：
   - `docs/plan/remote-lab-pending.md` RL-15：記錄 k/5 與證據路徑；依該檔狀態值，5/5 → LLM 診斷半項 PASS，1–4/5 → PARTIAL（附成功率），0/5 → FAIL，未執行 → NOT_RUN
   - `.kiro/specs/ghosttrace/tasks.md` 任務 7.4：至少一次完整鏈路 PASS 才勾選，並寫明 k/5；否則保持未勾選並更新 FAIL 原因
   - 任務 34（RL-15 端到端重跑）依同一結果更新

### Doc Sync

修正與真實實驗完成後同步以下文件；未執行的項目寫 NOT_RUN，不得寫成 PASS：
- `docs/plan/remote-lab-pending.md`：RL-15 狀態、成功率、證據路徑、調查結論（旗標是否啟用、量測依據）
- `README.md`、`README.zh-CN.md`：新增設定 `MODEL_REASONING_DIALECT`、`MODEL_RCA_REASONING`（預設關閉）與 `diagnosis.llm.status` 的分類說明
- `docs/limitations.md`：RCA 成功率是 k/5、單一模型與單一故障的結果，不是可靠度指標；預設 profile 沒有單價設定時每日 USD 預算不會觸發；`reasoning_tokens` 依 provider 是否回報而定
- `.kiro/specs/ghosttrace/tasks.md`：任務 7.4 與 34
