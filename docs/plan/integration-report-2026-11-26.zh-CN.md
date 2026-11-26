# 第三阶段集成报告（2026-11-26）

> Kiro IDE。范围：负责人第三阶段第 1、2 项，即集成合并和事务提交时序问题。按要求**未部署、未操作实验主机**。

## 1. 集成分支

分支 `integration/2026-11-26`，从 `main`（`d4eb06a`）切出，全部使用 `--no-ff` 合并，没有 rebase，也没有 force push。

| 顺序 | 来源 | 合并提交 | 冲突 |
|---|---|---|---|
| A | `feat/incident-workflow-reconciliation` `31fe848` | `6ca013b` | 无 |
| B | `feat/historical-alert-reconciliation` `1ec8db5` | `1d801c8` | 4 个文件，见下 |
| C | `feat/playwright-console-acceptance` `4f3bf61` | `fd754eb` | 无 |
| D | `feat/layertrace-live-acceptance` `4f318c9` | `7c20b2e` | 无 |
| P0 | `fix/transaction-commit-before-response` `df349bf` | `6c33e1e` | 无 |

A 与 B 的冲突都是两边各自追加内容，解决方式是同时保留：

- `src/ghosttrace/incidents/workflow.py`：A 增加了 `RECONCILE_*` 和 `transition(reconcile=)`，B 增加了 `SECURITY_CATEGORY`/`CONTAIN_FROM`/`REOPEN_ACTOR` 和 `transition(security_review=)`。合并后 `transition()` 先判断协调路径，再判断 `contained` 路径，最后走普通校验。`reconcile` 的来源状态集合不含 `contained`，两条路径互不重叠。
- `apps/web/src/pages/Incidents.tsx`：两个组件的导入都保留。
- `apps/web/src/i18n/en.ts`、`zh.ts`：A 的 `recovery`/`reconcile` 块和 B 的 `securityReview` 块都保留。
- `docs/api/openapi.json` 和 `schema.d.ts` 由 git 自动合并；合并后重新生成，结果与合并结果相同。

## 2. 检查结果

测试数量取自集成 CI 的实际日志，没有把各分支的数量相加。

| 检查 | VPS 本地（`7c20b2e`） | 集成 CI 45734750948（`7c20b2e`） | 集成 CI 45738680851（`6c33e1e`，含 P0） |
|---|---|---|---|
| ruff | 通过 | 通过 | 通过 |
| mypy | 通过（160 个文件） | 通过 | 通过 |
| pytest `-m "not docker"` | 784 passed | 784 passed | **790 passed** |
| sandbox 策略测试 | — | 22 passed | 22 passed |
| Vitest | 79 passed（11 个文件） | 79 passed | **79 passed** |
| TypeScript typecheck / build | 通过 | 通过 | 通过 |
| Playwright（Chromium，4 个视口） | 103 passed | 103 passed | **103 passed** |
| reuse ledger `--check`（all / core） | 通过；57.6 % / 65.1 % | 同左 | 同左 |
| secret scan | 0 findings | 0 findings | 0 findings（685 个文件） |
| pip-audit / pnpm audit | — | 无已知漏洞 | 无已知漏洞 |
| OpenAPI 与代码一致 | 重新生成无差异 | `test_committed_openapi_matches_the_app` 通过 | 同左 |

说明：全仓的 upstream 占比 57.6 % 低于目标区间 65–75 %（core 范围 65.1 % 在区间内）。占比下降来自 A–D 新增的自有代码。`--check` 只检查 provenance 头，所以仍然通过；这一点如实记录，没有为凑占比做任何改动。

## 3. P0：写接口在响应前提交

Spec 是 `.kiro/specs/transaction-commit-before-response/`，在写代码之前先提交（`111b303`）；证据在 `docs/evidence/p0-commit-2026-11-26/`。

- **确认问题**：FastAPI 0.162 中，默认作用域 yield 依赖的收尾在响应发出之后执行。`get_session` 的 `commit()` 就在这个收尾里。
- **审计**：从真实路由表列出全部 48 个非 GET 路由。负责人列出的 6 类关键写接口共 25 个，均在本次修复范围内；runner 任务生命周期接口一并纳入，原因见 requirements.md。其余 23 个已审计，本次不改。
- **复现**：新测试在真实 uvicorn 上运行，修复前有 5 个失败：
  - 事故状态转换后立即读取，仍是旧状态；
  - 实验注入后立即读取，返回 404；
  - 审批后立即读取，列表为空；
  - 用同一个 key 立即重试，返回 500；
  - 提交失败时，服务器先发出成功响应，再断开连接。
- **修复（`df349bf`）**：在 `api/deps.py` 增加 `WriteSession = Depends(get_session, scope="function")`，25 个关键写接口改用它。`get_session` 本身和其他路由不变，D 在同步路由里加的显式提交已删除。
- **修复后**：6 个新测试全部通过。提交失败时返回 500，业务行、转换记录、审计、实验、任务和幂等记录都没有留下数据，`chain.verify` 为 ok，同一个 key 可以重新提交。全量 790 passed；分支 CI 45738122420 和集成 CI 45738680851 都通过。
- **待负责人决定**：其余 23 个写路由（遥测、`security/decide`、探针、runner 注册与心跳、targets、identities）是否跟进修复。

## 4. 文档

本次在集成分支上同步了以下内容：

- README（英文和中文）：测试数改为集成 CI 的实际数，并说明 Playwright 线上只读验收为 NOT_RUN；
- limitations：新增「尚未上实验主机」和「commit before response」两节；
- RL 主记录：没有 RL 状态变化，只说明集成分支尚未部署；
- 五个 Spec 的 tasks；
- Kiro 使用记录。

RL-04 仍是 NOT_RUN。

## 5. 未做的事，以及下一步需要的授权

本阶段按要求没有执行以下各项：部署、PostgreSQL 备份、0005 迁移、A 的 dry-run、C 的线上只读验收、D2、冒烟测试。

建议的下一步顺序如下，每一步都等负责人单独授权后才执行：

1. **部署前**：确认 0 个活动实验、0 个未完成任务；执行 `pg_dump` 全库备份并记录 sha256。把备份恢复到一个临时数据库，以验证回滚方案；在这个副本上独立验收 B 的 `0005`：upgrade、表结构与约束检查、downgrade、再 upgrade，确认不改动已有行。
2. **部署**：在 `main` 合并集成分支之后（合并需要负责人在对话中明确同意），按 runbook 的单机流程带 `/etc/ghosttrace/compose.override.yaml` 部署全部合并后的版本；复核 8080 的两条监听，并从靶场容器访问内网地址的 `/health/live`，确认遥测端口连通。
3. **A 的 dry-run**：部署后由 operator 读取 `GET /api/v1/reconciliation/incidents`，把报告提交负责人审核。实际协调、B 的安全复核、`/health` 请求，都需要再次单独授权。
4. **最终验收**：
   - C 的评委只读验收（令牌通过环境变量提供）；
   - D2：按 `d2-plan.md` 提交最终的环境变更与回滚方案，等授权后执行；
   - GT-F001、GT-F002、GT-F004 冒烟：所有实验完整恢复，审计链校验通过。
