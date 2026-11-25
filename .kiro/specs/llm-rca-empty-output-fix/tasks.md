# Implementation Plan

## Overview

依 bug condition 方法修正 RL-15 的 LLM RCA 失敗：先寫探索測試（未修正程式上預期失敗）與保留性 property 測試（未修正程式上預期通過），再分七步實作（觀測欄位 → 分類模組 → 不可用子原因與逾時 → 有界重試 → `rca-v2` prompt 與整段裁切 → 預設關閉的推理旗標 → Web 標籤），接著重跑兩組測試與 CI，最後在 EC2 lab host 做真實模型調查與 5 次試驗並同步文件。

## Notes

- 所有工作在開發分支 `fix/llm-rca-empty-output` 上進行，不直接提交到 `main`；每個任務（含每個子任務）各自一個 commit，commit 訊息註明任務編號（例如 `fix(rca): 3.2 classify RCA attempt outcomes`）。
- 不修改 `src/ghosttrace/_vendor/` 與 `src/ghosttrace/repair/generator.py`；每個 commit 前以 `git diff --stat main -- src/ghosttrace/_vendor src/ghosttrace/repair/generator.py` 確認為空。
- 新增的 Python 模組帶 `# SPDX-License-Identifier: Apache-2.0` 與 `# Provenance: original` 標頭，並通過 `uv run python scripts/reuse_ledger.py --check` 與 `uv run python scripts/reuse_ledger.py --check --scope core`。
- 以 `httpx.MockTransport`、假 provider 或 FakeRunner 得到的結果一律標為 simulated，不得當作 RL-15 的真實模型驗證。結果狀態只用 PASS / FAIL / NOT_RUN / BLOCKED（驗證另有 INCONCLUSIVE / FLAKY）；NOT_RUN 不得記為 PASS。
- Windows 本機在 LF 換行的 clone 上執行；本機結果僅供參考，GitHub Actions CI 全綠才是驗收依據。已知 Windows 本機差異（修正前即存在）：R10 不認 Windows 的堆疊路徑，GT-F001 規則評估為 `partial`，所以 `test_valid_llm_hypothesis_is_fused`、`test_hallucinated_evidence_and_paths_are_rejected`、`test_gt_f001_rules_diagnosis_locates_code` 只在 Linux CI 通過；新測試不斷言 `assessment == "supported"`。
- 2026-11-13 OWNER 補充：xfail 只能暫時使用，最終必須全部移除；新增任務 3.10（與單價無關的硬性 token / 請求次數上限，需求 2.11），在 3.4 之後執行；推理控制參數必須先在主機端點驗證相容性才可啟用。
- 任務 1 的探索測試在未修正程式上會失敗。先不加標記執行一次以記錄反例，再以 `@pytest.mark.xfail(strict=True, reason="llm-rca-empty-output-fix: bug condition")` 提交，讓分支 CI 保持可用；任務 3 的每一步移除「該步完成後已通過」案例的標記（strict xfail 在意外通過時會失敗，因此不能遺留）。
- 依賴：3.1–3.7 依序執行（3.3 的 `classify_unavailable` 依賴 3.2 的模組，3.4 依賴 3.2 / 3.3，3.6 的 oracle 改寫依賴任務 2）；任務 5 只能在任務 4 的 CI 全綠後於 EC2 lab host 執行；5.4 的核准與 apply 由 OWNER 執行。

## Tasks

