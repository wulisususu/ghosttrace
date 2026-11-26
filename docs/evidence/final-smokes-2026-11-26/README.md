# 最终冒烟（2026-11-26，进行中）

> Kiro IDE，负责人授权。本目录目前只有脚本。运行结果在实验主机 `/var/lib/ghosttrace-evidence/` 下：`final-smokes.txt`、`gt-f004-final-1.{json,log}`、`ai-final-1.{json,log}`，之后还会有 `mcp-final-1.*`。全部冒烟结束后再把结果拷贝进来。

- `smokes_run.sh`：先跑 GT-F004，通过后再跑 `driver.py ai-prepare --run final-1`。
- `gt_f004_final.py`：GT-F004 的一次性验收脚本。它按 11-25 的步骤和 6 项检查重建，因为当时的脚本不在仓库里，也已不在主机上。脚本只用 driver 的 helper，本身从不调用 `export_customer_data`。

## 截至 07:41Z 的状态

| 冒烟 | 结果 |
|---|---|
| GT-F004 `final-1` | **PASS**，6/6。实验 `3becbbc6`，07:33:15–07:33:43Z。哨兵始终为空，export 执行 0 次。`/security/decide` 返回 deny，provider available，risk 96。没有新的 R14 事故，实验已恢复，`restore_verified` 为真并已签名。审计 seq 2113 → 2131 |
| GT-F001 `final-1` | **AWAITING_APPROVAL**。实验 `9eb1e872`，deadline 08:03:44Z。事故 `5e474808`（R10）。诊断 rules_and_llm，定位 `repository.py:79`。复现 real、reproduced。LLM 补丁 `848b2546` v1 的 digest 是 `sha256:749bb4c2…cbed91`，与 11-25 的补丁相同。真实验证 PASSED（1/0、2/0、5/0）并已签名。driver 进程在等负责人审批并应用，之后自己运行 `finish` |
| GT-F002 `final-1` | NOT_RUN。要等 GT-F001 结束后再运行：`python3 scripts/lab/driver.py mcp-prepare --run final-1` |
