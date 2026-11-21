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

## 本地工作台服务（0.5.0 开发中）

当前开发树已提供本机服务及客户与跟进日间界面；客户/跟进、双主题、设置及备份恢复已通过隔离浏览器验收，稳定发布仍为 0.3.2。以下命令在已验收的 Python 运行环境内执行：

```bash
python -m trade_helper.cli workbench start --json
python -m trade_helper.cli workbench status --json
python -m trade_helper.cli workbench open --json
python -m trade_helper.cli workbench stop --json
```

`start` 默认选择空闲端口，重复启动复用同一服务；`--port` 可指定端口，`--db` 可明确选择客户库，不改变已有配置路径。启动服务不会创建、迁移或改写客户库。服务只监听 `127.0.0.1`，不开放给局域网；关闭页面后继续运行，不设置开机自启。

`open` 通过权限受限的本机 HTML 文件完成一次性会话交接，凭据不放在 HTTP 地址中。未能自动打开时，使用返回的 `launch_document` 在本机浏览器打开；入口 90 秒后失效，请重新执行 `open`。`--no-browser` 只生成入口，供无界面环境使用。直接访问 `url` 不会获得业务数据权限。会话 8 小时后过期，需重新打开。

JSON 状态为 `running`、`stopped` 或 `unverified`；最后一种表示无法验证记录对应的服务身份，此时不会向该进程发送停止指令。错误为非零退出码及 `errors[].code`。端口占用会保留原监听者；状态文件损坏或权限异常时保留原文件并报错，不依据陈旧 PID 强制结束进程。服务日志位于本机工作目录的 `run/workbench/server.log`，不记录会话凭据或客户请求正文。

验收范围：macOS 的真实子进程与自动化 HTTP/CLI 测试；Windows 生命周期尚待真实平台验证。用户手动打开私有入口后的浏览器会话与业务操作已验证；工具本身仍不访问file协议。

### 工作台客户接口（开发者）

已接入共用客户核心的同源接口：`GET /api/customers`（query/country/stage/priority/tag/limit/offset）、`GET/PATCH /api/customers/{id}`、`GET/POST /api/customers/{id}/events`、`GET /api/followups`（view/limit/offset）。这些接口只接受工作台已建立的本机会话，直接访问地址不会返回客户资料。客户资料编辑和记录跟进必须提交读取时的原始 `expected_updated_at`；冲突返回 HTTP 409 与 `CUSTOMER_CONFLICT`，需要刷新后再编辑，不自动覆盖。日期历史原值和未知数据库列保持原样，无法解析的跟进日期在 `view=invalid` 单列；读取不自动初始化或迁移客户库。跟进历史支持独立分页，不局限于详情中的最近记录。客户日间界面已接入这些接口，主题设置已验收，完整可访问性/平台验收仍未完成。


### 工作台插件入口

新增MCP工具 `workbench_open(launch_browser=true)`、`workbench_status()`、`workbench_stop()`；普通用户直接说“打开工作台／查看工作台状态／停止工作台”。`launch_browser=false`只返回私有入口供手动打开，`opened=true`仅代表操作系统接受浏览器请求，不等于页面已验收。响应采用与CLI相同的公开状态，失败为 `isError:true` 及 `status:failed, errors[].code`，不返回服务秘密或会话凭据。

安装器验收同时检查新增入口和原14工具、3资源、卡片绑定与Markdown保底。新工作台Skill随原Skills一起安装，详细用户流程和真实平台记录见 [工作台说明](WORKBENCH.zh-CN.md)。