- [x] 1. 撰寫 bug condition 探索測試（修正前）
  - 完成 `49e9af6`：15 個案例在未修正程式（`35e9a3d`）上全部 FAIL，反例與假設 6 相符（截斷但可解析被融合為 `ok`；四種內容失敗都是 `rejected_output`；逾時為 `model_unavailable`；沒有嘗試迴圈與推理欄位）；以 strict xfail 提交
  - 單元層的有界重試與推理不外流 property 放在 `tests/unit/test_rca_bug_condition.py`（不需資料庫），針對純函式 `rca.outcome.run_attempts` 與 `OpenAICompatibleProvider.complete`
  - **Property 1: Bug Condition** - RCA 失敗被正確分類且不算成功
  - **CRITICAL**：此測試在未修正的程式上 MUST FAIL，失敗即證明 bug 存在
  - **DO NOT** 在測試失敗時修改測試或程式碼
  - **NOTE**：此測試編碼的是期望行為，修正完成後通過即驗證修正
  - **GOAL**：讓反例浮現，確認或推翻設計中的 Hypothesized Root Cause 第 6 項
  - **Scoped PBT Approach**：bug 為確定性，將 property 限定在具體失敗案例上以確保可重現
  - 先建立分支 `fix/llm-rca-empty-output`
  - 檔案：`tests/integration/test_rca_llm.py`（`pg`、`integration` marker，沿用 `gt_f001_incident` 與 `with_model` fixture，以 `httpx.MockTransport` 代替模型廠商，真實 PostgreSQL via pgserver）
  - Bug 條件（設計 `isBugCondition` 的 `C_class` 與 `C_obs`）：`X.outcome` 為 `Unavailable` 或全部傳輸嘗試逾時，或 `finish_reason = "length"`，或 `strip(content) = ""`，或 `content` 擷取不到合法 JSON 物件，或不符 `LLMOutput` schema；或回應帶 `reasoning_content` / `usage.completion_tokens_details.reasoning_tokens`
  - 期望行為（設計 Property 1 優先序）：`model_unavailable`（附 `reason`）→ `timeout` → `truncated` → `empty_output` → `invalid_json` → `schema_invalid`；皆不為 `ok`，`generated_by`、`assessment` 與規則假設等同 rules-only
  - 案例（每案經 `POST /incidents/{id}/diagnoses {"use_llm": true}`）：
    - 截斷且空：`finish_reason=length`、`content=""`、`reasoning_tokens=3990` → 斷言 `llm.status == "truncated"`、`llm.attempts[0].reasoning_tokens == 3990`、`llm.attempts[0].max_tokens == 4000`
    - 截斷但可解析：`finish_reason=length`、合法且符合 schema 的 JSON → 斷言 `truncated` 且無 LLM 假設被融合
    - 空白輸出：`finish_reason=stop`、`content="   "` → `empty_output`
    - 無效 JSON：`content="Root cause: shipping_status column"` → `invalid_json`
    - schema 不合格：`content='{"hypotheses": [{"summary": "x"}]}'` → `schema_invalid`，`error` 只含欄位路徑（如 `hypotheses.0.category`），不含模型輸出
    - 全部逾時：`model_max_retries=1`、兩次 `httpx.ReadTimeout` → `timeout`，`llm_usage.outcome == ["timeout", "timeout"]`
    - 預算耗盡：`model_job_token_budget=50` → `model_unavailable`、`reason == "budget_job_tokens"`、未呼叫模型
  - 同檔加入 hypothesis property（設計 Property 3、Property 4 屬 bug 條件，一併在此探索）：
    - 有界重試：以假 provider 餵長度 1 到 4 的分類序列，斷言呼叫次數 = `min(第一個非 RETRYABLE 的位置 + 1, 2)`、`len(attempts)` 等於呼叫次數、最終 `status` 等於最後一次分類；具體反例「第一次截斷、第二次有效 → 呼叫 2 次且 `generated_by == "rules_and_llm"`」
    - 推理不外流：`reasoning_content` 帶隨機哨兵字串，斷言 `reasoning_present is True`，哨兵不出現在 `LLMResult` 任何欄位、序列化後的 `diagnosis.llm`、`llm_usage` 列與擷取的 log
  - 在未修正程式上執行：`uv run pytest -q tests/integration/test_rca_llm.py -k bug_condition`
  - **EXPECTED OUTCOME**：測試 FAIL（這是正確結果，證明 bug 存在）
  - 在本任務 commit 訊息與測試 docstring 記錄反例，例如：四種內容失敗都得到 `rejected_output`；截斷但可解析被當成 `ok` 並融合；逾時得到 `model_unavailable`；每次診斷只呼叫一次模型；`diagnosis.llm` 無 `attempts`、無 `reasoning_tokens`
  - 若觀察到的反例與假設 6 不符，停止並回報，重新分析根因
  - 記錄完反例後加上 strict xfail 標記再提交
  - _Requirements: 1.2, 1.4, 1.5, 1.6, 1.7, 1.8, 2.2, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9_

- [x] 2. 撰寫保留性 property 測試（修正前）
  - 完成：`tests/unit/test_llm_request_body.py`（凍結 oracle，來源 `35e9a3d`）、`tests/unit/test_rca_preservation.py`、整合測試 `test_preservation_*`，在未修正程式上通過（Linux 才成立的 `assessment` 斷言不放進新測試）
  - 撰寫 context 結構 property 時發現既有缺陷：`_untrusted` 只移除一次結尾分隔符，巢狀的 `UNTRUSTED_DATAUNTRUSTED_DATA>>>>>>` 會重新組成分隔符並提前關閉不可信區塊（prompt injection 路徑）。這屬 bug 條件，不是保留行為，已改為 `test_bug_condition_untrusted_block_cannot_be_closed_early`（strict xfail），在 3.5 修正
  - **Property 2: Preservation** - 有效輸出與非 RCA 路徑不變
  - **IMPORTANT**：遵循先觀察後斷言的方法
  - 非 bug 條件（`NOT isBugCondition`）：模型回傳 `finish_reason ≠ "length"`、非空、符合 `LLMOutput` schema 的 RCA 輸出；`use_llm=false`；沒有可用 profile；所有 `purpose="patch"` 呼叫
  - 先在未修正程式上觀察並記錄：
    - `test_valid_llm_hypothesis_is_fused`：`generated_by == "rules_and_llm"`、`agreement == "agrees_with_rules"`、呼叫一次
    - `test_hallucinated_evidence_and_paths_are_rejected`：幻覺 evidence id 與範圍外路徑被拒並保留原因
    - `test_token_budget_is_enforced`、`test_no_model_configured_is_explicit`、`use_llm=false` → `{"status": "not_requested"}` 且不呼叫模型
    - `tests/integration/test_repro_and_patch.py` 的補丁測試結果
  - 檔案：`tests/integration/test_rca_llm.py`（RCA 保留性）、`tests/unit/test_llm_request_body.py`（新檔，補丁 body oracle）
  - property 測試（`hypothesis`）：
    - 有效輸出保留：產生任意符合 schema 的假設組合（含範圍內與範圍外的 evidence id、路徑、行號），斷言每個假設的 `validate()` 結果（accepted、reasons）、`hypotheses`、`generated_by`、`assessment`、`agreement`、事件狀態轉換與觀察值相同，且 `complete()` 只被呼叫一次；`diagnosis.llm` 既有鍵的意義不變（只允許新增鍵）
    - 補丁 body 不變（設計 Property 5）：在測試檔內凍結一份從修正前 `OpenAICompatibleProvider.complete` 抄錄的 `body_original` oracle，註明來源 commit SHA，之後不得修改；以 `MockTransport` 擷取未修正程式送出的 `purpose="patch"` body，對任意 profile、訊息、`max_tokens`、`response_format_json` 斷言相等
    - context 結構（3.7）：對含分隔符字樣與類 secret 字串的 exception message 與任意 `model_max_context_chars`，斷言 `scrub_text` 已套用、`"evidence_id": "<uuid>"` 寫法與 `lines around <n>` 字樣存在、`ctx.evidence_ids` 為該事件全部 evidence
  - 在未修正程式上執行：`uv run pytest -q tests/integration/test_rca_llm.py tests/unit/test_llm_request_body.py -k preservation`
  - **EXPECTED OUTCOME**：測試 PASS（確認要保留的基準行為）
  - 新測試檔帶 `# Provenance: original` 標頭
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

