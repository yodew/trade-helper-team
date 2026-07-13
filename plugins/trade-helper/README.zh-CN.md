# Trade Helper 外贸助手

Trade Helper 是面向外贸人员的本地外贸助手，支持 Codex、Claude Code、Qwen Code、Kimi Code CLI 和 Cursor。

它可以在对话中完成：

- 记录、补充、查询和筛选客户资料。
- 根据样品图片生成专业、自然的英文邮件。
- 把样品图片逐张添加为附件，并向客户库中的客户发送个性化邮件。
- 发送前逐封预览，可直接修改正文后再次确认，并记录成功或失败结果。
- 从搜索引擎、海关/提单记录、采购信息、企业官网和公开行业渠道发现潜在客户，交叉验证后按真实性、产品相关性、时效性、可联系性等维度排序。

## 普通用户安装

### macOS

1. 解压插件。
2. 双击 `install.command`。
3. 按中文提示配置发件邮箱。
4. 安装完成后重启 Agent 客户端。

如果 macOS 阻止首次打开，右键 `install.command`，选择“打开”。

### Windows

右键 `install.ps1`，选择“使用 PowerShell 运行”。如果系统禁止脚本执行，在 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### 命令行安装

安装器会自动检测已安装的客户端，并使用中国大陆镜像安装依赖：

```bash
python3 scripts/install.py --install-missing --configure-email
```

指定客户端：

```bash
python3 scripts/install.py --client codex --install-missing --configure-email
```

增加 `--all` 可配置全部五个客户端；增加 `--dry-run` 只查看操作计划。

安装器会在结束前自动完成全量验收，无需用户理解或手动检查技术配置：

1. 启动本地 MCP 服务并确认通信正常。
2. 检查全部客户、邮件与潜客研究工具均已加载。
3. 读取客户卡片、邮件预览卡片并检查工具绑定。
4. 检查客户资料和邮件预览都能输出完整 Markdown。
5. 检查所选客户端已经注册到同一个受管本地运行环境。

只有全部通过才会显示“安装完成”。Codex Desktop 会提示“卡片就绪”；CLI 或无法验证卡片渲染的客户端会明确提示“Markdown 保底”。即使客户端不支持 UI 卡片，客户查询、邮件预览、正文确认和发送结果仍可使用完整的 Markdown 内容。

## 国内镜像策略

安装器不修改系统全局配置，只在本次安装进程中设置镜像：

1. Python 包和 uv 依赖优先使用清华 PyPI 镜像。
2. 清华源失败时自动尝试阿里云 PyPI 镜像。
3. 两个国内源均不可用时才尝试官方 PyPI。
4. uv 管理的 Python 运行时使用 npmmirror 国内镜像。

高级用户可在运行前通过 `PIP_INDEX_URL`、`UV_DEFAULT_INDEX` 和 `UV_PYTHON_INSTALL_MIRROR` 覆盖这些设置。

## 第一次使用

重启客户端后直接输入：

```text
初始化外贸助手
```

随后可以依次测试：

```text
记录客户：John Smith，ABC Trading，john@example.com，美国，标签：新客户、重要客户，对厨房收纳盒感兴趣
```

```text
查询 ABC Trading 这个客户
```

```text
根据“桌面/sample-images”目录中的图片，为 ABC Trading 生成样品邮件并预览，不要发送
```

普通用户不需要输入客户 ID、JSON、计划编号或确认令牌，Agent 会在内部处理。

寻找潜在客户时可以直接输入：

```text
帮我找一些近一年对化纤毛毯产品有需求的美国客户
```

外贸助手只会生成带证据链接和置信等级的候选名单。候选不会自动进入客户库；只有在用户明确选择排名或候选编号后，才会检查重复记录并添加所选客户。

## 安全说明

- 收件人只能来自本地客户数据库。
- 邮件发送前必须预览并获得用户明确确认。
- 客户数据库、附件、发送记录和邮箱配置保存在 `~/.trade-helper`，不会提交到 Git。
- 邮箱配置文件会限制为仅当前系统用户可读。
- 应使用 SMTP 授权码或应用专用密码，不要使用邮箱网页登录密码。
- 插件无法保证邮件进入收件箱。企业域名仍应正确配置 SPF、DKIM 和 DMARC，并控制发送频率。

开发、手动测试和故障排查说明见 [USAGE.zh-CN.md](USAGE.zh-CN.md)。
