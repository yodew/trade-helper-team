# Trade Helper 团队版

面向小型外贸团队的独立内部网页应用。员工管理自己的客户、跟进、样品资料和邮件，超管管理员工、公共资源、潜客分配和客户交接。

团队版维护邮件和潜客工作流，通过 Codex App Server 执行 AI 任务。员工在团队网页审核邮件草稿，可单封或批量发送，也可预约发送。AI 助手搜索潜客，超管在网页核对并分配。常规业务由团队版后端处理。

功能范围和验收标准见 [团队版开发指引](apps/trade-helper-team/AGENTS.md)，开发进度见 [首版迭代计划](apps/trade-helper-team/ITERATIONS.md)。

## 用 Codex 升级

在已部署团队版的电脑上，以原部署账号打开有终端权限的 Codex，复制下面一句话即可。无需手动下载、填写路径或运行命令。

> 请按照 https://github.com/yodew/trade-helper-team/blob/main/apps/trade-helper-team/ops/UPGRADE-AGENT.md 将本机 Trade Helper 团队版安全升级到最新正式版，保留原有数据和配置，完成备份校验及升级验收后汇报结果。

当前正式版为 **team-v0.2.0**。如需指定版本，将「最新正式版」改为对应标签。超管可在「系统状态」查看当前运行版本。各版变更、升级条件和数据影响见 [更新记录](CHANGELOG.md)。

Codex 按[升级手册](apps/trade-helper-team/ops/UPGRADE-AGENT.md)自动锁定正式标签和提交，在目标发布包中执行以下命令。升级期间会短暂停服。需要系统授权时请在部署机本地确认，切勿把密码或令牌发给 Codex。

```bash
cd apps/trade-helper-team
bash ops/upgrade.sh --check
# 由 Agent 核验业务基准、备份状态和维护窗口，通过后执行
bash ops/upgrade.sh --apply
```

原实例、数据库身份、邮箱密钥或备份异常时停止并保留现场。升级不允许重新初始化数据库或管理员。**发布到 GitHub 不会自动更新已部署的实例。**

## 首次部署

[部署指南](apps/trade-helper-team/ops/README.md)涵盖 Apple Silicon Mac mini 和 Ubuntu LTS 的一键安装、员工登录、邮箱与 AI 连接配置、升级、备份和生产验收。

给 Codex 或其他安装 Agent 使用的入口是 [Agent 安装手册](apps/trade-helper-team/ops/INSTALL-AGENT.md)。

## 本地启动 API

```sh
cd apps/trade-helper-team/server
uv sync --locked --python 3.12
uv run --locked uvicorn trade_helper_team.main:app --host 127.0.0.1
```

访问 `http://127.0.0.1:8000/api/v1/health/live` 可检查 API 进程。对独立开发数据库执行迁移时，将 `TRADE_HELPER_DATABASE_URL` 指向该库，使用 `postgresql+psycopg://` 连接串，然后运行 `uv run --locked alembic upgrade head`。

### 超管初始化与账号联调

数据库迁移完成后，在服务主机的私有终端运行 `uv run --locked python -m trade_helper_team.admin_setup`。通过 HTTPS 向 `/api/v1/setup/admin` 提交 `login_name`、`display_name`、`password` 和 `token`。令牌有效期 15 分钟。员工管理写请求需要带上会话 Cookie，并将 `__Host-team-csrf` Cookie 的值放到 `X-CSRF-Token` 请求头。

超管可通过 `POST /api/v1/employees/{employee_id}/password-reset` 签发 15 分钟有效的重置令牌，并通过私密渠道交给员工。员工通过 HTTPS 向 `POST /api/v1/auth/password-reset` 提交 `token` 和新 `password`。重置成功后须重新登录。

账号集成测试需要一份全新且已迁移的 PostgreSQL 16 测试库。在同一个目录设置该库的 `TRADE_HELPER_DATABASE_URL`，运行 `TRADE_HELPER_RUN_DATABASE_TESTS=1 uv run --locked python -m pytest -q`。测试会写入测试账号。

### 资源联调

将 `TRADE_HELPER_RESOURCE_DIR` 设为服务账户可写、位于网站静态目录之外的专用数据目录。资源上传使用 `POST /api/v1/resources`，查询参数包含 `visibility`、`name` 和可选的 `category`，请求体为文件字节。首版识别 PNG、JPEG 和 PDF，单文件上限 20 MiB。超管可通过可选参数 `replaces` 指定要替换的公共资源。替换和归档均保留旧文件。

### 本地启动网页

API 在 `127.0.0.1:8000` 运行时，另开一个终端执行：

```sh
cd apps/trade-helper-team/web
pnpm install --frozen-lockfile
pnpm dev
```

在浏览器打开终端显示的 `localhost` 地址。首次初始化从 `/setup` 进入，输入本机签发的令牌。Vite 将 `/api` 转发到本机后端。生产环境通过部署指南启用 HTTPS。

浏览器回归使用独立的新测试库、一次性初始化令牌、临时资源目录和邮件密钥文件。为测试 API 设置 `TRADE_HELPER_RESOURCE_DIR` 与 `TRADE_HELPER_MAIL_KEY_FILE`，密钥文件可用 `openssl rand -base64 32` 生成。先执行 `pnpm build` 和 `pnpm exec playwright install chromium`，再运行 `pnpm preview --port 4173`。将测试库的令牌设为 `TRADE_HELPER_BROWSER_SETUP_TOKEN`，运行 `pnpm exec playwright test`。测试会创建账号、上传资源并停用测试员工。