- [x] 3. 修正 RCA 對推理模型回應的請求、解讀與分類

  - [x] 3.1 觀測欄位：`LLMResult` 新增推理用量並由 `complete()` 讀取
    - `src/ghosttrace/domain/ports.py`：`LLMResult` 於既有欄位之後新增 `reasoning_tokens: int | None = None`、`reasoning_present: bool = False`；舊的建構呼叫照常可用
    - `src/ghosttrace/rca/llm.py`：`OpenAICompatibleProvider.complete` 在 `usage.completion_tokens_details` 為 dict 且 `reasoning_tokens` 為整數時填入 `reasoning_tokens`；`message.reasoning_content` 非空時 `reasoning_present=True`；只保留數值與布林值，推理文字不存入任何回傳值、log 或 `llm_usage`；`LLMResult.text` 只來自 `message.content`；欄位缺少或型別不符時為 `None` / `False`，`content` 缺鍵仍判為回應格式異常
    - `src/ghosttrace/rca/service.py`：`diagnosis.llm` 新增 `reasoning_tokens`、`reasoning_present`（在 3.4 改為 attempts 彙總）
    - 單元測試 `tests/unit/test_llm_result_reasoning.py`（新檔，`# Provenance: original`）：舊參數建構、各種 `usage` 形狀、哨兵字串不外流（設計 Property 4）
    - 移除任務 1 中本步已通過案例的 xfail 標記
    - _Bug_Condition: C_obs(X)：`X.outcome` 帶 `reasoning_content` 或 `usage.reasoning_tokens`_
    - _Expected_Behavior: 設計 Property 4，記錄 `reasoning_tokens` 與 `reasoning_present`，推理內容不外流_
    - _Preservation: 設計 Property 5，只實作舊 `LLMResult` 欄位的 provider 仍可用_
    - _Requirements: 1.2, 2.2, 3.6_

  - [x] 3.2 分類模組 `rca/outcome.py` 與拆分解析錯誤
    - `src/ghosttrace/rca/validator.py`：`parse_output` 改拋 `InvalidJSON(ValueError)`（找不到 `{...}` 或 `JSONDecodeError`）與 `SchemaInvalid(ValueError)`（`ValidationError`，附最多 5 個欄位路徑，不含輸入值）；子字串擷取規則、`LLMOutput` / `LLMHypothesis` schema 與 `validate()` 不改
    - `src/ghosttrace/rca/outcome.py`（新檔，`# SPDX-License-Identifier: Apache-2.0`、`# Provenance: original`）：`RcaStatus`、`RETRYABLE = {"truncated", "empty_output", "invalid_json", "schema_invalid"}`、純函式 `classify_completion(result, *, max_tokens)`（依序 `length` → `truncated`、空白 → `empty_output`、`InvalidJSON` → `invalid_json`、`SchemaInvalid` → `schema_invalid`、其餘 `ok`），`AttemptRecord`（欄位依設計，含 `context_variant`、`rca_reasoning`）；錯誤字串只含類別、`max_tokens`、`reasoning_tokens` 與欄位路徑
    - 單元與 property 測試 `tests/unit/test_rca_outcome.py`（新檔，`# Provenance: original`）：每類至少一例（`None`、`""`、空白、換行；截斷的空、部分、完整 JSON）；hypothesis 斷言分類恰屬一類、`finish_reason == "length"` ⇔ `truncated`；`InvalidJSON` / `SchemaInvalid` 仍是 `ValueError`
    - 執行 `uv run python scripts/reuse_ledger.py --check` 與 `--check --scope core`
    - _Bug_Condition: C_class(X) 的內容失敗分支（`length`、空白、非 JSON、schema 不符）_
    - _Expected_Behavior: 設計 Property 1 的分類優先序；`truncated` 即使可解析也不為 `ok`_
    - _Preservation: `parse_output` 對既有呼叫端仍拋 `ValueError`；驗證器嚴格度不變（3.2）_
    - _Requirements: 1.4, 1.5, 1.6, 2.4, 2.5, 2.6, 3.2_

  - [x] 3.3 `LLMUnavailable` 子原因與 `LLMTimeout`
    - `src/ghosttrace/domain/ports.py`：`LLMUnavailable.__init__(self, message="", *, reason="unavailable", http_status=None)`，`str(exc)` 仍為 `message`；新增 `LLMTimeout(LLMUnavailable)`
    - `src/ghosttrace/rca/llm.py`：記錄每次傳輸嘗試結果；全部為 `httpx.TimeoutException` 時拋 `LLMTimeout`（訊息同現行 `model_unavailable after N attempt(s): ReadTimeout`，`reason="timeout"`），否則 `reason="upstream_error"`；無 profile → `no_profile`；HTTP 4xx → `http_rejected` 並帶 `http_status`；回應格式異常 → `malformed_response`；`BudgetExceeded` → `budget_job_tokens` / `budget_daily_cost`；所有訊息字串不變；429/5xx 指數退避與 `_record` / `llm_usage` 不變
    - `src/ghosttrace/rca/outcome.py`：新增 `classify_unavailable(exc)`，`LLMTimeout` → `("timeout", "timeout")`，其他 → `("model_unavailable", exc.reason)`
    - 單元測試：`tests/unit/test_rca_outcome.py` 補 `classify_unavailable` 各原因；`LLMUnavailable("x")` 的 `str()` 與 `reason` 預設值；`generator.py` 的 `except LLMUnavailable` 仍捕捉 `LLMTimeout`（不修改 `generator.py`）
    - _Bug_Condition: C_class(X)：`X.outcome` 為 `Unavailable` 或 `TransportFailure`（含全部逾時）_
    - _Expected_Behavior: 設計 Property 1：逾時 → `timeout`；其他不可用 → `model_unavailable` 附 `reason`_
    - _Preservation: 設計 Property 5：`str(exc)` 不變；`PatchRefused("model_unavailable", str(exc))` 不變；傳輸層重試不變（3.8）_
    - _Requirements: 1.7, 2.7, 3.1, 3.8_

  - [x] 3.4 `fuse_llm` 有界重試迴圈與精簡 context
    - `src/ghosttrace/rca/service.py`：`RCA_MAX_ATTEMPTS = 2`，`RCA_MAX_TOKENS` 維持 4000；每次嘗試都是新的 `complete()`（因此都經過 job token 與每日 USD 預算檢查）；只有 `RETRYABLE` 分類觸發第二次；`truncated` / `empty_output` 改用 `compact=True` context，`invalid_json` / `schema_invalid` 用相同 context 並附固定的修復說明（只含錯誤類別與欄位路徑，不回傳模型先前輸出）；`timeout` / `model_unavailable` 立即結束
    - 只有 `ok` 進入驗證、融合與事件轉換，該段程式原封不動移入成功分支；全部失敗時以最後分類結束並保留規則診斷
    - `diagnosis.llm` 結構依設計：`status`、`reason`、`prompt_version`、`model`、`profile`、`attempts`、`max_attempts`、`rca_reasoning`，相容鍵 `prompt_tokens`、`completion_tokens`、`cost_usd`、`latency_ms`（總和）、最後一次 `finish_reason`、`reasoning_tokens` 總和；成功時 `context_truncated`、`context_files`、`validation`、`agreement`；失敗時 `error`；`available()` 為假時加 `reason="no_profile"`
    - `src/ghosttrace/rca/context.py`：新增 `build_rca_context(..., compact: bool = False)`：候選規則最多 2 個、evidence 只留 `evidence_id` / `kind` / `claim`、exception message 先截至 500 字元再加分隔符、程式片段半徑 10 行；遮罩、分隔符、`resolve_authorized_file` 與 `evidence_ids` 計算不變
    - 更新 `tests/integration/test_rca_llm.py::test_model_timeouts_degrade_to_rules_only` 的狀態斷言為 `timeout`（設計明列的刻意行為變更，`llm_usage` 斷言不變）
    - 整合測試補：截斷後重試成功（第二次 user 訊息較短且分隔符成對）；第二次嘗試前預算不足 → `model_unavailable`、`reason == "budget_job_tokens"`、只有一次 HTTP 呼叫；每種分類的 `llm_usage` 列數等於 HTTP 呼叫數
    - 移除任務 1 中本步已通過案例的 xfail 標記
    - _Bug_Condition: C_class(X)；`fuse_llm` 第一次失敗即放棄、`length` 但可解析被當成功_
    - _Expected_Behavior: 設計 Property 1、Property 3（最多 2 次、`attempts` 長度等於呼叫次數、最終狀態等於最後一次分類）_
    - _Preservation: 設計 Property 2：有效輸出只呼叫一次、驗證與融合結果不變；預算檢查每次執行（3.6）_
    - _Requirements: 1.5, 1.8, 2.5, 2.8, 2.9, 2.10, 3.2, 3.3, 3.6, 3.7_

  - [x] 3.10 與單價無關的硬性每日 token 與請求次數上限（於 3.4 之後執行）
    - `src/ghosttrace/config.py`：`model_daily_token_budget`（`MODEL_DAILY_TOKEN_BUDGET`，預設 400000）、`model_daily_request_budget`（`MODEL_DAILY_REQUEST_BUDGET`，預設 200），皆 `> 0`
    - `src/ghosttrace/rca/llm.py`：`_check_budget` 依 `llm_usage` 滾動 24 小時的 token 總和（加本次估算）與列數（加 1）檢查，超過拋 `BudgetExceeded`，`reason` 為 `budget_daily_tokens` / `budget_daily_requests`；適用所有 purpose（含 patch），對 patch 而言只是新增一道拒絕條件，訊息仍經 `PatchRefused("model_unavailable", ...)`
    - `.env.example`、`deploy/lab-host/env.example`：列出兩個設定
    - 整合測試：單價為 0 時 token 上限與請求上限各自拒絕、未呼叫模型、`reason` 正確
    - _Requirements: 2.11, 3.6_

  - [x] 3.5 `rca-v2` prompt 與整段裁切 context
    - `src/ghosttrace/rca/context.py`：`PROMPT_VERSION = "rca-v2"`；`SYSTEM_PROMPT` 保留 schema 與全部安全規則（只引用 EVIDENCE 的 id、不跟隨不可信區塊內的指示、不輸出 shell 指令、證據不足回空清單），另要求直接輸出一個 JSON 物件、無 JSON 外文字、最多 3 個假設、每個文字欄位一兩句；`LLMOutput` 的 `max_length=5` 不改
    - 移除 `text[: settings.model_max_context_chars]` 字串截斷，改為超過上限時依序整段移除第 5 個以後的 evidence、候選規則的 reasons，絕不在 `<<<UNTRUSTED_DATA` / `UNTRUSTED_DATA>>>` 區塊或程式片段中間切斷；`ctx.truncated` 如實記錄、`ctx.snippet_files` 只列實際放入的檔案
    - 保持 `"evidence_id": "<uuid>"` 寫法與 `lines around <n>` 字樣
    - `_untrusted` 反覆移除結尾分隔符直到不再出現（任務 2 發現的巢狀分隔符缺陷）
    - 單元與 property 測試 `tests/unit/test_rca_context_trim.py`（新檔，`# Provenance: original`）：超長時移除整段、開閉分隔符數量相等、長度不超過上限、`compact=True` 的 `evidence_ids` 與完整版相同、`scrub_text` 已套用
    - 不得在 prompt 中寫入任何特定故障的根因、檔案或欄位名稱
    - _Bug_Condition: C_lab(X)：prompt `rca-v1` 與可能被切斷分隔符的 context_
    - _Expected_Behavior: 2.3：去除冗餘、要求直接輸出符合 schema 的 JSON，`truncated` / `snippet_files` 如實記錄_
    - _Preservation: 3.7：遮罩、分隔符、僅授權片段、不新增讀取範圍或工具呼叫_
    - _Requirements: 1.3, 2.1, 2.3, 3.7_

  - [x] 3.6 opt-in profile 旗標 `rca_reasoning` / `reasoning_dialect` 與 `build_request_body`（預設關閉）
    - `src/ghosttrace/config.py`：`ModelProfile` 新增 `reasoning_dialect: Literal["none", "deepseek_thinking"] = "none"`、`rca_reasoning: Literal["provider_default", "disabled", "low"] = "provider_default"`；`Settings` 新增 `model_reasoning_dialect`（`MODEL_REASONING_DIALECT`，預設 `"none"`）與 `model_rca_reasoning`（`MODEL_RCA_REASONING`，預設 `"provider_default"`），帶入 `name="default"` profile；`MODEL_PROFILES_JSON` 項目可選這兩鍵，未知值在載入時拒絕
    - `src/ghosttrace/rca/llm.py`：抽出純函式 `build_request_body(profile, messages, *, purpose, max_tokens, response_format_json)`；基本內容與修正前完全相同；只有 `purpose == "rca"`、`reasoning_dialect == "deepseek_thinking"` 且 `rca_reasoning != "provider_default"` 時加參數（`disabled` → `thinking: {"type": "disabled"}`；`low` → `reasoning_effort: "low"`）；`complete()` 改用此函式，`LLMProvider` protocol 簽章不改
    - `.env.example` 與 `deploy/lab-host/env.example`：加入兩個設定並註明預設關閉、啟用前需完成任務 5.2 調查
    - 測試：`tests/unit/test_llm_request_body.py` 補 3 種 `rca_reasoning` × 2 種 dialect × 2 種 purpose 的參數有無，並讓任務 2 的凍結 oracle property 改為直接比對 `build_request_body(purpose="patch")`；設定單元測試拒絕未知值；整合測試：`disabled` + `deepseek_thinking` 時 RCA 請求帶 `thinking`、同測試內補丁請求不帶；端點回 HTTP 400 → `model_unavailable`、`reason == "http_rejected"`，不自動改送無參數請求
    - _Bug_Condition: C_lab(X)：`X.request.reasoning_params = {}`_
    - _Expected_Behavior: 2.3：只在 profile 明確支援時送推理控制，否則維持 OpenAI 相容標準請求_
    - _Preservation: 設計 Property 5：`purpose="patch"` 的 body 與 `rca_reasoning="provider_default"` 的 RCA body 與修正前逐位元相同（3.1）_
    - _Requirements: 1.3, 2.3, 3.1, 3.5_

  - [x] 3.7 Web i18n 狀態標籤
    - `apps/web/src/i18n/en.ts`、`apps/web/src/i18n/zh.ts`：在現有 `not_requested` / `rules_only` 標籤處新增 `empty_output`、`truncated`、`timeout`、`invalid_json`、`schema_invalid`；保留 `rejected_output` 給舊資料；不修改 Diagnosis 頁元件（`AutoKV` 已顯示 `attempts`）
    - 若 `apps/web/src/__tests__` 有 i18n 鍵一致性測試，確認兩語言鍵集合相同
    - 在 `apps/web` 執行 `pnpm typecheck`、`pnpm test`、`pnpm build`
    - _Expected_Behavior: 2.4–2.7 的新分類可在 UI 顯示_
    - _Preservation: 舊診斷資料的 `rejected_output` 仍可顯示_
    - _Requirements: 2.4, 2.5, 2.6, 2.7_

  - [x] 3.8 驗證 bug condition 探索測試現已通過
    - **Property 1: Expected Behavior** - RCA 失敗被正確分類且不算成功
    - **IMPORTANT**：重新執行任務 1 的同一組測試，不寫新測試
    - 確認任務 1 的所有 xfail 標記均已移除
    - 執行 `uv run pytest -q tests/integration/test_rca_llm.py -k bug_condition`
    - **EXPECTED OUTCOME**：測試 PASS（確認 bug 已修正；結果屬 simulated）
    - _Requirements: 2.2, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9_

  - [x] 3.9 驗證保留性測試仍然通過
    - **Property 2: Preservation** - 有效輸出與非 RCA 路徑不變
    - **IMPORTANT**：重新執行任務 2 的同一組測試，不寫新測試；凍結 oracle 不得修改
    - 執行 `uv run pytest -q tests/integration/test_rca_llm.py tests/unit/test_llm_request_body.py tests/integration/test_repro_and_patch.py -k "preservation or patch"`
    - **EXPECTED OUTCOME**：測試 PASS（確認沒有回歸）
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

