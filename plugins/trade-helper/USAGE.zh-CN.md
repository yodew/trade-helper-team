# Trade Helper 使用与排障手册

## 外贸员常用说法

记录或更新客户：

```text
记录客户：John Smith，ABC Trading，john@example.com，美国，标签：新客户、重要客户，对厨房收纳盒感兴趣
```

```text
给 ABC Trading 补充标签“意向客户”，下周三继续跟进报价
```

查询客户：

```text
查询 ABC Trading 这个客户
```

```text
列出美国的重要客户，筛选对厨房用品感兴趣且本月需要跟进的客户
```

生成并预览邮件：

```text
根据“桌面/sample-images”目录，为 ABC Trading 生成英文样品邮件并预览，不要发送
```

```text
给标签为“意向客户”的客户分别生成个性化邮件，附件使用“下载/新品样品”，先让我确认
```

只有在核对收件人、主题、正文和附件后，才回复“确认发送”。

预览后可以直接说“把正文第二段改为……”。系统会保留原收件人和图片附件，只更新邮件内容；修改前的确认信息会自动失效，必须以最新预览为准确认发送。

## 邮箱配置

在对话中输入“配置发件邮箱”，或在插件目录运行：

```bash
uv run trade-helper configure email
```

向导支持 QQ 邮箱、163 邮箱、腾讯企业邮箱、阿里企业邮箱、Gmail、Google Workspace、Outlook 和 Microsoft 365，也支持其他 SMTP 邮箱。向导会测试登录、限制配置文件权限，并在你明确同意后向自己的邮箱发送测试邮件。

常见问题：

- 登录失败：确认已开启 SMTP，并填写授权码或应用专用密码。
- 连接超时：检查公司网络、防火墙或邮箱服务商状态。
- Gmail/Outlook：通常需要开启两步验证后创建应用专用密码。
- 企业邮箱：服务器地址可能由管理员定制，请以企业邮箱后台说明为准。

## 环境检查

在对话中输入“检查外贸助手”，或运行：

```bash
uv run trade-helper healthcheck
```

重新运行安装器会保留客户数据，并在修改客户端配置前建立带时间戳的备份。

## 管理员手动测试

以下命令仅用于开发和排障，普通用户无需使用。

```bash
uv run trade-helper customer search --company "ABC Trading"
uv run trade-helper customer search --country USA --tag "重要客户"
uv run pytest
```

安装器改动还必须运行隔离端到端测试：

```bash
uv run pytest tests/test_install_e2e.py
```

该测试框架为每个用例创建独立 HOME，并使用可编程的假 Codex CLI 和假 uv。它覆盖 marketplace、插件安装状态、MCP 注册、版本缓存、重复安装和删除原安装目录后的运行验证；不会读取开发者真实的 Codex 配置、客户数据库或邮箱配置，也不需要真实邮箱和客户数据。

真实发送仍使用“预览计划 -> 明确确认 -> 发送”的安全流程。内部计划编号和确认令牌不应要求普通用户手动处理。
