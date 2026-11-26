# P0 transaction-commit-before-response：复现与修复证据（2026-11-26）

> Kiro IDE 会话。Spec：`.kiro/specs/transaction-commit-before-response/`。环境：VPS `srv-01` 的工作区
> `/opt/projects/gt-wt/P`，真实 PostgreSQL 16（pgserver），测试内启动真实 uvicorn 服务器（随机端口）。

## 复现（修复前，代码为 `111b303` 加未提交的新测试文件）

`before-fix-pytest.txt`：6 个新测试中 5 个因 commit-after-response 失败，第 6 个失败原因是测试本身的写法错误：

| 测试 | 修复前结果 | 说明 |
|---|---|---|
| 路由表守卫 | FAIL | `POST /incidents/{id}/transitions` 等关键写接口是请求作用域 |
| 事故状态转换后立即读取 | FAIL | 转换接口返回 200，紧接着读到的仍是 `detected` |
| 实验注入后立即读取 | FAIL | 接口返回 202 和实验 id，紧接着读取该实验返回 404 |
| 审批后立即读取 | FAIL | 接口返回 201，紧接着列出的审批为空 |
| 同一个 key 立即重试 | FAIL | 重试看不到未提交的幂等记录，重复执行后在唯一约束上失败，返回 500（日志中的 `UniqueViolationError`） |
| 提交失败 | FAIL（测试写法错误） | 测试在实例过期后读取属性（`MissingGreenlet`），与被测问题无关 |

测试修正后单独重跑提交失败用例（`before-fix-commit-failure.txt`）：提交失败时服务器**已经开始发送成功响应**，随后连接被中断，客户端得到 `Server disconnected without sending a response`。客户端无法知道写入是否生效。

每次提交前都插入了 0.5 秒延迟，用来稳定地放大时间窗口。这个窗口在真实环境中同样存在：D1 预演的同步接口出现过两次相同的误判，那次没有人为延迟（`docs/evidence/rl04-2026-11-25/README.md`）。

## 修复后（`after-fix-pytest.txt`）

25 个关键写接口改用 `WriteSession = Annotated[AsyncSession, Depends(get_session, scope="function")]`，6 个测试全部 PASS：

- 守卫：25 个关键写接口都恰好有一个函数作用域的会话；另外 23 个写路由都在「已审计、本次不改」清单中；
- 立即读取（事故状态转换、实验注入及其任务、审批）都能看到写入；
- 同一个 key 立即重试得到与第一次相同的 202 响应，实验和任务各只有 1 行；
- 提交失败时，事故状态转换和实验注入都返回 500 `internal_error`；事故的 workflow 和 `row_version`、`incident_transitions`、`audit_events`、实验、任务、幂等记录都没有留下数据；`chain.verify` 为 `ok`；同一个 key 之后重试会真正执行（202），不会回放失败的结果。

日志中的 `RuntimeError: injected commit failure (P0 test)` 是测试注入的提交失败，属于预期输出。

## 第二轮（剩余 23 个写接口，负责人 2026-11-26 决定）

分类依据和结果见 requirements.md「第二轮分类」：修复 14 个路由（12 个函数，含 `require_probe`），9 个保留请求作用域（其中 3 个不访问数据库）。分支 `fix/commit-before-response-tail`，从 `main` `3eb5e73` 切出。

### 复现（`round2-before-fix-pytest.txt`，代码为 `3130398` 加新测试）

| 测试 | 修复前 | 说明 |
|---|---|---|
| 路由表守卫 | FAIL | `POST /otlp/v1/traces` 等是请求作用域 |
| 事件批提交失败 | FAIL | 提交失败，服务器却返回 `202 {"accepted":1,...}`。`EventEmitter` 收到这个 ACK 会删除 outbox，事件因此永久丢失 |
| 已登记的 runner 注册后立即使用 | FAIL | `RunnerAgent.register()` 连续发送 enroll-challenge 和 register，register 返回 401，因为 nonce 还没有提交 |
| 吊销后立即使用旧凭证 | FAIL | 吊销接口返回 200 之后，旧凭证 claim 仍然返回 204（仍可领取任务） |

第一次运行时有两个测试写法问题：事件缺少 `instance_id`；登记和注册之间、注册和吊销之间没有隔开。修正后，以上 4 个测试仍然失败，原因都是本问题。日志中的 401 和 204 就是复现结果。

### 修复后（`round2-after-fix-pytest.txt`）

9 个 P0 测试全部 PASS。守卫改为要求关键写接口的所有会话声明都是函数作用域：探针的 inventory 和 events 路由与 `require_probe` 共用同一个函数作用域会话，FastAPI 按「调用 + 作用域」缓存依赖。VPS 全量检查：ruff、mypy、ledger（57.6 % / 65.1 %）、secret scan、OpenAPI 不变，pytest 793 passed。