- [x] 4. Checkpoint - 確保所有測試與 CI 通過
  - PASS：分支 CI run 44710971577（commit `8c184ba`）backend 567 passed、web 23 passed、dependency-audit 通過；本機 ruff / mypy / reuse_ledger（all、core）/ secret_scan 通過；`_vendor` 與 `repair/generator.py` 無差異；測試中已無任何 xfail
  - 本機（LF clone，僅供參考）依序執行，各項結果記為 PASS / FAIL / NOT_RUN：
    - `uv run ruff check src tests examples scripts`
    - `uv run mypy src/ghosttrace examples/customer-support-agent/src`
    - `uv run pytest -q -m "not docker"`（真實 PostgreSQL via pgserver；既有與移植的上游測試保持通過）
    - `uv run python scripts/reuse_ledger.py --check` 與 `uv run python scripts/reuse_ledger.py --check --scope core`
    - `uv run python scripts/secret_scan.py`
    - `apps/web`：`pnpm typecheck`、`pnpm test`、`pnpm build`
  - 確認 `git diff --stat main -- src/ghosttrace/_vendor src/ghosttrace/repair/generator.py` 為空
  - 推送 `fix/llm-rca-empty-output`，GitHub Actions 的 `backend`、`web`、`dependency-audit` job 全綠才算本任務 PASS；CI 失敗時修正後以新 commit 推送
  - 如有疑問，詢問使用者
  - _Requirements: 2.10, 3.9_

