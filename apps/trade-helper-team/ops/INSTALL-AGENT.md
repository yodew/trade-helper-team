# Trade Helper 团队版安装手册（供 Agent 执行）

把本文件的链接交给 Codex 或有目标主机终端权限的 Agent，请其按本手册安装并验收。先定位链接对应的仓库或同版本完整发布包。单独下载 Markdown 时，需要同时取得包含 `install.sh`、`ops/`、`server/` 和 `web/` 的应用目录。以下命令从该应用目录执行。人工运维参考[部署指南](README.md)。

## 1. 确认生产主机和原数据

- 确认操作发生在用户授权的目标主机。用 `uname -s`、`uname -m` 和 Linux 的 `/etc/os-release` 区分 Apple Silicon macOS 与 Ubuntu LTS。
- **停服前识别原实例。** 从 Compose 项目、launchd 服务或原启动配置核对部署账号、数据目录、备份目录、发布版本和 AI 连接。比对 `~/.config/trade-helper-team/installation` 与实际数据目录。较早版本可能尚无此登记。Mac 还要核对 `$HOME/Library/Application Support/TradeHelperTeamLocal` 等旧本地团队版目录。服务已停止或缺少登记时，仍需查找原实例。发现多个来源先核实哪一个包含最新业务记录。
- **生产备份。** 单机可在同一内置硬盘使用两个独立持久目录。禁止使用临时目录、相同或互相嵌套的路径，禁止覆盖旧快照。检查真实路径、权限和容量。同盘备份无法抵御硬盘损坏，建议另存加密副本到其他物理盘或 NAS。原先使用外部存储时，先确认其真实挂载，禁止在空挂载点创建替代目录。
- **路径和密钥。** 使用真实绝对路径。全新 `--init-new` 默认使用 `$HOME/.trade-helper-team`，未指定备份目录时创建私有的 `$HOME/.trade-helper-team-backups`。升级时显式指定原 `TRADE_HELPER_DATA_DIR`，安装器读取该目录下的 `backup-directory`。没有记录时必须用 `TRADE_HELPER_BACKUP_DIR` 指定已核实的现有目录，找不到时停止。原邮箱密钥、部署配置和 Caddy CA 数据须另行加密保管并验证可取回。
- 已安装实例用原账号、原数据目录和匹配的发布包升级。若原本存在的部署记录缺失、找不到数据库、资源目录或原密钥，或身份核对失败，停止并保护现场。旧本地团队版从未使用安装器登记时，核实来源后走第 4 节的快照迁入流程。禁止删除或改名现有数据库、清理数据卷、重置管理员、选择临时路径或调用 `--init-new` 继续。
- 确认从未部署且已获授权时，才使用明确的空数据目录首次安装。需要操作者输入 sudo、Codex 登录或超管密码时，在目标主机的交互环境输入。部署报告只记录路径、状态和检查结果。
- 检查目录权限、DNS、磁盘和端口占用。Mac 的网页监听用 8443，Web 进程使用 `127.0.0.1:18080`，Ubuntu 的网页监听用 443。优先复用属于本实例的监听进程。授权范围内可改变 Codex 监听端口，发现其它程序占用网页端口时先报告冲突。

### macOS 选择服务范围和访问地址

默认 `TRADE_HELPER_LAUNCHD_SCOPE=system`，使用系统级 LaunchDaemon 和 `sudo`，适合无人值守的 Mac mini。允许随账号登录启动、注销停止时，可在已登录桌面的部署账号下选择用户级 LaunchAgent。两者均可按需选择本机或内网 HTTPS。仅本机且选择用户级时，安装前设置以下变量。

```bash
export TRADE_HELPER_LAUNCHD_SCOPE=user
export TRADE_HELPER_HOST=localhost
```

`localhost` 和 `127.0.0.1` 均使 Caddy 仅绑定回环地址。员工从其他设备访问时，改用能解析到本机的内网主机名。已有安装按数据目录的 `launchd-scope` 或已注册的 plist 确认并沿用原范围，用户级每次调用安装器都要指定 `user`。禁止在另一范围重复注册。

## 2. 安装并启动 Codex App Server

在计划运行 Codex 的主机上，用已授权的专用部署账户执行。安装脚本固定项目联调的 Codex `0.171.0`，启动脚本设置团队版需要的 `trade_helper_assistant` 权限配置。先确认所选服务账户和工作目录用于本项目。已具备相同配置且通过连接验证的服务，直接沿用原地址和令牌文件，跳到第 3 节。

