# Trade Helper 团队版安装手册（供 Agent 执行）

把本文件的链接交给 Codex 或有目标主机终端权限的 Agent，请其按本手册安装并验收。先定位链接对应的仓库或同版本完整发布包。单独下载 Markdown 时，需要同时取得包含 `install.sh`、`ops/`、`server/` 和 `web/` 的应用目录。以下命令从该应用目录执行。人工运维参考[部署指南](README.md)。

## 1. 确认生产主机和原数据

- 确认操作发生在用户授权的目标主机。用 `uname -s`、`uname -m` 和 Linux 的 `/etc/os-release` 区分 Apple Silicon macOS 与 Ubuntu LTS。
- 从正在运行的 Compose 项目或 launchd 服务核对部署账号、数据目录、备份目录、发布版本和 AI 连接。比对 `~/.config/trade-helper-team/installation` 与实际数据目录。较早版本可能尚无此登记，使用实际服务配置和原有登录、业务记录核对身份。
- 数据目录应在持久卷中，备份应在独立物理盘或 NAS 上。设置 `TRADE_HELPER_DATA_DIR` 和 `TRADE_HELPER_BACKUP_DIR` 为真实绝对路径，确认备份卷已挂载、目录可写且容量充足。禁止使用临时目录或在数据目录里建备份目录。把原 `keys/mail.key`、部署配置和 Caddy CA 数据安全地存入独立的加密保管位置，验证授权人员能取回。
- 已部署实例用原账号、原数据目录和匹配的发布包升级。若找不到实例的数据库、资源目录、原密钥或版本记录，或身份核对失败，停止并保护现场。禁止删除或改名现有数据库、清理数据卷、重置管理员、选择临时路径或调用 `--init-new` 继续。
- 确认从未部署且已获授权时，才使用明确的空数据目录首次安装。需要操作者输入 sudo、Codex 登录或超管密码时，在目标主机的交互环境输入。部署报告只记录路径、状态和检查结果。
- 主机预检检查所需目录权限、DNS、磁盘和端口占用。Mac 的网页监听用 8443，Ubuntu 的网页监听用 443。优先复用属于本实例的监听进程。授权范围内可改变 Codex 监听端口，发现其它程序占用网页端口时先报告冲突。

## 2. 安装并启动 Codex App Server

在计划运行 Codex 的主机上，用已授权的专用部署账户执行。安装脚本固定项目联调的 Codex `0.171.0`，启动脚本设置团队版需要的 `trade_helper_assistant` 权限配置。先确认所选服务账户和工作目录用于本项目。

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

- **macOS** 使用系统级 LaunchDaemon，例如标签 `local.trade-helper-team.codex`，将 plist 放在 `/Library/LaunchDaemons/`。设置 `ProgramArguments` 为上面四个参数构成的数组（含可执行文件），`UserName` 为实际 Codex 登录账户，`EnvironmentVariables` 中的 `PATH` 将专用 bin 目录放在前面，并包含 `/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`。让 `HOME` 指向该服务用户的真实主目录，以读取已建立的 Codex 登录。设置 `RunAtLoad`、`KeepAlive` 为 true，日志写入该账户私有目录。可用 Python `plistlib` 生成 plist。检查 `plutil -lint` 后，用 `sudo install -o root -g wheel -m 0644` 写入系统目录，再用 `sudo launchctl bootstrap system /Library/LaunchDaemons/local.trade-helper-team.codex.plist` 启动。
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

1. 按部署指南准备实际的 `TRADE_HELPER_HOST`、数据和备份路径，以及 Ubuntu 的 `TRADE_HELPER_BIND_IP`。使用完整、可追溯的发布包。已有部署将运行配置和原发布包保留到独立卷。
2. 首次部署执行 `./install.sh --init-new`。成功后保管生成的原始密钥，完成管理员初始化，并按部署指南完成第一份独立备份及校验。
3. 升级前安排维护窗口，记录原队列状态，核对一组已有账户、客户和附件供升级后复查。用原部署参数执行 `TRADE_HELPER_RELEASE=<实际版本> ./install.sh`，将占位符替换为发布版本。安装器暂停投递，停止业务服务，校验独立卷上的快照后才迁移。记录快照路径。升级重试须使用同一目标发布包和同一备份路径。
4. 任一检查失败时保留原目录、加密密钥、快照和 `upgrade-state`。不要清理旧 PostgreSQL 目录，也不要通过新的 Compose 项目绕过升级。需恢复时依照[独立恢复流程](README.md#恢复到独立目标)操作，保持投递暂停，核验账户、客户、附件和历史邮件后再由操作者决定回切。

## 5. 按实际运行结果验收

1. 用正确主机名和可信根证书访问 `/api/v1/health/ready`，要求 HTTP 200。检查实际登录页 `/login`。新环境让操作者通过 `/setup` 完成首次超管初始化。
2. 检查 Web 和 worker 的有效 `TRADE_HELPER_CODEX_URL`。Ubuntu 可分别执行 `"${team_compose[@]}" exec -T web printenv TRADE_HELPER_CODEX_URL` 和 worker 对应命令。macOS 从实际加载的 Web、worker 服务配置核对对应键值。报告 URL、服务状态和可访问性，凭据保持在本机。
3. 超管登录后查看「系统状态」，确认 SMTP、IMAP 和助手进程有新心跳。进入「AI 连接」核对当前地址，点击「测试连接」，等待任务显示成功后再汇报 AI 已可用。此测试使用实际 worker 及其连接配置。
4. 确认服务由长驻服务管理器启动。升级后用原账号登录，抽查原有客户，下载并核对附件，检查邮箱连接和投递状态。验证重启后数据路径、身份和账户仍一致。首次部署按团队的数据恢复目标安排备份周期，并至少完成一次隔离恢复演练。
5. 交付时报告平台、登录地址、数据目录、快照路径和校验结果、Codex 实际监听、团队版连接 URL，以及尚未通过的验收项。密钥、令牌和密码保留在授权存储。

故障定位按「App Server 在指定端口监听 → 代理能转发 → worker 能解析并信任目标 → 令牌匹配 → App Server 已登录且模型可用」执行。避免仅凭网页打开或端口可达就宣布安装完成。
