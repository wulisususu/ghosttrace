# Bugfix Requirements Document

## Introduction

本缺陷對應賽前計畫 P0-01，來源為 `docs/plan/remote-lab-pending.md` 的 RL-15（唯一事實來源）與 `.kiro/specs/ghosttrace/tasks.md` 任務 7.4 記錄的 FAIL。

在每一次完整的 RL-15 真實實驗室執行中（EC2 lab host、模型 profile `deepseek-flash`，一個 OpenAI 相容的推理模型），LLM 根因診斷（`purpose="rca"`）都沒有給出可用答案：呼叫耗盡全部 completion tokens，回傳 `finish_reason=length`（`RCA_MAX_TOKENS = 4000`；先前的 1200 也以相同方式失敗），`parse_output` 失敗，`diagnosis.llm.status = "rejected_output"`，診斷退回確定性規則（`rules_only`）。同一 provider 路徑上的 LLM 補丁產生（`PATCH_MAX_TOKENS = 4000`）可正常運作，因此問題不在傳輸層本身，而在 RCA 呼叫如何請求、解讀與分類推理模型的回應。

影響：
- RL-15 的「LLM 診斷」半項至今為 FAIL，AI 修復閉環只能依賴規則診斷。
- 推理模型的回應結構（`reasoning_content` 與 `content` 分離、`usage.completion_tokens_details.reasoning_tokens`）未被觀測，無法判斷 token 花在何處。
- 失敗類別被混為一談：空輸出、截斷、無效 JSON、schema 不合格都記成 `rejected_output`，逾時與回應格式異常都記成 `model_unavailable`，無法據此排錯或統計。
- 沒有有界的重試或結構化輸出修復，一次截斷即放棄。

Bug 條件（供 design 階段形式化）：C(X) 成立，當一次 RCA LLM 呼叫 X 的結果為下列任一情形：可見 `content` 為空或只有空白；`finish_reason=length`；請求逾時；`content` 不是合法 JSON 或不符 RCA 輸出 schema；模型不可用（無 profile、預算耗盡、HTTP 4xx/5xx、回應格式異常）。另外，對推理模型而言，在相同 incident 與 context 下，修正前的請求參數與 prompt/context 大小會使 C(X) 穩定出現。

約束（修正必須遵守，不可作為達成驗收的捷徑）：不得在程式或 prompt 中硬編碼正確根因；真實執行中不得使用預錄（canned）模型回應；不得繞過確定性驗證器；不得新增未授權的程式碼讀取或工具呼叫；secret 不得進入 prompt、log、telemetry 或報告；不得修改 `src/ghosttrace/_vendor/`。

## Bug Analysis

### Current Behavior (Defect)

1.1 WHEN RCA 以 `deepseek-flash` 等推理模型、`max_tokens=4000`（或 1200）、`response_format=json_object` 呼叫，且使用實際 RL-15 incident 的 context THEN the system 收到 `finish_reason=length` 且可見 `content` 為空或不完整，`parse_output` 失敗，`diagnosis.llm.status` 記為 `rejected_output`，診斷退回 `rules_only`

1.2 WHEN 推理模型的回應把推理內容放在 `reasoning_content`、並在 `usage.completion_tokens_details.reasoning_tokens` 報告推理 token THEN the system 只讀取 `choices[0].message.content` 與 `completion_tokens`，不記錄推理 token 數、也不區分推理與可見輸出，無法判斷 token 耗盡的原因

1.3 WHEN RCA 請求送出 THEN the system 沒有使用 provider 支援的推理控制手段（例如停用或限制推理、獨立的推理預算），且 prompt/context 含有可縮減的冗餘內容，使推理模型在產生可見答案前耗盡 completion 預算

1.4 WHEN 模型回傳空的可見輸出（`content` 為 null、空字串或只有空白）且 `finish_reason` 不是 `length` THEN the system 把它與其他解析錯誤一起記為 `rejected_output`，沒有獨立的「空輸出」分類

