# Trade Helper 团队版安装手册（供 Agent 执行）

把本文件的链接交给 Codex 或有目标主机终端权限的 Agent，请其按本手册安装并验收。先定位链接对应的仓库或同版本完整发布包。单独下载 Markdown 时，需要同时取得包含 `install.sh`、`ops/`、`server/` 和 `web/` 的应用目录。以下命令从该应用目录执行。人工运维参考[部署指南](README.md)。

## 1. 确定目标和现有状态

- 确认操作发生在用户授权的目标主机。用 `uname -s`、`uname -m` 和 Linux 的 `/etc/os-release` 区分 Apple Silicon macOS 与 Ubuntu LTS。
- 读取已有部署的主机名、数据目录、备份目录、发布版本和 AI 连接。已安装时沿用原目录及服务账号，只改本次需要的配置。版本变化按部署指南先备份并进入维护窗口。同版重新执行 macOS 安装也会重启服务。
- 需要用户提供且无法从现场确认的信息包括团队 HTTPS 主机名、Ubuntu 办公网 IPv4、独立备份位置，以及采用远程 AI 时的可达 TLS 入口。把确实缺少的信息一次问完。请操作者亲自在终端完成 sudo 提权、Codex 登录或首次超管初始化，凭据通过各自的登录界面输入。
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
./install.sh
```

执行前按部署指南设置真实的 `TRADE_HELPER_HOST`、`TRADE_HELPER_DATA_DIR`、`TRADE_HELPER_BACKUP_DIR` 和发布版本。确认启动后的 Web、worker 服务配置都使用该 URL。worker 必须能读取令牌文件。

### Ubuntu Compose 或跨主机

容器内的 `127.0.0.1` 是容器自身。使用 worker 能解析并信任的 `wss://` 地址。让 TLS 反向代理转发到第 2 步实际监听的回环端口，并透传 WebSocket 握手与认证头。代理外部端口可以与 Codex 监听端口不同。代理配置示例见[部署指南的 AI 部分](README.md#4-配置-codex-app-server)。

1. 确认代理及证书就绪。从部署网络验证实际域名和端口，确认 worker 信任该证书。
2. 将同一令牌复制到团队数据目录的 `keys/codex-app-server.token`，确保部署账号的容器 UID 能读，保持私有权限。
3. 首次安装时，将真实的 `TRADE_HELPER_CODEX_URL` 和 `TRADE_HELPER_CODEX_TOKEN_FILE=/data/keys/codex-app-server.token` 导出后运行 `./install.sh`。安装器会把明确传入的连接变量写入 `compose.env`。已有安装可直接更新该文件。跨主机 macOS 也用同一个 `wss://` URL，但令牌路径是原生进程可读的主机绝对路径。
4. Ubuntu 在原项目执行以下命令。根据既有部署选择 `docker` 或 `sudo docker`，并确保当前 Shell 中没有会覆盖 `compose.env` 的旧 AI 环境变量。

```bash
team_compose=(docker compose --project-name trade-helper-team \
  --env-file "$TRADE_HELPER_DATA_DIR/compose.env" -f "$PWD/ops/compose.yaml")
"${team_compose[@]}" up -d web worker
"${team_compose[@]}" ps -a
```

设置了模型覆盖时，保留 `TRADE_HELPER_CODEX_MODEL` 的有效值。需要换端口时，先改并验证长驻 App Server 的实际监听，再更新代理上游或团队版 URL，然后让相关服务重新加载。网页端口按平台安装器配置独立处理。

## 4. 按实际运行结果验收

1. 用正确主机名和可信根证书访问 `/api/v1/health/ready`，要求 HTTP 200。检查实际登录页 `/login`。新环境让操作者通过 `/setup` 完成首次超管初始化。
2. 检查 Web 和 worker 的有效 `TRADE_HELPER_CODEX_URL`。Ubuntu 可分别执行 `"${team_compose[@]}" exec -T web printenv TRADE_HELPER_CODEX_URL` 和 worker 对应命令。macOS 从实际加载的 Web、worker 服务配置核对对应键值。报告 URL、服务状态和可访问性，凭据保持在本机。
3. 超管登录后查看「系统状态」，确认 SMTP、IMAP 和助手进程有新心跳。进入「AI 连接」核对当前地址，点击「测试连接」，等待任务显示成功后再汇报 AI 已可用。此测试使用实际 worker 及其连接配置。
4. 验证首次运行后的保留状态。确认应用和 App Server 都由长驻服务管理器启动，员工入口可以访问。交付时报告平台、登录地址、实际 Codex 监听与团队版连接 URL、各项结果和需要操作者完成的步骤。若登录、TLS 或接入受阻，指出具体环节，将 AI 状态标为待验收。

故障定位按「App Server 在指定端口监听 → 代理能转发 → worker 能解析并信任目标 → 令牌匹配 → App Server 已登录且模型可用」执行。避免仅凭网页打开或端口可达就宣布安装完成。
