# Requirements — P0 写接口在响应前提交事务（transaction-commit-before-response）

> Kiro IDE 会话，2026-11-26。来源：D1 预演发现（`docs/evidence/rl04-2026-11-25/README.md`）。负责人第三阶段要求：
> 「单独建立 P0 Spec……首先审计所有关键写接口，重点关注事故状态转换、审批、补丁应用、实验注入与恢复、任务创建、
> 历史状态协调。复现并确认 commit-after-response 风险。优先采用最小范围修复，不擅自重构全局 Session 生命周期。
> 增加事务提交失败、立即读取、回滚及审计一致性测试。修复并通过 CI 后纳入最终集成版本。」

## 问题

`get_session`（`src/ghosttrace/db/session.py`）是 FastAPI 的 yield 依赖，未指定 `scope`，即默认的请求作用域。FastAPI 0.162 的执行顺序（`fastapi/routing.py` `request_response`）是：

1. 进入 `request_stack`，再进入 `function_stack`，执行路由函数；
2. 退出 `function_stack`（`scope="function"` 的依赖在这里收尾）；
3. **发送响应**；
4. 退出 `request_stack`（默认作用域的依赖在这里收尾，即 `get_session` 的 `commit()`）。

因此在 uvicorn 下，客户端先收到 2xx，事务才提交。由此产生三类风险：

- **R1 立即读取不一致**：客户端收到成功后立刻读取（控制台刷新、runner 下一步、验收脚本），可能读到旧状态。D1 中同步路由两次因此误判。
- **R2 提交失败但已告知成功**：`commit()` 失败（约束、序列化、连接中断）时，数据回滚，但客户端已收到 2xx。审批、补丁应用、实验注入这类操作会让人以为已经生效。
- **R3 幂等与重试**：Idempotency 记录和任务行在同一个事务里。客户端在提交前用同一个 key 重试时，`replay()` 看不到未提交的记录，重试会重复执行处理逻辑，然后在唯一约束上阻塞，最后返回 500 或重复操作。

现有测试使用 `httpx.ASGITransport`，它等整个 ASGI 调用结束才返回，因此测试从未暴露这个问题。

## 审计结果（2026-11-26，按真实路由表逐条列出）

路由表由 `create_app()` 实际生成（48 个非 GET 路由，其中 25 个关键写接口），除 `session.login/logout` 和 `security/scan` 外都用 `Depends(get_session)`，全部是请求作用域。

### 关键写接口（本 Spec 修复）

| 类别 | 路由 | 主要写入 |
|---|---|---|
| 事故状态转换 | `POST /incidents/{id}/transitions`、`/acknowledge`、`/security-review`、`/severity` | workflow CAS、`incident_transitions`、审计 |
| 审批 | `POST /patches/{id}/approvals`、`POST /approvals/{id}/cancel`、`POST /patches/{id}/reject`、`POST /diagnoses/{id}/patches/manual` | 审批记录、补丁状态、审计、幂等记录 |
| 补丁应用 | `POST /patches/{id}/apply-to-lab`、`POST /lab-applies/{id}/reconcile` | saga 意图、outbox 任务、审批消费 |
| 实验注入与恢复 | `POST /lab/experiments`、`POST /lab/experiments/{id}/restore` | 实验行、步骤任务、审计 |
| 任务创建与任务生命周期 | `POST /incidents/{id}/diagnoses`、`/reproductions`、`POST /diagnoses/{id}/patches`、`POST /patches/{id}/verifications`、`POST /jobs/{id}/cancel`；runner：`/runner/jobs/claim`、`/{id}/heartbeat`、`/{id}/complete`、`/{id}/fail`、`/{id}/cancelled`、`/{id}/artifacts` | 任务、租约、结果、产物 |
| 历史状态协调 | `POST /reconciliation/incidents:apply`、`POST /integrations/layertrace/sync` | 协调转换、补丁回退、证据行、来源状态 |

runner 任务接口归入「任务」：`claim` 在提交前把租约交给 runner，提交失败时任务仍是 queued，另一个 runner 可以再领一次，同一个实验任务会被执行两次；`complete` 在提交前回 200，提交失败时 runner 已清理工作目录，结果丢失。

### 已审计、本次不改（风险较低或不在负责人列出的范围内，记入 tasks 待决定）

| 路由 | 说明 |
|---|---|
| `POST /otlp/v1/traces`、`/events:batch`、`/telemetry/events` | 遥测接收。提交失败时数据丢失，但上游导出器本身会重发，检测在后台 sweep 中进行，不依赖立即读取 |
| `POST /security/decide` | AI Aegis 决定由调用方当场执行，deny 不依赖提交；提交失败会缺一条安全事件记录（审计缺口，不是放行） |
| `/probes*`（5 个） | `require_probe` 依赖也取 `get_session`，单改路由会得到两个会话，需要一起改；探针有心跳重发 |
| `POST /runners`、`/runners/enroll-challenge`、`/runners/register`、`/runners/{id}/revoke`、`/runner/heartbeat` | 运维操作或周期心跳 |
| `POST /targets`、`POST /identities:reassociate` | 低频配置 |

## 需求

1. **R-1 关键写接口在响应前提交**：上表「关键写接口」的每个路由，事务在响应发出之前提交；客户端收到 2xx 时数据已经持久化。
2. **R-2 提交失败不报成功**：提交失败时返回 500（`internal_error` 错误体），不返回 2xx；本次请求的业务行、`incident_transitions`、审计行和幂等记录全部回滚；审计链 `verify` 仍然 `ok`。
3. **R-3 立即读取一致**：在真实 HTTP 服务器（uvicorn）上，写接口返回 2xx 后立即发起的读取能看到写入结果。
4. **R-4 幂等重试**：同一个 Idempotency-Key 在第一次请求返回后立即重试，得到第一次的响应（replay），不创建第二个任务。
5. **R-5 最小范围**：不改变 `get_session` 本身和其他路由的生命周期；只把关键写接口的会话依赖改为函数作用域，并删除同步路由里为此加的显式提交。
6. **R-6 防回归**：有一个测试遍历真实路由表：关键写接口必须是函数作用域；其余写接口必须出现在「已审计、本次不改」清单中，新增写接口不能不经判断就沿用请求作用域。
7. **R-7 先复现**：修复前先在当前代码上运行新测试，记录失败结果作为复现证据，再修复并记录通过结果。
