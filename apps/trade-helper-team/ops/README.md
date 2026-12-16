# Trade Helper 团队版部署指南

本文面向部署和维护人员，适用于办公内网的 Apple Silicon Mac mini 和 Ubuntu LTS。首次部署按「一键安装 → 初始化管理员 → 配置邮箱和 AI → 验收」执行。发布前仍需在目标环境完成文末验收。

## 1. 选择部署平台

| 平台 | 应用运行方式 | 员工登录地址 | 部署前准备 |
| --- | --- | --- | --- |
| Apple Silicon macOS | 原生 PostgreSQL 16、Caddy、Web 和后台进程，默认系统级 LaunchDaemon，可选用户级 LaunchAgent | `https://<团队主机名>:8443/login` | Apple Silicon Homebrew，普通部署账号。系统级注册需要 `sudo` |
| Ubuntu LTS | Docker Engine 和 Compose v2，容器运行 PostgreSQL 16、Caddy、Web 和后台进程 | `https://<团队主机名>/login` | 可用的内网 IPv4 地址，能使用 `sudo` 的部署账号 |

提前确定团队主机名，让员工设备能通过办公 DNS 或统一的设备配置解析到部署主机。Mac 仅本机使用时可选 `localhost`。安装时需要能访问依赖下载地址，Ubuntu 还需要访问容器镜像仓库。

**网页入口和 AI 连接使用各自的地址。** 网页使用上表的 HTTPS 入口。Codex App Server 由部署者单独安装、登录和启动，团队版 Web 和后台进程读取它的连接配置。

## 2. 一键安装