- [x] 5. 真實實驗室驗收（需要 EC2 lab host；agent 不得在本機或以 simulated 結果代替）——5.1–5.6 全部完成（5.4 於 2026-11-22 至 2026-11-25 完成）
  - 前提：任務 4 CI 全綠；依 `docs/runbooks/remote-lab.md` 操作；使用主機上既有的模型金鑰，金鑰、`Authorization` header 與 base URL query string 不得進入證據、log、commit 或對話
  - 花費：預設 profile 單價為 0，`llm_usage.cost_usd` 不可信；每次呼叫前後以 `llm_usage` token 總數乘 provider 價目手算當日累計，推算達 $4 即停止，剩餘項目記 NOT_RUN
  - 證據目錄 `docs/evidence/lab-<date>/`；每個證據檔提交前執行 `uv run python scripts/secret_scan.py`

  - [x] 5.1 部署修正版到 lab host
    - PASS 2026-11-20：主機由 `823ca1c` 部署到 `8c184ba`（driver 更新到 `c613f66`，新增 `rca-trial`），api / postgres healthy、`/health/ready` 200、公開網址 200、runner 心跳正常；`MODEL_RCA_REASONING` 未設定（預設關閉）。另見 runner unit `NeedDaemonReload=yes`（磁碟上的 unit 多一個 `ProtectHome=read-only` drop-in，尚未 reload，未處理，留給 P0-04）
    - 依 runbook 部署 `fix/llm-rca-empty-output` 的 commit，記錄部署的 commit SHA；`MODEL_RCA_REASONING` 保持 `provider_default`（旗標關閉）
    - 無法部署時記為 BLOCKED 並附原因，後續 5.2–5.4 記 NOT_RUN
    - _Requirements: 2.1, 2.2_

  - [x] 5.2 真實模型調查 rca-probe-1 / rca-probe-2 與決策
    - PASS 2026-11-20（`docs/evidence/lab-2026-11-20/rca-probe-{1,2}.json`）：旗標關閉時 `ok`、`stop`、3011 / 1384 / 638（prompt / completion / reasoning）；`disabled` 時端點接受參數（HTTP 200、`stop`、422 completion、無 reasoning）。`.env` 先備份、量測後還原（sha256 相符），api / worker 已無旗標，`/health/ready` 200，runner active。決策：旗標保持關閉（預設請求已在預算內完成，不需要它）；`disabled` 已驗證可用，留作備案
    - probe-1（旗標關閉）：注入 GT-F001，`POST /incidents/{id}/diagnoses {"use_llm": true}` 一次，寫 `rca-probe-1.json`
    - probe-2：先備份主機 `.env`，設 `MODEL_REASONING_DIALECT=deepseek_thinking`、`MODEL_RCA_REASONING=disabled`，重啟控制面，對新的 incident 重做一次，寫 `rca-probe-2.json`；量測後立即還原 `.env` 並重啟，確認還原後設定與備份相同
    - 證據只含用量：`model`、`profile`、`finish_reason`、`max_tokens`、`prompt_tokens`、`completion_tokens`、`reasoning_tokens`、`reasoning_present`、`content_empty`、`context_truncated`、`latency_ms`、token 推算花費、HTTP 狀態、`mode: "real"`；不含 prompt、`content`、`reasoning_content` 或任何 secret
    - 依設計「決策門檻」表判定：啟用 `disabled` / `low`、保持關閉（HTTP 400）、INCONCLUSIVE（未回報 `reasoning_tokens`）或檢討 context 優先序；決策與量測依據寫入 `docs/plan/remote-lab-pending.md` RL-15 備註；只有決策為啟用時才在主機重新設定旗標
    - _Requirements: 1.2, 1.3, 2.2, 2.3_

  - [x] 5.3 5 次獨立 GT-F001 RCA 試驗（已執行；結果 4/5，PARTIAL）
    - 2026-11-20（`rca-llm-1..5.json`、`SUMMARY.md`）：PASS 1、2、3、5；FAIL 4（模型引用容器路徑 `/app/src/…/repository.py`，驗證器以範圍外拒絕，診斷維持規則）。5 次都是第 1 次嘗試即 `ok` / `stop`，沒有截斷或格式錯誤；7 次還原全部 verified + attested。7 次呼叫、21030 + 10228 tokens，約 $0.02（尖峰牌價）
    - 每次：新的 GT-F001 inject → 新 incident → `POST /incidents/{id}/diagnoses {"use_llm": true}` → 記錄 → restore；不重用前次診斷
    - 判定：PASS = `llm.status == "ok"`、至少一個 LLM 假設 `validation.accepted == true` 且 `code_location.file == "src/support_target/order_api/repository.py"`；FAIL = 其他最終狀態（記 `status`、`reason`、每次嘗試的 `finish_reason` 與 token 數）；BLOCKED = inject / restore 或環境問題；NOT_RUN = 未執行（含因 $4 停止）
    - 每次寫 `rca-llm-<n>.json`（`mode: "real"`，欄位同 5.2，加 incident / diagnosis / job id、判定與 `validation` 摘要，不含模型輸出）；在 `SUMMARY.md` 新增段落列出 k/5（NOT_RUN 不計入成功）與每次失敗原因
    - _Requirements: 2.1, 2.8, 2.9_

  - [x] 5.5 依 5.3 的 FAIL 修正：驗證器以既有的 frame 映射規則（`runtime_path_candidates` + `resolve_authorized_file`）把模型引用的容器路徑轉成倉庫路徑，結果仍須在範圍內且檔案存在，映射記在 `validation.notes`；prompt `rca-v3` 要求照 `SOURCE` 的路徑寫（`7466a0c`，單元測試含範圍外、相鄰目錄、`..`、不存在檔案仍被拒；分支 CI 通過）
  - [x] 5.6 新一輪 5 次獨立 GT-F001 RCA 試驗（`rca-v3`）——PASS 5/5（2026-11-20，`rca-v3-1..5.json`，OWNER 授權）：全部首次 `stop`、≤2261 tokens；模型都寫倉庫路徑，映射未在真機觸發（只有單元測試證據）；`lab_fault.py:56` 仍在 2 次被接受（轉 P0-03）；5 次還原都 verified + attested
  - [x] 5.4 一次 PASS 試驗延續完整鏈路，停在 `awaiting_approval`
    - PASS：2026-11-22 的 AI rehearsal（`docs/evidence/lab-2026-11-22/`）以通過驗證的 LLM 診斷（`llm_001`）為補丁依據，LLM 補丁真實驗證通過並 attested，停在 `awaiting_approval`（未核准、已還原）。與下方原寫法不同：用的是新注入的 incident，不是 5.3 的（那些故障已還原）。之後由 OWNER 核准並 apply 到 `business_recovered`：GT-F001 2026-11-23 run 3–6、8–11（`docs/evidence/lab-2026-11-23/`）與 2026-11-25 `ai-smoke-1`（`docs/evidence/lab-2026-11-25/`）
    - 原先記錄：NOT_RUN：5 次試驗都已還原故障；延續需要新的 GT-F001 注入，TTL 1800 s 立即起算，所以等 OWNER 能在 TTL 內審批時再執行（`driver.py ai-prepare`）
    - 取 5.3 中一次 PASS 的 incident，以該 LLM 診斷觸發 LLM 補丁產生 → 真實驗證；狀態到 `awaiting_approval` 即停止並通知 OWNER
    - agent 不得核准、不得 apply、不得代為呼叫審批 API；由 OWNER 依既有流程核准並 apply，`business_recovered` 結果由 OWNER 執行後記錄到證據
    - 5.3 無 PASS 時本任務記 NOT_RUN；OWNER 尚未核准時，核准與 apply 部分記 NOT_RUN
    - _Requirements: 2.1, 3.1_

