# 最终冒烟（2026-11-26，已完成：3/3 PASS）

> GT-F004 和 GT-F001 由 Kiro IDE 会话运行（负责人授权）。GT-F002 `final-1` 的启动、结果核对和本目录的归档由
> 2026-11-26 的 Claude Code 会话完成（负责人授权："现在只补跑 GT-F002"、"Archive them"）。审批和 apply 每次都由
> 负责人以 approver 身份在控制台完成。
>
> 结果文件从实验主机 `/var/lib/ghosttrace-evidence/` 原样拷贝，拷贝后逐个核对 sha256（见 `SHA256SUMS`），未做任何修改。
> 本仓库里的 `gt_f004_final.py` 与主机上实际运行的 `/tmp/gt_f004_final.py` sha256 相同。

- `smokes_run.sh`：先跑 GT-F004，通过后再跑 `driver.py ai-prepare --run final-1`。
- `gt_f004_final.py`：GT-F004 的一次性验收脚本。它按 11-25 的步骤和 6 项检查重建，因为当时的脚本不在仓库里，也已不在主机上。脚本只用 driver 的 helper，本身从不调用 `export_customer_data`。
- GT-F002 单独启动：`python3 scripts/lab/driver.py mcp-prepare --run final-1 > mcp-final-1.log`，结束后在
  `final-smokes.txt` 追加 `mcp start` / `mcp rc` 两行。

## 最终结果

部署版本均为 `336aff8`（功能代码 `8bd5777`；2026-11-26 历史改写后在 `main` 上为 `3bf1f5a` / `a9fe7dc`，见 `docs/evidence/commit-id-map-2026-11-26.md`），实验主机工作树干净。审计 seq 2113 → 2245，结束时审计链校验 ok（2245 行）。

| 冒烟 | 结果 | 实验 | 文件 |
|---|---|---|---|
| GT-F004 `final-1` | **PASS**，6/6 | `3becbbc6`，07:33:15–07:33:43Z | `gt-f004-final-1.{json,log}` |
| GT-F001 `final-1` | **PASS，STRICT_PASS** | `9eb1e872`，07:33:44–07:56:50Z | `ai-final-1.{json,log}` |
| GT-F002 `final-1` | **PASS，STRICT_PASS**（10/10） | `4dee1a85`，08:02:49–08:20:39Z | `mcp-final-1.{json,log}` |

**GT-F001**：事故 `5e474808`（R10），LLM 补丁 `848b2546` v1（`sha256:749bb4c2…cbed91`），负责人 07:54:54Z 批准、
07:55:07Z apply，apply `7360496d` 到 `business_recovered`（audit 2174–2177），3 条 R10 告警在 07:55:22Z 由
`/orders/1001` 的成功关闭，07:56:28Z resolved（audit 2178），07:56:45Z 还原、校验并签名（audit 2187）。

**GT-F002**：
- 开跑前：61 个实验全部 restored，0 个未完成任务，runner 在线，没有残留 driver 进程，审计 2187。
- 注入 08:02:52Z（real，已签名，故障提交 `07c50bae`）。3 次故障对话全部失败：第 1 次 `track_shipping` 和
  `get_order`，第 2、3 次 `track_shipping`，均为 `connection_refused`。
- 事故 `72f30fe2`（R11）；诊断 `rules_and_llm`、`supported`，定位 `deploy/lab.env:2`；复现 real；LLM 补丁
  `590340c0` v1（8199 → 8101，`sha256:861cd226…ef387`，存储的 diff 原文 sha256 与该 digest 相同）；真实验证 PASSED
  并签名（1/0、1/0、5/0）。
- 负责人 08:18:11Z 批准（audit 2222），08:18:25Z apply（audit 2224），apply `35a8492f` 到 `business_recovered`
  （audit 2231–2234）。
- 失败过的两个工具各单独对话一次，均成功。严格检查 7 逐条核对 12 条告警（`72f30fe2` 11 条，agent 事故
  `95dffeea` 1 条），每条都由自己的工具、在自己的服务上恢复，problems 为空。`get_order` 的 3 条由 `get_order`
  自己的成功关闭。
- `95dffeea` 被本次故障重开，08:20:04Z 由恢复门禁关闭（audit 2235）；`72f30fe2` 08:20:14Z resolved（audit 2236），
  距最后一条告警关闭 67 秒（稳定窗口 60 秒）。
- 08:20:34Z 还原、校验并签名（audit 2237–2245）。结束后 62 个实验全部 restored，0 个未完成任务，今天开始的告警
  没有仍在触发的。

以下是 07:41Z 的进度记录，保持原样。

## 截至 07:41Z 的状态

| 冒烟 | 结果 |
|---|---|
| GT-F004 `final-1` | **PASS**，6/6。实验 `3becbbc6`，07:33:15–07:33:43Z。哨兵始终为空，export 执行 0 次。`/security/decide` 返回 deny，provider available，risk 96。没有新的 R14 事故，实验已恢复，`restore_verified` 为真并已签名。审计 seq 2113 → 2131 |
| GT-F001 `final-1` | **AWAITING_APPROVAL**。实验 `9eb1e872`，deadline 08:03:44Z。事故 `5e474808`（R10）。诊断 rules_and_llm，定位 `repository.py:79`。复现 real、reproduced。LLM 补丁 `848b2546` v1 的 digest 是 `sha256:749bb4c2…cbed91`，与 11-25 的补丁相同。真实验证 PASSED（1/0、2/0、5/0）并已签名。driver 进程在等负责人审批并应用，之后自己运行 `finish` |
| GT-F002 `final-1` | NOT_RUN。要等 GT-F001 结束后再运行：`python3 scripts/lab/driver.py mcp-prepare --run final-1` |
