# Design — P0 写接口在响应前提交事务

## 修复

在 `src/ghosttrace/api/deps.py` 增加一个类型别名：

```python
WriteSession = Annotated[AsyncSession, Depends(get_session, scope="function")]
```

关键写接口把 `session: Annotated[AsyncSession, Depends(get_session)]` 改为 `session: WriteSession`。`get_session` 函数本身不变：同样的 `commit()` / `rollback()`，只是收尾时机从「响应发出之后」提前到「路由函数返回之后、响应发出之前」（FastAPI `function_stack`）。

效果：

- 提交成功后才发送响应（R-1、R-3）；
- 提交抛出异常时，`get_session` 回滚并重新抛出；异常发生在响应开始之前，由已有的 `Exception` 处理器转换成 500 `internal_error`（R-2）；
- 幂等记录与业务写入一起提交后，客户端才拿到响应，立即重试时 `replay()` 能读到记录（R-4）。

同步路由 `settings_api.layertrace_sync` 改用 `WriteSession`，并删除 D 中加的显式 `commit()`。

### 为什么不选其他方案

| 方案 | 不选的原因 |
|---|---|
| 把 `get_session` 改成全局函数作用域 | 改变所有路由（包括读接口、探针、遥测）的生命周期，负责人明确要求不擅自重构全局 Session 生命周期 |
| 每个路由末尾手写 `await session.commit()` | 每个路由都要改返回路径，容易漏；错误路径下的提交语义也要逐个确认。函数作用域由框架保证，改动只在参数声明上 |
| 中间件里延迟发送响应 | 要缓冲响应体，并与 `BaseHTTPMiddleware` 交互，范围更大 |

### 需要确认的细节

- **同一请求中不能出现两个会话**：FastAPI 的依赖缓存键包含作用域，函数作用域和请求作用域的 `get_session` 会得到两个不同的会话。关键写接口的依赖树里只有路由参数这一处取会话（`require_role`、`require_runner` 不取会话），修复后由 R-6 的测试检查「每个关键写接口恰好一个函数作用域会话、没有请求作用域会话」。探针接口的 `require_probe` 也取会话，所以探针不在本次范围内。
- **错误路径中的显式提交**：`apply_to_lab`、`runners.register`、`complete_job`、遥测路由会在抛出 `api_error` 之前显式提交（保留簿记）。函数作用域不改变这一点：显式提交照常执行，随后抛出的异常让 `get_session` 回滚，此时已无未提交内容。
- **后台工作**：审计确认没有路由把请求会话交给后台任务或线程，函数作用域提前关闭会话不会影响它们。

## 测试

新文件 `tests/integration/test_commit_before_response.py`：

| 测试 | 方法 | 对应需求 |
|---|---|---|
| 路由表守卫 | 遍历 `create_app()` 的真实路由，检查关键写接口的会话作用域和数量；其余写接口必须在已审计清单中 | R-5、R-6 |
| 立即读取 | 进程内启动真实 uvicorn（随机端口），把 `AsyncSession.commit` 包一层 0.5 秒延迟；对事故状态转换、诊断任务创建、实验注入，写接口返回后立即用另一个请求读取 | R-1、R-3 |
| 幂等重试 | 同上环境，诊断任务创建返回后立即用同一个 key 重试，得到同一个 `job_id`，任务表只有一行 | R-4 |
| 提交失败 | 让 `commit` 抛出异常；事故状态转换返回 500，`workflow_status`、`incident_transitions`、`audit_events`、幂等记录都没有变化；`chain.verify` 为 `ok` | R-2 |

延迟只用来稳定地放大时间窗口：修复前，响应在提交之前发出，延迟让「立即读取」必然看到旧数据；修复后，响应要等提交完成，延迟只让请求变慢。