1.5 WHEN 模型回傳 `finish_reason=length` THEN the system 只在 `rejected_output` 的錯誤字串後附加說明，沒有獨立的「截斷」分類

1.6 WHEN 模型回傳的 `content` 不是合法 JSON，或是合法 JSON 但不符 RCA 輸出 schema THEN the system 把兩者都記為 `rejected_output`，不區分「無效 JSON」與「schema 不合格」

1.7 WHEN 所有重試都因逾時結束 THEN the system 把它記為 `model_unavailable`，與「沒有設定 profile」「預算耗盡」「HTTP 4xx」「回應格式異常」共用同一狀態，沒有獨立的「逾時」分類

1.8 WHEN 第一次 RCA 呼叫因截斷、空輸出、無效 JSON 或 schema 不合格而失敗 THEN the system 立即放棄 LLM 路徑，不做任何有界重試或結構化輸出修復

### Expected Behavior (Correct)

2.1 WHEN RCA 以 `deepseek-flash` 等推理模型對實際 RL-15 incident 呼叫 THEN the system SHALL 使用經調查確認的請求參數與縮減後的 prompt/context，使模型在 completion 預算內產生完整、可解析的可見答案；此項 SHALL 以真實模型驗證：至少一次完整鏈路（GT-F001 inject → `POST /incidents/{id}/diagnoses {"use_llm":true}`）成功，得到經驗證器接受、位置正確的根因假設，理想上做 5 次獨立 RCA 試驗並記錄成功率與每次失敗原因；結果以 PASS / FAIL / NOT_RUN / BLOCKED 記錄，未執行者記為 NOT_RUN，不得視為 PASS 或偽造

2.2 WHEN 模型回應含 `reasoning_content` 或 `usage.completion_tokens_details.reasoning_tokens` THEN the system SHALL 在 `LLMResult` 與 `diagnosis.llm` 中記錄推理 token 數（若 provider 提供）、可見輸出是否為空與 `finish_reason`，且 SHALL NOT 把 `reasoning_content` 當作答案解析，也 SHALL NOT 把推理內容寫入 `llm_usage`、log 或報告

2.3 WHEN 建立 RCA 請求 THEN the system SHALL 只在 provider profile 明確支援時才傳送推理控制參數（停用/限制推理或獨立推理預算），不支援時 SHALL 維持 OpenAI 相容的標準請求；RCA prompt 與 context SHALL 去除冗餘內容並明確要求直接輸出符合 schema 的 JSON，同時保留遮罩（redaction）、分隔符與僅限授權片段的規則，`ctx.truncated` 與 `ctx.snippet_files` SHALL 繼續如實記錄

2.4 WHEN 模型回傳空的可見輸出且 `finish_reason` 不是 `length` THEN the system SHALL 將其分類為獨立的「空輸出」狀態並記入 `diagnosis.llm`，且 SHALL NOT 記為 LLM 診斷成功

2.5 WHEN 模型回傳 `finish_reason=length` THEN the system SHALL 將其分類為獨立的「截斷」狀態（附 `max_tokens` 與推理 token 數，若有），且 SHALL NOT 記為 LLM 診斷成功，即使截斷的內容碰巧可解析

2.6 WHEN 模型回傳的 `content` 不是合法 JSON THEN the system SHALL 分類為「無效 JSON」；WHEN 是合法 JSON 但不符 RCA 輸出 schema THEN the system SHALL 分類為「schema 不合格」；兩者都 SHALL NOT 記為 LLM 診斷成功

2.7 WHEN 所有重試都因逾時結束 THEN the system SHALL 分類為獨立的「逾時」狀態；WHEN 沒有可用 profile、HTTP 4xx、回應格式異常或預算耗盡 THEN the system SHALL 分類為「模型不可用」（預算耗盡可帶更細的原因），且這些狀態都 SHALL NOT 記為 LLM 診斷成功

