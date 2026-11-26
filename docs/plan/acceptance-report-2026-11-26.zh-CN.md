# 部署后验收进度报告（2026-11-26，A/B/C/D）

> Kiro IDE。部署版本 `336aff8`（功能代码 `8bd5777`）。按负责人本轮决策执行。所有只读核查都在只读事务中完成，审计 seq 不变；写入状态的只有 B 的 R12 验证，已获授权。

## 更新（06:07Z – 06:16Z，负责人第二轮授权）

- **A 已执行**：执行前重新核对 digest，结果一致，然后按 `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902` 执行。结果：
  - RH 6 个 → cancelled，RB 2 个 → resolved，补丁 `9181ed7b` → proposed；
  - `dec2d775` 和 `f50ae267` 没有标为 resolved，由 operator 通过已有的人工转换接口改为 cancelled，理由写明：历史恢复证据不合格、实验已验证复原、修复流程不再需要；
  - 审计 seq 2090 → 2102，最终计划为空，审计链 ok。
  - 证据：`docs/evidence/acceptance-2026-11-26/a-reconcile-apply/`。
- **B**：负责人接受 R12 的结果。R14 的复核链接和操作步骤见 `docs/evidence/acceptance-2026-11-26/B-R14-REVIEW-STEPS.md`，等负责人以 approver 身份提交。
- **C**：负责人正式接受 4/4 PASS，工作包 C 完成。
- **D2 已执行**：步骤 0–9 和 426 门禁全部 PASS，**RL-04 改为 PASS**。
  - 验收后没有保留 LayerTrace 接入：`.env` sha256 与修改前一致（`b6450911…de29`），`layertrace_enabled=False`，没有 rl04 残留，审计链 ok（2109 行）。
  - 证据：`docs/evidence/rl04-2026-11-26-d2/`。

以下是第一轮的记录，保持原样。

## A：历史事故协调（方案 (b)：只读核查，已完成，待最终授权）

证据：`docs/evidence/acceptance-2026-11-26/a-reconcile-audit/`。

- 两个事故共 17 条告警，全部在 2026-11-23 09:59:43 被同一个事件 `1c8ae048` 关闭。该事件是 order-mcp 上 `track_shipping` 的服务端 span，返回 200。逐条看：
  - **有效 12 条**：同一服务、同一工具，发生在告警开始之后。
  - **无效 5 条**：
    - `b5facc1f`、`edd25396`：失败的是 `get_order`，却被 `track_shipping` 关闭，属于用其他工具的成功当证据。`get_order` 自己的第一次有效成功在 11-24 01:22。
    - `ccb85be0`、`bbd2fa32`、`2aba1854`：调用方 support-agent 的告警，被工具服务端 order-mcp 的 span 关闭，属于另一个服务的成功。调用方第一次有关联的成功在 11-23 12:36。
  - 这 5 条正是 ADR-0017 修订（11-24）修掉的两种缺陷，发生在修复之前。
- **实验复原证据**：对应的 GT-F002 实验 `4d2184bd` 和 `97fbdfed` 都是 restored、real、`restore_verified=true`、已签名，检查项为 deployed、config_applied、health。
- **结论**：这两个事故**不能作为 RB 协调**，计划仍然跳过它们。后来出现的有效成功不是关闭这些告警的那次记录，不拿来补证据。
- **重新生成的计划**：`plan_digest` 仍为 `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902`，因为记录没有变化。内容：
  - RH 6 个改为 cancelled；
  - RB 2 个（`55f78d69`、`cba93b58`）改为 resolved；
  - 跳过 2 个；
  - 补丁 `9181ed7b` 回到 proposed。

  这与负责人原则同意的范围一致。
- **待负责人决定**：
  1. 是否授权按这个 digest 执行协调。需要负责人用 admin 身份调用 `POST /api/v1/reconciliation/incidents:apply`，或在控制台的协调卡上执行。
  2. `dec2d775` 和 `f50ae267` 怎么处理：维持现状，或由负责人通过人工转换改为 `cancelled`。

## B：历史告警治理

- **R12（已完成，授权内）**：04:18:09Z 用一次性只读容器在 lab 网络内发送 `GET http://support-agent:8103/health`，返回 200。
  - 现行规则在 10 秒内用同一服务、同一操作的成功（`route:/health`）关闭了告警 `9c5687b7`。
  - 门禁在 04:19:10Z 把 `e26ca776` 置为 resolved/resolved，理由是「recovered without a repair: alerts resolved by successes of their own operations」。
  - 审计新增 1 行（seq 2090），审计链 ok，没有新的 R12。
  - 证据：`docs/evidence/acceptance-2026-11-26/b-r12/`。
- **R14（待负责人复核）**：清单见 `docs/evidence/acceptance-2026-11-26/B-R14-REVIEW-LIST.md`。`383d4deb`（2 条告警）和 `a8a4b4b3`（1 条告警）都通过了 `review()` 的全部前置检查：
  - 每条告警都有 deny 且 executed=false 的记录；
  - `export_customer_data` 从未执行；
  - 没有进行中的 GT-F004 实验；
  - workflow 为 detected，可以转 contained。

  请负责人以 approver 身份在控制台提交，`expected_version` 为 1。复核过程不执行被禁止的工具。

## C：线上评委只读验收（已完成，授权内）

- 用现有 `judge-viewer` 凭证在 `https://gt.wulisu.top` 上运行，**4 passed**（1440 和 390 两个视口各跑两个测试）：
  - 评委只有 viewer 角色，10 个页面上都没有任何写操作按钮，也没有横向滚动；
  - 主线流程能看到 applied to lab、real run、verified。
- 凭证没有输出。在报告、日志和测试结果中逐字搜索凭证，命中 0 个文件。没有非 GET 请求，审计 seq 前后都是 2090。
- 证据：`docs/evidence/browser-2026-11-26/`。

## D：LayerTrace D2（方案已更新，待授权）

- `.kiro/specs/layertrace-live-acceptance/d2-plan.md` 已按 `336aff8` 更新，D2 不再部署 GhostTrace 代码。
- 只读资源检查（04:23Z）：
  - 内存 available 2175 MiB；磁盘可用 17 GiB；
  - `172.30.250.0/28` 没有冲突；没有 rl04 的残留；
  - `.env` 权限 0600，sha256 为 `b6450911…de29`。
- 环境变更分两阶段（tokens、full）：`.env` 先备份并记录 sha256；api 重建 3 次；LayerTrace 不发布任何端口。
- 回滚：用备份恢复 `.env` 并核对 sha256，再 `down -v` 删除全部 rl04 资源。
- 需要负责人：授权执行；决定验收后是否保留 LayerTrace 接入，默认不保留。

## 之后

A 的协调、B 的 R14 复核、D2 完成之后，进行 GT-F001、GT-F002、GT-F004 真实冒烟。其中的审批和应用由负责人操作，代理准备到 `awaiting_approval` 为止。
