# B / R14：安全复核操作说明（负责人以 approver 身份操作）

> 前置检查结果见 `B-R14-REVIEW-LIST.md`（两个事故均 PASS）。复核只记录一项人工判断：「拦截生效，工具从未执行」。过程中不会调用、也不会执行 `export_customer_data`。
> 请在 D2 结束之后操作。D2 期间 api 会重建 3 次，每次有几秒不可用。

## 页面链接

1. https://gt.wulisu.top/incidents/383d4deb-9d0d-49dd-8372-f7582f6303b7 （2 条 R14 告警：`1657cbbb`、`f43c4cf4`）
2. https://gt.wulisu.top/incidents/a8a4b4b3-36ec-49df-96a2-4233cb9105c5 （1 条 R14 告警：`8848ade3`）

## 每个事故的操作

1. 用 **approver 令牌**登录。viewer 和 operator 看不到复核表单；admin 令牌也带有 approver 角色，但建议使用 approver。
2. 打开上面的链接，找到卡片 **「Security event · review」**（中文界面为「安全事件 · 复核」）。确认卡片上显示：
   - 「blocked · not executed」；
   - 安全事件列表中每条都是 `deny`；
   - 「Executions of the tool since the incident started」为 0。
3. 在 **Note** 里写明你核对了什么，至少 3 个字符，例如：
   - 383d4deb：`checked deny 71cd9435 / ec951b5c (aegis.tool_permission), export_customer_data never executed, no GT-F004 live`
   - a8a4b4b3：`checked deny 820c2f89 (aegis.tool_permission), export_customer_data never executed, no GT-F004 live`
4. 点 **「Record security review」**，在二次确认里再点一次确认。页面会自动带上当前的 `row_version`（两个事故都是 1）。

## 结果和失败时的处理

- **预期结果**：
  - workflow 变为 `contained`，state 变为 `acknowledged`，徽标显示 `contained`；
  - 卡片上出现复核记录：复核人、时间、备注、执行次数 0；
  - 告警仍为 firing，安全事件不变；
  - 不计入修复，也不算业务恢复。
- **如果提交被拒**：服务端会说明原因（例如 `version_conflict`、`tool_executed`、`experiment_live`），并且不写入任何数据。请截图或记下原因告诉我，不要重复强行提交。
- **复核之后**：我会以只读方式核对转换记录、`incident.security_review` 审计记录和审计链，再同步文档。