2.8 WHEN RCA 呼叫因截斷、空輸出、無效 JSON 或 schema 不合格而失敗 THEN the system SHALL 最多做固定且很小次數的重試或結構化輸出修復（上限為常數，不可無限），每次嘗試前 SHALL 經過既有的 job token 預算與每日 USD 預算（$5）檢查，每次嘗試的分類結果 SHALL 記錄於 `diagnosis.llm`；全部嘗試失敗時 SHALL 以最後的分類結束並退回規則診斷

2.9 WHEN 任一失敗分類（空輸出、截斷、逾時、無效 JSON、schema 不合格、模型不可用）發生 THEN the system SHALL 保留確定性規則診斷為結果，`generated_by` 與 `assessment` SHALL 與 rules-only 時相同

2.11 WHEN 任一次模型呼叫（任何 purpose）前 THEN the system SHALL 另外檢查與單價無關的硬性上限：滾動 24 小時內的 token 總數（`MODEL_DAILY_TOKEN_BUDGET`）與請求次數（`MODEL_DAILY_REQUEST_BUDGET`），超過即拒絕呼叫並以 `model_unavailable`（`reason` 為 `budget_daily_tokens` 或 `budget_daily_requests`）結束；這兩個上限在 profile 沒有單價（`cost_per_1k = 0`）、每日 USD 檢查不會觸發時依然生效（2026-11-13 OWNER 補充要求）

2.10 WHEN 修正完成 THEN the system SHALL 為每一種失敗分類與成功路徑提供單元測試與整合測試（使用假 transport 或 FakeRunner 的結果標為 simulated，不得當作真實模型驗證）

### Unchanged Behavior (Regression Prevention)

3.1 WHEN LLM 補丁產生（`repair/generator.py`，`purpose="patch"`，`PATCH_MAX_TOKENS = 4000`）被呼叫 THEN the system SHALL CONTINUE TO 以相同請求參數、prompt 與 diff policy / clean-apply / AI Aegis skill scanner 閘門運作

3.2 WHEN 模型回傳可解析且符合 schema 的 RCA 輸出 THEN the system SHALL CONTINUE TO 讓每個假設通過確定性驗證器（evidence id、路徑、行號、類別），範圍內者接受、範圍外者拒絕並保留拒絕原因，驗證器嚴格度不得放寬

3.3 WHEN 有被接受的 LLM 假設 THEN the system SHALL CONTINUE TO 依既有融合政策處理：規則 supported/partial 時為 `rules_and_llm` 並記錄 agreement；規則不足時為 `llm_assisted` 且 `assessment` 最多為 `partial`，模型單獨永不產生 `supported`；規則保持權威

3.4 WHEN `use_llm=false` THEN the system SHALL CONTINUE TO 記錄 `llm.status = "not_requested"` 且不呼叫模型

3.5 WHEN 沒有 RCA profile、`MODEL_PROVIDER=none` 或 `MODEL_SEND_EXTERNAL=false` 且端點非本機 THEN the system SHALL CONTINUE TO 不呼叫模型並以規則診斷結束

3.6 WHEN 任一次模型呼叫（含新增的重試/修復嘗試）前 THEN the system SHALL CONTINUE TO 執行 job token 預算與每日 USD 預算檢查，並在 `llm_usage` 記錄每次呼叫的結果，且不儲存 prompt 或輸出

3.7 WHEN 建立 RCA context THEN the system SHALL CONTINUE TO 遮罩 secret、使用分隔符包住不可信資料、只納入已授權的程式片段，不新增程式碼讀取範圍或工具呼叫

3.8 WHEN HTTP 429/5xx 或傳輸錯誤發生 THEN the system SHALL CONTINUE TO 依 `model_max_retries` 做指數退避的傳輸層重試

3.9 WHEN 執行 CI THEN the system SHALL CONTINUE TO 通過 ruff、mypy 與 pytest（真實 PostgreSQL via pgserver），既有與移植的上游測試保持通過，新模組帶 `# Provenance:` 標頭並通過 `scripts/reuse_ledger.py --check`，`src/ghosttrace/_vendor/` 不被修改