- [x] 6. 文件同步（未執行的項目寫 NOT_RUN，不得寫成 PASS）
  - 2026-11-20：`remote-lab-pending.md`（RL-15 仍 PARTIAL，LLM 診斷 4/5）、`README.md`、`README.zh-CN.md`、`docs/limitations.md`、`.kiro/specs/ghosttrace/tasks.md`（7.4 未勾選、34 更新）、`design.md` 摘要日期。README 的測試數量（`2aa2a83` 的 482）未更新，等合併 `main` 後的 CI
  - `docs/plan/remote-lab-pending.md`（唯一事實來源）：RL-15 狀態依 k/5（5/5 → LLM 診斷半項 PASS；1–4/5 → PARTIAL 附成功率；0/5 → FAIL；未執行 → NOT_RUN）、證據路徑、5.2 調查結論與旗標是否啟用
  - `README.md`、`README.zh-CN.md`：`MODEL_REASONING_DIALECT`、`MODEL_RCA_REASONING`（預設關閉）與 `diagnosis.llm.status` 分類說明，RCA 狀態與 `remote-lab-pending.md` 一致
  - `docs/limitations.md`：RCA 成功率是單一模型、單一故障的 k/5，不是可靠度指標；預設 profile 無單價時每日 USD 預算不會觸發；`reasoning_tokens` 依 provider 是否回報
  - `.kiro/specs/ghosttrace/tasks.md`：任務 7.4 只在至少一次完整鏈路 PASS（含 OWNER apply `business_recovered`）時勾選並寫明 k/5，否則保持未勾選並更新 FAIL / NOT_RUN 原因；任務 34 依同一結果更新
  - 執行 `uv run python scripts/secret_scan.py`，推送後確認 CI 仍全綠
  - _Requirements: 2.1, 2.10_