```bash
agent_codex_dir="$HOME/.local/share/trade-helper-codex"
mkdir -p "$agent_codex_dir/bin" "$agent_codex_dir/work"
bash ops/install-codex.sh "$agent_codex_dir/bin/codex"
export PATH="$agent_codex_dir/bin:$PATH"
codex --version
codex login status
```

登录未完成时，给操作者提供在该账户下执行 `codex login` 的交互步骤，登录成功后继续。下面的 `4500` 是示例，设置 `agent_codex_port` 为已确认的实际端口。非交互操作先检查配置和监听状态，已有认证可用则复用对应令牌文件。

```bash
umask 077
agent_codex_port=4500
agent_codex_token="$agent_codex_dir/token"
test -s "$agent_codex_token" || openssl rand -hex 32 >"$agent_codex_token"
install -m 700 ops/start-codex-app-server.sh "$agent_codex_dir/bin/start-app-server"
agent_codex_listen="ws://127.0.0.1:$agent_codex_port"
```

### 注册独立长驻服务

启动参数为以下命令。用目标主机的服务管理器执行，避免依赖安装 Agent 的终端会话。已有同实例长驻服务且参数正确时复用它。

```bash
"$agent_codex_dir/bin/start-app-server" "$agent_codex_listen" "$agent_codex_dir/work" "$agent_codex_token"
```

- **macOS** 单独注册 `local.trade-helper-team.codex`。团队版安装器只管理数据库、网页、后台进程和代理。用 Python `plistlib` 生成 plist，将上面四个参数的绝对路径及监听地址写入 `ProgramArguments` 数组。设置 `RunAtLoad`、`KeepAlive` 为 true。环境变量 `PATH` 将专用 bin 目录放在前面，并包含 `/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`。`HOME` 指向实际 Codex 登录账号的主目录，日志写入该账户私有目录。用 `plutil -lint` 检查后，按选定范围安装。
  - 系统级设置 `UserName` 为 Codex 登录账户。用 `sudo install -o root -g wheel -m 0644` 写入系统目录，执行 `sudo launchctl bootstrap system /Library/LaunchDaemons/local.trade-helper-team.codex.plist`。
  - 用户级省略 `UserName`。以已登录的 Codex 账号将 plist 按权限 `0600` 安装到 `$HOME/Library/LaunchAgents/`，执行 `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.trade-helper-team.codex.plist"`。注销该账号会停止助手。
- **Ubuntu** 在 App Server 所在主机安装系统级 systemd 单元，例如 `trade-helper-codex.service`。设置 `User` 为实际 Codex 登录账户，`WorkingDirectory` 为专用工作目录，`ExecStart` 写入上面的命令并展开全部路径和端口。设置 `Environment` 的 `HOME` 和 `PATH` 指向真实主目录和专用 bin，设置 `Restart=on-failure`、`WantedBy=multi-user.target`。通过 `systemd-analyze verify` 后，执行 `sudo systemctl daemon-reload` 和 `sudo systemctl enable --now trade-helper-codex.service`。

启动后，在 App Server 主机检查实际监听地址和端口，可用 `lsof` 或 `ss`。保留记录供后续验收。示例中的 token 是文件路径，实际值只在进程间通过受控文件传递。

## 3. 将团队版指向已启动的 App Server

### macOS 同机直连

团队版与 Codex 用同一台主机时，连接地址直接取第 2 步启动并验证得到的值。部署账号不同则使用安全交接得到的同一令牌副本，并设为仅团队版服务账号可读。

```bash
export TRADE_HELPER_CODEX_URL="$agent_codex_listen"
export TRADE_HELPER_CODEX_TOKEN_FILE="$agent_codex_token"
```

完成下方安装步骤后，确认 Web、worker 服务都使用该 URL，且 worker 能读取令牌文件。

### Ubuntu Compose 或跨主机

