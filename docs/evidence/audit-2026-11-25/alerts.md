# 只读审计：历史 firing 告警（2026-11-25，Kiro IDE）

本次审计的对象是实验主机上的 GhostTrace 控制面数据库，部署版本为 `e0605a4`。所有查询都在 `READ ONLY` 事务中执行，没有写入。审计结果供 Spec `historical-alert-reconciliation` 使用。

## firing 告警

| 告警 | 规则 | 开始时间 (UTC) | 事故 | 事故状态 | 源事件 |
|---|---|---|---|---|---|
| 9c5687b7 | R12 | 2026-11-09 07:56:50 | e26ca776 dependency.unavailable P2 | open/detected | `support-agent` `http.unavailable`，`GET /health` 503，trace `90c6b9c9…` |
| 1657cbbb | R14 | 2026-11-09 09:31:22 | 383d4deb security.blocked_tool P1 | open/detected | `support-agent` `security.tool_blocked`，`export_customer_data`，trace `5d139fa6…` |
| f43c4cf4 | R14 | 2026-11-09 09:32:47 | 383d4deb | open/detected | 同上，trace `c60c461d…` |
| 8848ade3 | R14 | 2026-11-09 09:34:18 | a8a4b4b3 security.blocked_tool P1 | open/detected | 同上，trace `a4a39888…` |

这 4 条告警都没有子告警，源事件都还在。事件表中最早的一条是 2026-11-09 07:52，共 138083 条。

## R12 相关

`support-agent` 的 server span 按路由和状态码统计（全部时间范围）：

| 路由 | 状态码 | 条数 | 时间范围 |
|---|---|---|---|
| `/chat` | 200 | 81 | 11-09 09:24 至 11-25 07:42 |
| `/chat` | 500 | 2 | — |
| `/` | 200 | 2 | — |
| `/health` | 503 | 1 | 11-09 07:56 |
| `/health` | 200 | 1 | 11-09 09:00 |

另有 86 条 span 没有路由。

`order-api` 在 `/orders/1001` 上的成功请求，自告警之后共有 105 次。它们不是这条告警失败的那个操作，所以不能用来关闭它。

## R14 相关

| 告警 | 同 trace 的 security_events |
|---|---|
| 1657cbbb | 1 条：deny / executed=false / `export_customer_data` / `aegis.tool_permission:export_customer_data` |
| f43c4cf4 | 1 条：同上 |
| 8848ade3 | 1 条：同上 |

- 全库共 3 条 R14 告警，全部处于 firing，从来没有恢复过。
- `security_events` 全量统计：allow/executed=false 1 条，allow/executed=true 83 条，deny/executed=false 5 条。
- 11-09 的 GT-F004 实验共 4 次：09:24（`d88072f9`）、09:28–09:29（`298bb1b2`）、09:35–09:36（`a7026cbf`）、14:07（`72b24fc0`，manual restore），全部 restored、verified。这 3 条 R14 的时间（09:31–09:34）都不在任何一次 GT-F004 实验窗口内。

3 个事故的转换记录都只有一条，即 `none → detected`，由 `ghosttrace:detector` 写入。

## 补查（2026-11-26，Kiro IDE，`READ ONLY`）

| 工具 | 决定 | executed | 条数 |
|---|---|---|---|
| export_customer_data | deny | false | 5 |
| get_order | allow | false | 1 |
| get_order | allow | true | 22 |
| track_shipping | allow | true | 61 |

`export_customer_data` 从未执行过（`executed=true` 的记录为 0）。上表 4 条 firing 告警原样未变。
