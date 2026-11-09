# GhostTrace 最终代码交付与验收报告（M0–M14，无 Docker 范围）

- 日期：2026-11-08
- 执行者：Claude Code（开发智能体，非 Kiro）
- 范围：连续自主开发指令 M0–M14 中**不依赖 Docker** 的全部工作；Docker 相关部分已编写代码与部署文件，但按指令未安装、未启动、未实机测试（NOT_RUN）。
- 结果用语：PASS / FAIL / NOT_RUN / BLOCKED（项目规则 §6.5）。

> **快照说明（2026-11-09 补注）：** 本报告记录的是 2026-11-08 无 Docker 阶段的状态，正文保持原样不改写。
> 下文的 NOT_RUN/BLOCKED 有多项已在 2026-11-09 的 EC2 Lab 主机上运行：
> - 镜像与栈、沙箱逃逸测试、Runner 身份、真实模型 Agent 为 PASS；
> - GT-F001 真实闭环、Lab 操作、分段验收、AI 修复为 PARTIAL。
>
> 当前状态以 [remote-lab-pending.md](remote-lab-pending.md) 为准。

## 1. 结论

| 项 | 结论 |
|---|---|
| 后端（采集→关联→Incident→诊断→LLM 校验→复现编排→补丁→验证判定→审批→Lab 应用编排→审计） | 本地 **PASS**（真实 PostgreSQL 16，309 passed，0 失败，0 跳过）；远端 CI：上一版 **FAIL**（287 passed / 2 failed，见 §3.1），修复后（`d8cd894`）远端 **PASS**（309 passed，[run 42493717252](https://github.com/wulisususu/ghosttrace/actions/runs/42493717252)） |
| 控制台（17 个画面，真实 API，中英双语，方向 C「Lab Report」设计） | **PASS**（23 个组件/页面/词典测试，typecheck、build 通过；浏览器中对照本地预览数据检查，375px 宽度无横向滚动） |
| AI Aegis 工具边界（GT-F004） | **PASS**（进程内真实 `ai-aegis`；被拒工具经哨兵文件证明未执行） |
| GT-F001 至规则诊断定位到故障行 | **PASS**（进程内执行实验仓库中的真实故障代码） |
| Lab 主机容器探针 → GhostTrace（库存、容器退出→任务中断→R0 Incident、未解析身份确认）与 OCSF 导出 | **PASS**（移植的探针代码 ↔ 真实应用 + PostgreSQL；Docker Engine API 以录制响应替代；在真实 Docker 上运行为 RL-12 NOT_RUN） |
| 复现/验证/Lab 操作的真实沙箱执行 | **NOT_RUN**（仅模拟 Runner 走通流程，结果标 `SIMULATED`，从未产生 `verified=true`） |
| 镜像构建、compose 栈、沙箱逃逸测试 | **NOT_RUN**（文件已编写，`uv` 步骤离线校验） |
| 真实 LLM（Agent、RCA、补丁生成） | **BLOCKED**（无模型端点） |
| 依赖与密钥扫描 | **PASS**（修复后 pip-audit、pnpm audit 均无已知漏洞；密钥扫描 0 发现） |

**没有任何一项修复在真实沙箱中被验证**；GT-F001 完整闭环（注入→…→审批→应用→业务恢复）的真实运行属于 RL-06/RL-07。

## 2. 里程碑

| 里程碑 | 状态 | 提交 |
|---|---|---|
| M0 工程基础、上游移植、ADR | PASS | `vendor: …`（三步导入）、`build: …`、`M0: …` |
| M1 客服 Agent 靶场 | PASS（真实模型 BLOCKED） | `M1` |
| M2 采集、API 核心、Incident 检测 | PASS | `M2` |
| M3 LayerTrace 集成与规则诊断核心 | PASS（在线适配器 NOT_RUN） | `M3` |
| M4 AI Aegis 安全集成 | PASS（sidecar 容器 NOT_RUN） | `vendor: …SDK…`、`M4` |
| M5–M6 Incident 中心、规则诊断 | PASS | `M5-M6` |
| M7 LLM 根因 + 确定性校验 | PASS（真实模型 BLOCKED） | `M7` |
| M8–M9 复现、补丁生成 | PASS（真实沙箱 NOT_RUN；LLM 补丁 BLOCKED） | `M8-M9` |
| M10–M11 验证引擎、远程 Runner | PASS（Docker 执行器 NOT_RUN） | `M10-M11` |
| M12 审批、应用到 Lab、Fault Lab | PASS（真实 Lab 应用 NOT_RUN） | `M12` |
| M13 英文控制台 | PASS | `M13` |
| M14 集成、部署文件、文档、扫描、交付 | PASS（Docker 部分 NOT_RUN） | `M14` |
| M14+ 探针接入（L15）、任务中断（L9）、身份重关联（L10）、OCSF（A11） | PASS（真实 Docker 上的探针 NOT_RUN，RL-12） | `vendor: …unresolved/probe_service…`（两步）、`M14+` |

逐项细节与命令：`docs/plan/development-progress.md`。

## 3. 测试结果（实际命令与输出）

| 命令 | 结果 |
|---|---|
| `.venv/bin/python -m pytest -q -m "not docker"`（`/opt` 检出） | **309 passed**（LayerTrace 上游移植 143，其余为单元、集成、契约、迁移与靶场测试），0 failed，0 skipped |
| 同上，在 `/home/claude/gt-ci-repro` 的全新克隆 + `uv sync --locked` 中按 CI 步骤逐条执行 | **309 passed**；ruff、mypy、沙箱挂载策略步骤（22 passed，跳过守卫通过）、台账、dry run（退出码 2）、密钥扫描全部通过 |
| `pytest -m security`（`make test-security`） | 69 passed（脱敏、Diff 策略、沙箱参数与超时清理、沙箱挂载路径策略、Aegis 决策、安全 API、sidecar、GT-F004 哨兵、OCSF 导出、Docker 代理只读白名单、部署文件边界） |
| `cd apps/web && pnpm typecheck && pnpm test && pnpm build` | typecheck 通过；**23 passed**；构建成功 |
| `ruff check src tests examples scripts conftest.py` | All checks passed |
| `mypy src/ghosttrace examples/customer-support-agent/src` | no issues（144 个文件） |
| `scripts/reuse_ledger.py --check`（两种口径） | 来源头齐全；全树 63.6%，核心范围 72.3% |
| `scripts/secret_scan.py` | 0 findings / 418 个受控文件 |
| `pip-audit`（锁定的全部 Python 依赖） | No known vulnerabilities found |
| `pnpm audit` | No known vulnerabilities found |
| `scripts/sandbox_attack_tests.py`（无 `--execute`） | 打印计划命令，退出码 2 = NOT_RUN（按设计） |

### 3.1 远端 CI 记录与验收口径

- **验收标准改为远端 CI 的可复现结果**；本地结果只作参考。本报告此前写的「289 passed」只在 `/opt/projects/ghosttrace` 检出下成立。
- 远端 GitHub Actions（`ubuntu-24.04`，检出到 `/home/runner/work/ghosttrace/ghosttrace`）实际结果：**287 passed / 2 failed**——
  `test_attack_plan_uses_the_production_sandbox_flags`、`test_attack_script_never_runs_docker_without_execute`。
- 根因：`hardened_run_args` 用原始字符串前缀 `startswith("/home")` 拒绝挂载，CI 检出路径恰好在 `/home` 下，攻击套件目录被误拒；
  同时该检查不做规范化（`/opt/../root`、指向 `/etc` 的软链接都能绕过），且会误伤 `/homework` 之类路径。本地在 `/opt` 下运行所以未暴露。
- 修复（`src/ghosttrace/runner/executors/docker.py` 的 `validate_mount_source` / `validate_mount_target`）：
  绝对路径 + 存在 + 解析软链接后判断；明确禁止 `/`、`/etc`、`/root`、`/proc`、`/sys`、`/dev`、`/boot`、`/run`、`/var/run`、
  `/var/lib/docker|containerd|kubelet|rancher`、`/usr`、`/bin`、`/sbin`、`/lib*`、`/snap`，任何 socket，`/home` 本身、用户主目录及其祖先，
  路径中或目录直接包含凭据项（`.ssh`、`.aws`、`.kube`、`.docker`、`.config`、`.env`、`.git-credentials` 等）；
  再要求位于调用方显式给出的**专用测试目录白名单**内（攻击脚本：`deploy/lab-host/attack-tests`；执行器：可信故障目录 `faults/` 与本作业临时工作区），
  白名单项本身过宽（`/`、主目录或其祖先、受保护路径）时不授予任何权限；拒绝会改变 `--mount` 选项的字符（`,`、`=`、空白）。没有放宽任何挂载限制。
- 新增 `tests/unit/test_sandbox_mount_policy.py`（20 项：CI 式主目录下检出可挂载、主目录与祖先拒绝、`..` 穿越、软链接逃逸、socket、凭据、
  选项注入、空/过宽白名单）；CI 新增独立步骤显式运行该文件与上述两项测试，出现 skipped/deselected 即失败。
- 复现方式：在 `$HOME` 下全新克隆仓库，修复前两项测试失败（与远端一致），修复后通过。修复后远端 CI（`d8cd894`，[run 42493717252](https://github.com/wulisususu/ghosttrace/actions/runs/42493717252)）：backend、web、dependency-audit 三个作业全部成功；`pytest` **309 passed**，沙箱挂载策略步骤 **22 passed**（在 `/home/runner/work/ghosttrace/ghosttrace` 检出下执行，无跳过），dry run 输出 NOT_RUN（按设计），密钥扫描 419 个文件 0 发现。

### 3.2 P0 修复：验证判定 fail closed（2026-11-08）

外部评审指出：回放为空时 `verdict()` 跳过回放校验，三份绿色报告即可得到 `PASSED`，真实模式下写成 `verified=True`。
已修复为：回放次数必须等于 Manifest 约定（两轨索引精确）、before 每次匹配故障签名、after 每次不匹配、三份报告执行了所选测试、
环境证明完整（基线提交、两个镜像 sha256 digest、锁摘要一致、资源限制、Runner 版本）；任一缺失返回 `INCONCLUSIVE`。复现分类同样要求精确次数与环境。
本地 318 passed（`/opt` 与 `$HOME` 全新克隆两处）；远端 CI（`c6c1cea`，[run 42496716297](https://github.com/wulisususu/ghosttrace/actions/runs/42496716297)）**PASS**，318 passed。细节见 `development-progress.md`。

### 3.3 P1 修复：会话绑定唯一凭据（2026-11-08）

外部评审指出：`GHOSTTRACE_TOKENS` 允许多个令牌共用同一 `actor_id`，而 Cookie 校验只按 `actor_id` 找第一个匹配项，
用只读令牌登录后可能取回同名管理员令牌的角色（仅在重复 actor 配置下成立，默认配置不受影响）。
已同时采用两项措施：配置加载时（所有环境，不只生产）拒绝重复 `actor_id`、跨 actor 复用的密钥与格式错误的条目；
会话 Cookie 写入该令牌的**带密钥凭据 ID**（以会话密钥做 HMAC，不是可离线爆破的明文哈希），每次请求都按「actor + 凭据 ID」重新解析，
令牌被移除或轮换后旧会话立即失效，Cookie 中的角色不被信任，旧格式（只有 actor）的 Cookie 一律拒绝。
本地 336 passed（`/opt` 与 `$HOME` 全新克隆两处）；远端 CI（`30aecb0`，[run 42497436888](https://github.com/wulisususu/ghosttrace/actions/runs/42497436888)）**PASS**，336 passed。

### 3.4 评审修复批次（2026-11-08）

- P0：实验 PostgreSQL 获得有大小上限、随容器销毁的可写 tmpfs（`PGDATA`），并以 TCP `pg_isready` 就绪门禁；失败立即停止并清理。
- P1：所有 Docker/git 步骤校验退出码并在失败时清理；POST 回放必须携带精确 body（来源只能是故障目录，未知则拒绝）；
  Diff 白名单按整段路径匹配；故障签名的 `route`、`top_frame_file` 参与匹配；补丁后仍以其他形式报错判 FAILED。
- P2：作业目录、worktree、bundle、每补丁镜像在作业后清理；请求体上限按实际收到的字节执行。
- 以上在真实 Docker 上的行为仍为 **NOT_RUN**（RL-06/RL-08）：控制流以记录式 `docker` 替身验证。本地 392 passed（两处）。

测试隔离说明：Mock/Fake 只用于隔离外部依赖——模型厂商（`httpx.MockTransport`）、LayerTrace 在线实例（以其 vendored 响应模型构造）、Docker（模拟 Runner 与 subprocess 记录器）。模拟结果在数据库、API、UI 中均标为 `simulated`，永远不能被批准。

## 4. 扫描发现与处理

| 发现 | 处理 |
|---|---|
| pytest 8.4.2：PYSEC-2026-1845（`/tmp/pytest-of-{user}`） | 升级 pytest 9.2.0、pytest-asyncio 1.4.1.post1；全部测试通过 |
| npm：react-router 开放重定向（生产依赖，1 high + 5 moderate） | react-router-dom 7.18.5 |
| npm：vitest / tinypool 远程代码执行（critical，开发依赖）、vite / esbuild 开发服务器问题、postcss | vitest 4.1.12、vite 6.4.5、@vitejs/plugin-react 4.7.0、postcss 8.5.32 |
| 密钥扫描门禁因两个故意伪造的测试令牌失败（CI 一直会失败） | 按扫描器约定改为 `fake-token-…`，相关测试重跑通过 |

## 5. 本阶段发现并修复的缺陷

1. 靶场 OTLP 导出未带 ingest 令牌，真实部署会被 GhostTrace 以 401 拒绝 → `otlp_headers()`，并用本地 HTTP 接收端做真实导出测试。
2. 前台沙箱超时只杀掉 `docker run` 客户端，容器继续运行 → `_run_sandbox` 超时后按名称删除容器（单元测试）。
3. `support-order-api` 入口指向不存在的模块；`python -m ghosttrace.security.aegis_engine` 无入口。
4. Runner CLI 无法配置靶场 compose 文件与源码符号链接。
5. 路由注册与周期清扫在模块缺失时静默跳过 → 改为严格导入；移除未实现的 `search` 占位。
6. LayerTrace `retention.py`（L18）未移植 → 已改写并移植上游测试（ADR-0011）。
7. 移植的 LayerTrace 探针无法向 GhostTrace 上报（无探针 API；库存接口缺失会让探针在上传事件前失败），L9 因此从未收到容器退出事实 → 改写 `api/probes.py`、移植 `probe_service.py`/`unresolved.py`、接线 L9、身份权威开关（ADR-0012）。
8. 探针镜像草稿复制了不存在的 `src/ghosttrace/_vendor/__init__.py`（命名空间包），构建会失败 → 离线复现镜像布局时发现并修正。
9. `scripts/vendor_layertrace.py` 把 `__pycache__` 字节码写入 UPSTREAM_FILES.md → 已排除。
10. 控制台：LLM 开关在未配置模型时默认勾选；before/after 三栏在窄卡片中被挤压；长值溢出；手机宽度横向滚动；时间格式随浏览器语言变化 → 均已修复并在浏览器中复查。

## 6. 与规则 / PRD 的差异（保守实现，待负责人裁决）

| 差异 | 现状 | 依据 |
|---|---|---|
| **前端开工门槛**（规则 §9：GT-F001 全流程真实跑通后才写前端） | 门槛未满足（真实 Docker 闭环未运行），但连续开发指令明确要求 M13 完成英文控制台；控制台基于已冻结的 OpenAPI 与真实 API 构建，模拟数据处处标 `SIMULATED` | 用户指令 vs 规则 §9 冲突，记录于此 |
| 沿用比例口径 | 全树 63.4%（低于 65–75%），§2.3 核心范围 72.2%；未为凑数改任何文件的来源类别 | `docs/upstream-integration.md#reuse-ratio` |
| L19/L20 提议新增沿用项 | 已实现并测试，标注「proposed additions」 | 实施计划 §10 |
| 保留策略改动 | 被补丁/复现引用的诊断不删除 | ADR-0011（待确认） |
| 身份权威开关与探针 API 改写 | 默认遥测自注册（开发环境无探针）；`probe` 模式按 LayerTrace 语义由探针命名实例；探针 API 去掉 ZSvirt 分支、凭据仅限探针路由 | ADR-0012（待确认） |
| 目录结构偏离 PRD §4.3 | 单一 `ghosttrace` 命名空间 | ADR-0001 |
| 故障编号 | GT-F001…F004 + F006 | ADR-0010 |
| 基础镜像 digest | 仅按 tag 固定（无法离线解析 digest） | RL-09 |
| L15 Docker 探针 | 探针代码与控制面接入已测试；在真实 Docker 上运行 NOT_RUN | 台账 L15、RL-12 |
| A11 OCSF 导出（P1） | 仅工具执行决策（class 1007），拉取式，无 SIEM 推送；安全事件本身无哈希链见证字段 | 台账 A11、`docs/limitations.md` |
| Kiro | 全部开发由 Claude Code 完成，未伪造 Kiro 记录；`.kiro/` 清单注明非 Kiro 产出 | `docs/kiro-usage.md`、规则 §12 |

未修改用户维护的规则文档 `docs/project-rules.zh-CN.md`。

## 7. 待在 Lab 主机执行（NOT_RUN / BLOCKED）

见 `docs/plan/remote-lab-pending.md`：RL-01 rootless Docker；RL-02 镜像与栈；RL-03 真实模型（BLOCKED）；RL-04 LayerTrace 在线适配器；RL-05 Aegis sidecar 容器；RL-06 真实复现/验证（GT-F001 5/5）；RL-07 Lab 操作（GT-F002/F003 ≥3，GT-F004 危险动作 0 次）；RL-08 沙箱逃逸测试；RL-09 镜像 digest；RL-10 只读根文件系统兼容性；RL-11 systemd 加固与 rootless socket；RL-12 Lab 主机容器探针。操作步骤：`docs/runbooks/remote-lab.md`。

## 8. 安全与约束遵守情况

- 未安装/启动 Docker，未连接任何远程 Docker 主机；控制面与 API 从不暴露 Docker socket，无任意 Shell、未校验 Git URL 或无限制 Docker API。
- 未使用真实生产凭据；本地预览的令牌随机生成并保存在 git 忽略的 `var/`；密钥扫描 0 发现。
- 未对任何真实业务系统注入故障；故障只作用于实验仓库与带 `ghosttrace.lab=true` 标签的容器（代码层门控）。
- 未推送、未创建远程仓库、未部署公网、未调用付费 API；只创建本地提交（用户已授权），无破坏性 Git 操作。
- 外部网络访问仅限：安装/升级依赖（PyPI、npm）与依赖漏洞库查询（pip-audit、pnpm audit），均为用户 M14 指令要求的依赖扫描。

## 9. 如何复核

```bash
uv sync --all-packages --locked
make lint typecheck test test-security test-web ledger audit
make preview        # 本地控制台（脚本化模型 + 模拟 Runner，仅供开发检查）
```