容器内的 `127.0.0.1` 是容器自身。使用 worker 能解析并信任的 `wss://` 地址。让 TLS 反向代理转发到第 2 步实际监听的回环端口，并透传 WebSocket 握手与认证头。代理外部端口可以与 Codex 监听端口不同。代理配置示例见[部署指南的 AI 部分](README.md#4-配置-codex-app-server)。

1. 确认代理及证书就绪。从部署网络验证实际域名和端口，确认 worker 信任该证书。
2. 在 Ubuntu 上，已有部署先把令牌安全地复制到原数据目录中的 `keys/codex-app-server.token`，确保部署账号的容器 UID 能读。全新部署先执行下方安装步骤，待安装器创建目录后再复制令牌，以满足首次安装的空目录检查。
3. 导出实际的 `TRADE_HELPER_CODEX_URL` 和 `TRADE_HELPER_CODEX_TOKEN_FILE=/data/keys/codex-app-server.token`。Ubuntu 安装器会把明确传入的值写入 `compose.env`。跨主机 macOS 也用同一个 `wss://` URL，令牌路径设置为原生进程可读的主机绝对路径。

设置了模型覆盖时，保留 `TRADE_HELPER_CODEX_MODEL` 的有效值。换端口时，先验证 App Server 的新监听，再更新代理上游或团队版 URL。仅修改 AI 配置时，按部署指南重载服务。

## 4. 安装或升级

准备实际的 `TRADE_HELPER_HOST`、数据和备份路径，以及 Ubuntu 的 `TRADE_HELPER_BIND_IP`。使用完整、可追溯的发布包。保留已有部署的运行配置和原发布包。按实际情况只选一个入口。

| 情况 | 执行方式 |
| --- | --- |
| 确认从未部署 | `./install.sh --init-new`。成功后妥善保管密钥，初始化超管，完成第一份[备份和校验](README.md#7-备份恢复与历史客户迁移)。 |
| 已有安装，需要重装或升级 | 用原部署账号和参数执行 `./install.sh`。升级前记录队列状态和业务核验基准，保留原数据库服务。安装器在升级时暂停投递、停止业务服务，生成并校验升级前快照后才迁移。记录快照路径。重试须使用同一目标发布包和同一备份路径。 |
| macOS 旧本地团队版迁入新安装，或从快照恢复到独立目标 | 先按[恢复到独立目标](README.md#恢复到独立目标)核验来源、创建并验证 v2 快照。显式指定独立空目标 `TRADE_HELPER_DATA_DIR` 和现有 `TRADE_HELPER_BACKUP_DIR`。执行 `./install.sh --restore-from "$snapshot" "$original_mail_key"`。两个参数分别是备份目录内的快照目录和原邮箱密钥文件的绝对路径。使用原账号登录，不初始化超管。 |

任一检查失败时保留原目录、密钥、快照和部署状态文件。不要清理 PostgreSQL 目录、改写登记或通过新 Compose 项目绕过升级。恢复后保持投递暂停，核验账户、客户、附件和历史邮件后再由操作者决定切换。旧实例和新实例不得同时处理同一批邮件。

## 5. 按实际运行结果验收

1. 用正确主机名和可信根证书访问 `/api/v1/health/ready?workers=true`，要求 HTTP 200。检查实际登录页 `/login`。macOS 本机示例为 `https://localhost:8443/login`，[证书和检查命令](README.md#3-初始化和验收网页入口)见部署指南。仅全新实例通过 `/setup` 初始化超管。
2. 检查 Web 和 worker 的有效 `TRADE_HELPER_CODEX_URL`。Ubuntu 可分别执行 `"${team_compose[@]}" exec -T web printenv TRADE_HELPER_CODEX_URL` 和 worker 对应命令。macOS 从实际加载的 Web、worker 服务配置核对对应键值。报告 URL、服务状态和可访问性，凭据保持在本机。
3. 超管登录后查看「系统状态」，确认 SMTP、IMAP 和助手进程有新心跳。进入「AI 连接」核对当前地址，点击「测试连接」，等待任务显示成功后再汇报 AI 已可用。此测试使用实际 worker 及其连接配置。
4. 确认服务由长驻服务管理器启动。升级后用原账号登录，抽查原有客户，下载并核对附件，检查邮箱连接和投递状态。验证重启后数据路径、身份和账户仍一致。首次部署按团队的数据恢复目标安排备份周期，并至少完成一次隔离恢复演练。
5. 交付时报告平台、服务范围及登录依赖、登录地址、数据目录、备份目录与快照校验结果、同盘风险、Codex 实际监听、团队版连接 URL、投递状态和未通过的验收项。密钥、令牌和密码保留在授权存储。

故障定位按「App Server 在指定端口监听 → 使用代理时检查转发与证书 → worker 可访问目标 → 令牌匹配 → App Server 已登录且模型可用」执行。避免仅凭网页打开或端口可达就宣布安装完成。