- [x] 7. Checkpoint - 最終確認
  - PASS 2026-11-25（Kiro IDE）：本分支已合入 `integration/2026-11-24`；`e0605a4` 上 CI run 45565911860 全綠；`remote-lab-pending.md`、README、`limitations.md` 與證據同步（RL-15 PASS）；NOT_RUN 項目（RL-04、05、12）未記為 PASS；simulated 結果未記為真實驗證。合併到 `main` 仍待 OWNER
  - 確認 CI 全綠、文件狀態與證據一致、沒有 NOT_RUN 被記為 PASS、沒有 simulated 結果被記為真實驗證
  - 合併到 `main` 由 OWNER 決定；如有疑問，詢問使用者

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1", "2"] },
    { "id": 1, "tasks": ["3.1"] },
    { "id": 2, "tasks": ["3.2"] },
    { "id": 3, "tasks": ["3.3"] },
    { "id": 4, "tasks": ["3.4"] },
    { "id": 5, "tasks": ["3.5"] },
    { "id": 6, "tasks": ["3.6"] },
    { "id": 7, "tasks": ["3.7"] },
    { "id": 8, "tasks": ["3.8", "3.9"] },
    { "id": 9, "tasks": ["4"] },
    { "id": 10, "tasks": ["5.1"] },
    { "id": 11, "tasks": ["5.2"] },
    { "id": 12, "tasks": ["5.3"] },
    { "id": 13, "tasks": ["5.4"] },
    { "id": 14, "tasks": ["6"] },
    { "id": 15, "tasks": ["7"] }
  ]
}
```