**先确认有无原实例。** 安装器在部署账号的 `~/.config/trade-helper-team/` 登记数据目录，绑定数据库和邮箱密钥的身份。安装和后续升级使用同一个部署账号。已安装的团队版按[日常检查与升级](#6-日常检查与升级)重装或升级。Mac 旧本地团队版可能保存在 `$HOME/Library/Application Support/TradeHelperTeamLocal` 等未登记目录，需要保留旧数据并按[恢复到独立目标](#恢复到独立目标)迁入。仅在确认全新部署时使用以下 `--init-new` 示例。

**单机生产允许使用同一内置硬盘上的独立持久目录。** 数据和备份都要使用绝对路径，禁止临时路径、相同或相互嵌套的目录。每次创建新快照，禁止覆盖旧快照。同盘备份可用来恢复升级前的数据，无法抵御整盘损坏。建议将加密副本另存到其他物理盘或 NAS。

首次 `--init-new` 未指定备份路径时，安装器创建私有目录 `$HOME/.trade-helper-team-backups`。自定义时先检查容量和权限，再将 `TRADE_HELPER_BACKUP_DIR` 指向已有的持久目录。使用外部存储时，先确认真实挂载，再建立专用子目录，例如 macOS 的 `/Volumes/TradeBackup/team` 或 Ubuntu 的 `/mnt/trade-backup/team`。安装器成功后在数据目录的 `backup-directory` 记录实际路径。

### Apple Silicon Mac mini

从仓库根目录开始。如果手上是发布包，直接进入包含 `install.sh` 的目录。

```bash
cd apps/trade-helper-team
export TRADE_HELPER_HOST=trade.example.com
export TRADE_HELPER_DATA_DIR="$HOME/.trade-helper-team"
./install.sh --init-new
```

使用普通部署账号运行安装器。安装器通过 Homebrew 补齐缺少的依赖。Mac mini 无人值守时保留默认的 `TRADE_HELPER_LAUNCHD_SCOPE=system`，通过 `sudo` 注册到 `/Library/LaunchDaemons/`。启用 FileVault 时安排断电重启后的解锁操作，并验收所需卷可用后无需登录桌面即可恢复业务。

如果允许服务随桌面账号登录启动、注销停止，可以用该账号在当前图形会话执行下列首次安装示例。用户级服务文件放在 `$HOME/Library/LaunchAgents/`。服务范围和访问地址独立选择，安装时只执行一组示例。

```bash
export TRADE_HELPER_LAUNCHD_SCOPE=user
export TRADE_HELPER_HOST=localhost
export TRADE_HELPER_DATA_DIR="$HOME/.trade-helper-team"
./install.sh --init-new
```

Caddy 对外提供 HTTPS 8443。主机名为 `localhost` 或 `127.0.0.1` 时只监听 `127.0.0.1:8443`，使用对应的主机名登录。Web API 在 `127.0.0.1:18080` 监听，数据库使用本机 Unix socket。安装器注册 `local.trade-helper-team.db`、`local.trade-helper-team.web`、`local.trade-helper-team.worker` 和 `local.trade-helper-team.proxy`，服务范围记录在数据目录的 `launchd-scope`。

### Ubuntu LTS

```bash
cd apps/trade-helper-team
export TRADE_HELPER_HOST=trade.example.com
export TRADE_HELPER_BIND_IP=192.168.10.20
export TRADE_HELPER_DATA_DIR="$HOME/.trade-helper-team"
./install.sh --init-new
```

将 `TRADE_HELPER_BIND_IP` 改成部署主机的实际办公内网 IPv4 地址。安装器可在获得操作者同意后通过 apt 安装 Docker 和 Compose，随后构建应用镜像、执行迁移并启动服务。只有 Caddy 的网页 HTTPS 端口绑定到办公内网 IP，Web 和 PostgreSQL 在 Compose 网络内通信。

后续 Ubuntu 运维命令使用相同的项目名、环境文件和 Compose 文件。进入包含 `install.sh` 的目录后，在当前 Bash 会话定义：

```bash
team_data="$HOME/.trade-helper-team"
team_compose=(docker compose --project-name trade-helper-team \
  --env-file "$team_data/compose.env" -f "$PWD/ops/compose.yaml")
"${team_compose[@]}" ps -a
```

如果安装时使用了自定义数据目录，将 `team_data` 指向该目录。如果当前账号需要提权运行 Docker，把数组开头的 `docker compose` 改为 `sudo docker compose`。

## 3. 初始化和验收网页入口

1. 将安装器输出的 Caddy **根证书**分发到员工设备并设为可信根。Ubuntu 的副本通常位于数据目录的 `team-root.crt`。macOS 的根证书位于数据目录的 `caddy/caddy/pki/authorities/local/root.crt`。
2. 用浏览器打开安装器输出的 `/setup`，使用部署终端显示的一次性令牌创建超管。令牌有效期为 15 分钟，使用后失效。已初始化的实例直接访问 `/login`。
3. 超管在「员工管理」开通员工账号。员工和超管使用相同的登录地址，系统按账号角色进入对应页面。
4. 内网部署从员工设备验证 DNS、HTTPS 和登录。本机部署在同一台 Mac 打开 `https://localhost:8443/login`。在超管端打开「系统状态」，检查数据库以及 SMTP、IMAP、助手三个后台进程的心跳。

可用系统已信任的证书验证 HTTPS 和数据库迁移状态。也可用 `curl --cacert /实际路径/根证书.crt` 显式指定根证书。

```bash
# Ubuntu
curl -fsS 'https://trade.example.com/api/v1/health/ready'
# macOS
curl -fsS 'https://trade.example.com:8443/api/v1/health/ready'
```

macOS 可直接从部署主机核对本次安装的证书及服务。以下命令要求 `TRADE_HELPER_HOST` 和 `TRADE_HELPER_DATA_DIR` 与本次安装一致。

```bash
ca="$TRADE_HELPER_DATA_DIR/caddy/caddy/pki/authorities/local/root.crt"
curl -fsS --noproxy '*' --cacert "$ca" --resolve "$TRADE_HELPER_HOST:8443:127.0.0.1" \
  "https://$TRADE_HELPER_HOST:8443/api/v1/health/ready?workers=true"
```

`/api/v1/health/ready` 检查 API 与当前发布版本的数据库结构是否匹配。附加 `workers=true` 同时检查后台心跳。外部连接分别在「AI 连接」及员工邮箱页面验收。

如果首次安装令牌已过期，在部署主机的私有交互终端重新签发：

- Ubuntu 运行 `"${team_compose[@]}" exec web python -m trade_helper_team.admin_setup`。
- macOS 在数据目录的 `release/server` 中，用部署环境执行 `.venv/bin/python -m trade_helper_team.admin_setup`。下文「macOS 运维环境」提供同一数据库连接的设置方法。

## 4. 配置 Codex App Server

### 启动独立服务

在运行 App Server 的主机上使用专用账号安装并登录 Codex CLI。项目联调版本为 `0.171.0`，可使用仓库的 `ops/install-codex.sh` 安装到专用路径，或使用已验证的现有安装。按[独立服务注册步骤](INSTALL-AGENT.md#注册独立长驻服务)配置进程管理并保留运行账号的 Codex 登录状态。团队版安装器不会代为启动 App Server。

下面从包含 `install.sh` 的目录执行。选用 App Server 主机上空闲的回环端口，示例使用 `4500`。

```bash
codex --version
codex login status
umask 077
codex_work="$HOME/.trade-helper-codex-work"
codex_token="$HOME/.trade-helper-codex.token"
mkdir -p "$codex_work"
test -s "$codex_token" || openssl rand -hex 32 >"$codex_token"
bash ops/start-codex-app-server.sh ws://127.0.0.1:4500 "$codex_work" "$codex_token"
```

如果尚未登录，先运行 `codex login`。上述启动脚本为团队任务配置 `trade_helper_assistant` 权限配置，并在提供令牌文件时启用 WebSocket 认证。终端启动用于联调，生产进程管理应使用同一条启动命令和专用运行账号。Codex 的 WebSocket 传输仍是实验功能，变更 CLI 版本后需重新验证邮件生成与潜客搜索。 [Codex App Server 官方说明](https://developers.openai.com/codex/app-server)

### 配置团队版连接

| 变量 | 用途 |
| --- | --- |
| `TRADE_HELPER_CODEX_URL` | 团队版 Web 和 worker 使用的地址。同机 macOS 可用 `ws://127.0.0.1:4500`。Ubuntu Compose 或跨主机使用 worker 可访问的 `wss://` 地址 |
| `TRADE_HELPER_CODEX_TOKEN_FILE` | worker 可读的绝对路径，文件内容与 App Server 使用的 capability token 一致 |
| `TRADE_HELPER_CODEX_MODEL` | 可选的模型标识，留空使用 App Server 默认模型 |

**macOS 同机直连。** 执行安装器前在部署账号的终端导出连接变量。它们会写入 Web 和 worker 的 launchd 环境。示例沿用上文的监听端口和令牌文件。App Server 使用独立账号时，将同一令牌复制到部署账号可读的受控文件，并将路径指向该副本。

```bash
export TRADE_HELPER_CODEX_URL=ws://127.0.0.1:4500
export TRADE_HELPER_CODEX_TOKEN_FILE="$codex_token"
```

修改已有 macOS 实例的连接时，沿用已安装版本、原数据目录和服务范围，重新执行安装入口。未重新指定的 Codex 配置沿用原 worker 的配置。变更前在维护窗口确认在途邮件和研究任务已结束。

```bash
export TRADE_HELPER_RELEASE="$(cat "$TRADE_HELPER_DATA_DIR/release-version")"
./install.sh
```

**Ubuntu Compose 或跨主机。** 在 App Server 所在主机使用受信的 TLS 反向代理，将一个可供 worker 访问的 `wss://` 地址转发到回环监听 `127.0.0.1:4500`，并保留 WebSocket 握手及认证头。使用部署网络能解析的域名，代理证书须受 Web 和 worker 的信任。若在 App Server 主机使用独立的 Caddy，可在该主机的配置中添加以下站点，替换域名和证书路径。 [Caddy 反向代理说明](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

```caddyfile
https://codex.example.com {
  tls /实际路径/fullchain.pem /实际路径/privkey.pem
  reverse_proxy 127.0.0.1:4500
}
```

把同一令牌放入团队版数据目录的 `keys/codex-app-server.token`，允许部署账号读取。将连接变量写入该实例的 `compose.env`：

```dotenv
TRADE_HELPER_CODEX_URL=wss://codex.example.com
TRADE_HELPER_CODEX_TOKEN_FILE=/data/keys/codex-app-server.token
```

首次安装可以先导出这些变量再运行 `./install.sh --init-new`，安装器会将明确传入的值写入 `compose.env`。安装器创建数据目录后，将令牌复制到上述位置。

在原 Compose 项目中应用配置，使 Web 和 worker 都读取新地址：

```bash
"${team_compose[@]}" up -d --no-deps web worker
```

容器中的 `127.0.0.1` 指向容器自身。若 App Server 和 Compose 在同一物理主机，也要使用容器可访问的 TLS 入口。令牌放在文件中，连接地址只写协议、主机、端口和必要的代理路径。

### 变更端口和检查连接

- `4500` 是 App Server 监听示例。本机开发实例曾用 `18761`。生产选定端口后，在 App Server 启动命令中配置它。
- 本机直连时，`TRADE_HELPER_CODEX_URL` 使用同一个端口。经过 TLS 代理时，团队版配置代理对 worker 开放的端口，代理配置则指向 App Server 的监听端口。
- 重启受影响的进程后，超管进入「AI 连接」，核对页面显示的当前地址并点击「测试连接」。连接测试成功后，用专用账号另外验收一条邮件草稿生成和一条带来源链接的潜客研究。

## 5. 配置员工邮箱

员工登录后打开「邮件 → 邮箱设置」，填写完整邮箱地址、发件人名称、服务商要求的登录名、客户端授权码，以及发件 SMTP 主机和收件 IMAP 主机。发件端口按邮件服务商选择 `465 · TLS` 或 `587 · STARTTLS`。收件后台使用 IMAP TLS 993。

先用批准的测试邮箱收一封、发一封，确认「收件箱」有最近同步时间、「发件箱」显示收件人和成功状态、对应客户有一条跟进。再验收预约、取消和失败重试。

## 6. 日常检查与升级

| 情况 | 核对方法 |
| --- | --- |
| 员工打不开网页或证书不受信 | 从员工设备核对域名解析、HTTPS 端口和已安装的团队根证书 |
| 健康检查返回 503 | 核对数据库是否运行，以及当前发布版本的迁移是否完成 |
| 助手测试失败 | 核对 worker 心跳、实际连接地址、App Server 进程、代理证书及两端令牌文件 |
| 无法收发邮件 | 区分收件同步和发件队列，分别核对邮件服务商配置、授权方式、SMTP/IMAP 心跳及投递状态 |

Ubuntu 查看服务：

```bash
"${team_compose[@]}" ps -a
"${team_compose[@]}" logs --tail=100 proxy db migrate web worker
```

macOS 先核对数据目录的 `launchd-scope`，旧版无此记录时查看原服务的 plist 路径。使用对应的一组命令，避免同时注册两个范围。日志在 `$TRADE_HELPER_DATA_DIR/logs/`。

```bash
# 系统级 LaunchDaemon
sudo launchctl print system/local.trade-helper-team.web
sudo launchctl print system/local.trade-helper-team.worker
```

```bash
# 用户级 LaunchAgent，后续安装器调用也要保留 user
export TRADE_HELPER_LAUNCHD_SCOPE=user
launchctl print "gui/$(id -u)/local.trade-helper-team.web"
launchctl print "gui/$(id -u)/local.trade-helper-team.worker"
```

**重装或升级已有实例都执行 `./install.sh`。** 维护前检查原部署账号、服务范围、数据目录、主机名和 AI 连接，确认在途发送和研究已结束。安装器核对原库时需要数据库在线。若已完全停服，先按原配置单独启动数据库。沿用原 `TRADE_HELPER_DATA_DIR`，未显式传入 `TRADE_HELPER_BACKUP_DIR` 时读取 `backup-directory`。旧版没有记录时，从原配置核对并显式传入现有备份路径。原外置盘未挂载或找不到原备份时停止排查，禁止改用新目录绕过检查。

升级时在新发布包中指定发布版本，例如以下命令。

```bash
TRADE_HELPER_RELEASE=0.1.1 ./install.sh
```

安装器将发布名称和应用文件的 SHA-256 摘要组成部署标识，保存在数据目录的 `release-version`。保持默认发布名称时，修改后端、前端或数据库迁移也会触发升级前备份。旧安装首次切换到带摘要的标识时同样执行备份。

版本变化时，安装器先核对原数据目录、数据库身份和原邮件密钥，再暂停投递、停止业务服务，在独立备份目录创建数据库及附件快照。校验内容、原库身份及密钥指纹通过后才执行迁移。已有实例缺数据、密钥或部署记录时应查明原因，保留现场。安装器就绪检查通过后，原处于运行状态的投递队列才恢复。升级后检查 HTTPS、三个后台进程、原账号登录、原有客户和附件。

升级失败后，保留 `upgrade-state` 及已校验快照。修复环境后用同一个目标发布包和原备份路径重试，安装器会再次校验原快照。原快照缺失或损坏时，应取回同一份快照，或执行独立恢复流程。生产迁移统一通过安装器执行。迁移后回退应用版本时，应在独立目标上恢复与旧版本匹配的快照。

## 7. 备份、恢复与历史客户迁移

应用快照包含 PostgreSQL 归档、资源库文件、邮件附件和校验清单。清单记录数据库身份和原邮件密钥的 SHA-256 指纹。将原 `keys/mail.key`、部署配置、Caddy 数据目录和对应版本的发布包分别保管在受控位置，并记录快照与发布包的对应关系。密钥、配置和快照应加密存储并限制访问。首次安装、每次升级及日常备份后都要确认快照可验证。按团队可接受的数据丢失时间设定备份频率及保留期，定期演练恢复。

每次手工备份前确认实际目录、挂载情况和剩余空间。同盘时要同时预留数据库运行和快照写入的空间。使用唯一的新快照目录，禁止覆盖已有备份。以下命令逐步执行，任何一步失败都要保持维护状态，先核对错误，再决定恢复服务或重试。

### Ubuntu 备份

先进入维护窗口，在原 Compose 项目执行。将 `snapshot` 设为备份目录中的新快照名称。

```bash
snapshot="$(date -u +%Y%m%dT%H%M%SZ)"
"${team_compose[@]}" exec -T web python -m trade_helper_team.queue_control status
"${team_compose[@]}" exec -T web python -m trade_helper_team.queue_control pause
"${team_compose[@]}" stop proxy web worker
"${team_compose[@]}" run --rm --no-deps maintenance \
  python -m trade_helper_team.backup create "/backups/$snapshot" --offline
"${team_compose[@]}" run --rm --no-deps maintenance \
  python -m trade_helper_team.backup verify "/backups/$snapshot"
"${team_compose[@]}" start web worker proxy
```

核对服务后，若原队列处于运行状态，再执行 `"${team_compose[@]}" exec -T web python -m trade_helper_team.queue_control resume`。

### macOS 运维环境

以原部署账号执行。先将 `TRADE_HELPER_DATA_DIR` 设为实际安装目录。数据库连接与原生安装脚本一致，使用部署账号对应的数据库和数据目录中的 Unix socket：

```bash
cd "$TRADE_HELPER_DATA_DIR/release/server"
export PATH="/opt/homebrew/opt/postgresql@16/bin:$PATH"
export TRADE_HELPER_RESOURCE_DIR="$TRADE_HELPER_DATA_DIR/resources"
export TRADE_HELPER_MAIL_KEY_FILE="$TRADE_HELPER_DATA_DIR/keys/mail.key"
export TRADE_HELPER_DATABASE_URL
TRADE_HELPER_DATABASE_URL="$(.venv/bin/python -c 'from urllib.parse import quote; import sys; print("postgresql+psycopg:///" + quote(sys.argv[1]) + "?host=" + quote(sys.argv[2], safe=""))' "$(id -un)" "$TRADE_HELPER_DATA_DIR/socket")"
```

手工备份时先通过 `.venv/bin/python -m trade_helper_team.queue_control status` 记录队列状态，再通过同一命令的 `pause` 子命令暂停投递。保留数据库服务，等待在途操作结束，再依次停用 `proxy`、`web`、`worker`。将表中的 `ROLE` 换成相应角色。启动命令仅用于备份和验证完成后恢复服务。

| 服务范围 | 停用单个服务 | 重新加载单个服务 |
| --- | --- | --- |
| 系统级 | `sudo launchctl bootout system/local.trade-helper-team.ROLE` | `sudo launchctl bootstrap system /Library/LaunchDaemons/local.trade-helper-team.ROLE.plist` |
| 用户级 | `launchctl bootout "gui/$(id -u)/local.trade-helper-team.ROLE"` | `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.trade-helper-team.ROLE.plist"` |

确认 `TRADE_HELPER_BACKUP_DIR` 与原备份目录一致。若当前终端没有设置该变量，从已核实的 `backup-directory` 记录取得路径。

```bash
snapshot="${TRADE_HELPER_BACKUP_DIR:?请先设置已核实的备份目录}/$(date -u +%Y%m%dT%H%M%SZ)"
.venv/bin/python -m trade_helper_team.backup create "$snapshot" --offline
.venv/bin/python -m trade_helper_team.backup verify "$snapshot"
.venv/bin/python -m trade_helper_team.backup verify-upgrade "$snapshot"
```

日常备份校验后依次启动 `web`、`worker`、`proxy`，验收后按原队列状态决定是否恢复投递。迁移到新目标时保留源实例及其数据，保持源端停写和投递暂停。

### 恢复到独立目标

**macOS 旧本地团队版迁入或使用 v2 快照恢复。** 目标须为未绑定其他安装的独立环境，数据目录必须为空或尚未创建。已有正式安装继续使用原路径升级。禁止删除已有实例、登记或密钥来腾出目标。

1. 迁移前从原启动配置核对 PostgreSQL 连接、资源目录、邮箱密钥和 Codex 连接。旧本地团队版的数据库名、端口、socket 和密钥路径可能与上文的正式安装不同。核对原超管、员工、客户、附件和投递状态。记录原队列状态，暂停投递，等待在途操作结束，停止原业务进程，保留源数据库。
2. 在指向源实例的环境中用新版维护工具执行上文的 `backup create`、`verify` 和 `verify-upgrade`。最后一项将清单与当前源数据库身份和密钥指纹比对。保留完整快照和原密钥文件。已有离线快照时需依据受信的备份记录核对来源并执行 `verify`。如果存在多个源或最新账户记录不一致，先核实差异，禁止用任意一份直接覆盖另一份。
3. 另开终端，进入包含 `install.sh` 的发布目录。按第 2、4 节设置访问地址、服务范围和 Codex 连接。显式设置空目标、已有备份目录、其下的快照目录和原密钥的绝对路径。以下仅为路径示例，执行前逐项替换。

```bash
export TRADE_HELPER_DATA_DIR="$HOME/.trade-helper-team"
export TRADE_HELPER_BACKUP_DIR="$HOME/.trade-helper-team-backups"
snapshot="$TRADE_HELPER_BACKUP_DIR/已核实的快照目录名"
original_mail_key="/原实例的实际路径/mail.key"
./install.sh --restore-from "$snapshot" "$original_mail_key"
```

安装器核对 v2 清单和原密钥，在新建的独立空库及空资源目录中恢复，执行迁移并检查 HTTPS 及后台心跳。成功后用原账号登录，后续升级使用 `./install.sh`。若首次恢复中断，保留目标和状态文件，核实原因后只用同一快照和原密钥继续。恢复已写入部分数据且无法继续时，保留现场，在独立空目标重新演练。不要重复初始化超管。

**手工恢复或 Ubuntu 隔离恢复。** 使用独立主机或隔离实例，准备空 PostgreSQL 数据库和空资源目录。核对该数据库的连接参数与原生产库不同。使用支持此快照的维护工具及 PostgreSQL 16 客户端，取回原邮件密钥并指向目标的密钥文件。先校验快照，保持 Web、proxy 和 worker 停止，只启动目标数据库。恢复命令会从快照重建数据库结构。手工恢复前不在目标库执行迁移。

```bash
python -m trade_helper_team.backup verify /实际备份路径/snapshot
python -m trade_helper_team.backup restore /实际备份路径/snapshot --offline --confirm-empty-target
```

旧版清单没有密钥指纹。只有经原部署记录确认密钥来源后，才在恢复命令末尾追加 `--confirm-legacy-key`。恢复失败后保留快照和隔离目标供排查，重新演练时使用另一个空目标。

macOS 使用指向恢复目标的连接变量和对应的 `.venv/bin/python`。Ubuntu 在恢复实例对应的 Compose 项目运行下列命令。将 `team_data` 指向目标实例数据目录，替换备份目录名。恢复程序需要替换空资源目录，所以在容器内挂载它的父目录，使用 `/restore-target/resources` 作为恢复目标。

```bash
"${team_compose[@]}" run --rm --no-deps \
  --volume "$team_data:/restore-target" \
  --env TRADE_HELPER_RESOURCE_DIR=/restore-target/resources \
  maintenance python -m trade_helper_team.backup restore \
  /backups/snapshot --offline --confirm-empty-target
```

手工恢复后计划转为生产实例时，在独立目标保留恢复源对应的 `release-version` 和原邮箱密钥，沿用该目标的数据路径，使用常规升级入口登记新数据库身份。

**所有恢复方式都要核验。** 恢复后投递保持暂停，历史未结束的投递标为「待核实」，未结束的 AI 作业取消。验收原超管和员工登录、客户、资源、邮箱解密及待核实队列。保留原部署及其登记，切换前确认旧实例不会同时执行邮件或 AI 任务。

回切后按邮箱服务商记录核对待核实邮件，再由管理员决定何时执行 `python -m trade_helper_team.queue_control resume`。员工在「发件箱」打开投递详情，逐封记录服务商核实结论和依据。核实已发送后系统补记一条客户跟进。核实未发送后，从原记录重新预览并确认。缺少可靠证据的条目继续待核实。

### 导入历史个人客户库

使用旧版 SQLite 的一致性备份作为源。团队版以只读方式访问源库。归属映射文件示例：

```json
{
  "admin": "owner",
  "default_owner": "trader",
  "overrides": { "24": "second-trader" },
  "source_time_zone": "Asia/Shanghai"
}
```

在目标环境使用团队版的 Python 环境执行，先查看预览，再用预览输出的摘要确认导入：

```bash
python -m trade_helper_team.legacy_import preview original.sqlite owner-map.json
python -m trade_helper_team.legacy_import confirm original.sqlite owner-map.json PREVIEW_SHA256
```

Ubuntu 可通过 `"${team_compose[@]}" run --rm --no-deps --volume "/旧库和映射所在目录:/legacy:ro" maintenance python -m trade_helper_team.legacy_import` 执行同样的子命令。把源库和映射参数写成容器内的 `/legacy/` 路径。

核对公司查重结果、负责人和跟进记录。出现冲突或没有有效归属时，先在预览中核对再决定如何处理。邮件投递计划和邮箱凭据需在团队版重新配置。

## 8. 生产验收

- 在隔离的 Ubuntu 主机和 Apple Silicon Mac mini 上分别演练首次安装、同版本重跑、升级和重启恢复。生产实例按实际流程验收，内网部署从员工设备验证域名、证书和角色权限，仅本机部署在本机验证。
- Mac mini 系统级部署验证所需卷可用时无需登录桌面即可恢复，用户级验证注销停止和重新登录后自动启动。Ubuntu 验证 Compose 重建后保留数据库、资源和邮件队列。
- 用测试邮箱验证 IMAP 增量同步、发信、回复、批量和预约发送，以及待核实邮件的处理。
- 用实际部署账号测试 App Server 连接、邮件草稿生成、潜客来源证据及跨员工数据隔离。
- 在独立目标演练备份校验、数据恢复和历史客户迁移，再批准生产使用。
