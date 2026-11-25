# Requirements — RL-04 LayerTrace 在线适配器真实验收（layertrace-live-acceptance）

> Kiro IDE 会话，2026-11-25，负责人工作包 D。负责人原话：「启动真实独立 LayerTrace 实例；验证 GhostTrace 真实同步、数据映射、
> 重复同步、断线和恢复；保存完整脱敏实验证据；只有真实满足验收条件才允许 RL-04 改为 PASS。」
> 当前是第一阶段：只做只读调研和需求整理，代码未改，实验主机未操作。

## 现状（代码调研）

### 适配器
- 适配器代码在 `src/ghosttrace/adapters/layertrace/`。客户端只读，用 httpx 加 Bearer 令牌访问，所有响应都用 vendored 的 LayerTrace `2c50073` 契约模型校验。
- 读取的接口：
  - `/api/v1/status`
  - `/api/v1/incidents?limit=50`
  - `/api/v1/incidents/{id}/diagnoses`
  - `/api/v1/tasks?limit=50`
- 同步结果只写成 `Evidence` 行，不建原生事故：
  - `layertrace_incident`：`source_ref` 为 `layertrace:incident:{id}:rev:{revision}`；
  - `layertrace_task`：`source_ref` 为 `layertrace:task:{id}:{status}`。
- 同步入口 `POST /api/v1/integrations/layertrace/sync` 需要 operator 角色，并写审计 `layertrace.sync`。
- 状态 `layertrace_live` 来自进程内存里的 `last_probe()`，取值 connected 或 disconnected。

### 仓库与环境
- 上游镜像 `LayerTrace/` 的 HEAD 就是 `2c500731`，和 vendored 的契约模型没有差异。
- 已有测试只有 mock transport 下的契约测试，从没连过真实实例。
- LayerTrace 控制面加 worker 只依赖 Python 3.11 及以上和 PostgreSQL 16。它有自己的 compose 文件，也能不用 Docker 直接运行，但必须用独立的 venv，因为它的依赖版本和 GhostTrace 冲突。
- 从非回环地址用明文 HTTP 访问 LayerTrace 会被返回 426，除非 `PLAINTEXT_CLIENT_CIDRS` 包含来源网段。

### 调研发现的缺陷（真实验收很可能踩到）
- G1：同步中途 `diagnoses()` 失败（超时、5xx、契约违规）时异常没有被捕获，接口返回 500，也不记录来源错误。
- G2：2xx 响应但不是 JSON 时没有分类，直接抛出 `JSONDecodeError`。
- G3：不分页，只读第一页的 50 条；`next_cursor` 被忽略。
- G4：`layertrace_live` 只看进程内存，进程重启或多 worker 时状态不准，也永远不会显示 `stale`。
- G5：上游事故的 `state` 变了但诊断 revision 没变时，不会重新导入，导致证据里的状态过期。
- G6：契约违规的错误文本最多 300 字，可能带出上游字段值，在 integrations 详情中显示，需要脱敏。

## 需求

### 需求 1 — 真实独立实例
1.1 LayerTrace 使用镜像 `LayerTrace/` 在 `2c50073` 的代码，用独立 venv、独立 PostgreSQL 和独立进程（control plane 加 worker）运行。不修改上游代码，不复用 GhostTrace 的数据库。
1.2 LayerTrace 的令牌随机生成，只存在于主机上权限为 0600 的文件里，不进 git、日志、证据或对话。
1.3 种子数据如实标注来源：
    - 用 LayerTrace 自己的 replay 场景（`scenarios/*`，provenance 为 `replayed`）；
    - 或者用 cold_smoke 同样的公开 API 写入的合成事实，并标注为合成数据。
    - GhostTrace 侧导入后，必须保留这个来源：`replayed` 对应 `recorded_response_replay`。
    - 合成事实不能当作 observed 线上数据宣传。具体采用哪种方式，在任务 1 中实测后决定，并写进证据。

### 需求 2 — 真实同步与数据映射
2.1 GhostTrace 的真实进程配置 `LAYERTRACE_ENABLED=true`、URL 和令牌后：
    - 调用 `POST /integrations/layertrace/sync`，返回 `ok=true`，`imported` 大于 0；
    - `GET /integrations` 中 `layertrace_live` 显示 `connected`。
2.2 逐字段核对映射：直接从 LayerTrace 的 API 取原始响应并存为证据，与 GhostTrace 中的 Evidence 行逐项比对 upstream_id、fingerprint、state、severity、top_candidate、task status、error_class、provenance 和时间范围。
2.3 分页：上游条目超过一页时全部导入，即修复 G3，有界循环跟随 `next_cursor`，并设上限。

### 需求 3 — 重复同步
3.1 上游数据没变时，再次同步返回 `imported=0`，Evidence 行数不变。
3.2 上游变化后（新任务、诊断新 revision、事故状态变化）再次同步，只导入新增或变化的部分，即修复 G5。
3.3 两个同步并发执行时不产生重复行：加数据库唯一约束 `(project_id, source_ref)`，或者用 advisory lock。

### 需求 4 — 断线
4.1 LayerTrace 停止后再同步：
    - 返回 `ok=false`，`error=unavailable`；
    - 来源记为 degraded 或 unavailable，`layertrace_live` 显示 `disconnected`；
    - 不写入任何不完整的数据。
4.2 令牌错误时返回 `permission_denied`，来源错误码为 `permission_denied`，令牌不出现在任何输出里。
4.3 同步中途断线（G1）：返回 `ok=false`，整批回滚，不写半批数据，并记录来源错误。
4.4 非 JSON 响应（G2）记为 `contract_violation`。

### 需求 5 — 恢复
5.1 LayerTrace 重新启动后，同步恢复为 `ok=true`，状态回到 `connected`。如果断线期间来源已被 staleness sweep 标为 stale，恢复时要记录 `data_gaps`。
5.2 状态取自持久化的 `SourceStatus`，不取进程内存（修复 G4）。显示 connected、degraded、stale 或 disconnected，进程重启后仍然正确。

### 需求 6 — 证据与脱敏
6.1 证据放在 `docs/evidence/rl04-<date>/`，内容包括：
    - LayerTrace 的版本与启动参数，令牌只显示为 `***`；
    - 每一步的 GhostTrace 请求与响应；
    - LayerTrace 原始响应样本；
    - 映射核对表；
    - 断线和恢复的时间线；
    - 清理记录；
    - 每个文件的 sha256。
6.2 证据提交前用 `secret_scan` 扫描，并检查两点：令牌字符串不出现；URL 不带 userinfo。
6.3 契约违规的错误文本只记录字段路径和错误类型，不记录上游字段值（修复 G6）。

### 需求 7 — 判定与范围
7.1 只有需求 2 到 5 全部在真实进程上通过，`remote-lab-pending.md` 中的 RL-04 才改为 PASS。只通过一部分时记为 PARTIAL，并列出通过了哪些项。
7.2 不修改 vendored 代码，所有修复都在 GhostTrace 自有的适配器、路由和状态代码里完成。
7.3 不扩展到 RL-05、RL-12；不改 LayerTrace 上游。
