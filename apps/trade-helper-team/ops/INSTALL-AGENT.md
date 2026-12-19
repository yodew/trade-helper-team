# Trade Helper 团队版安装手册（供 Agent 执行）

把本文件的链接交给 Codex 或有目标主机终端权限的 Agent，请其按本手册安装并验收。先定位链接对应的仓库或同版本完整发布包。单独下载 Markdown 时，需要同时取得包含 `install.sh`、`ops/`、`server/` 和 `web/` 的应用目录。以下命令从该应用目录执行。人工运维参考[部署指南](README.md)。

**已有实例需要升级时，直接执行 [Agent 升级手册](UPGRADE-AGENT.md)。** 按 [更新记录](../../../CHANGELOG.md) 确认版本跨度，自动完成预检、备份、升级和验收。首次安装也按升级手册第 2 节选取正式版并锁定提交，再回到本文执行首次安装。用户已指定完整发布包时核对版本和来源。发布版本由安装器读取，无需手动设置。

## 1. 确认生产主机和原数据

- 确认操作发生在用户授权的目标主机。用 `uname -s`、`uname -m` 和 Linux 的 `/etc/os-release` 区分 Apple Silicon macOS 与 Ubuntu LTS。
- **停服前识别原实例。** 从 Compose 项目、launchd 服务或原启动配置核对部署账号、数据目录、备份目录、发布版本和 AI 连接。比对 `~/.config/trade-helper-team/installation` 与实际数据目录。较早版本可能尚无此登记。Mac 还要核对 `$HOME/Library/Application Support/TradeHelperTeamLocal` 等旧本地团队版目录。服务已停止或缺少登记时，仍需查找原实例。发现多个来源先核实哪一个包含最新业务记录。
- **生产备份。** 单机可在同一内置硬盘使用两个独立持久目录。禁止使用临时目录、相同或互相嵌套的路径，禁止覆盖旧快照。检查真实路径、权限和容量。同盘备份无法抵御硬盘损坏，建议另存加密副本到其他物理盘或 NAS。原先使用外部存储时，先确认其真实挂载，禁止在空挂载点创建替代目录。
- **路径和密钥。** 使用真实绝对路径。全新 `--init-new` 默认使用 `$HOME/.trade-helper-team`，未指定备份目录时创建私有的 `$HOME/.trade-helper-team-backups`。升级时显式指定原 `TRADE_HELPER_DATA_DIR`，安装器读取该目录下的 `backup-directory`。没有记录时必须用 `TRADE_HELPER_BACKUP_DIR` 指定已核实的现有目录，找不到时停止。原邮箱密钥、部署配置和 Caddy CA 数据须另行加密保管并验证可取回。
- 已安装实例用原账号、原数据目录和匹配的发布包升级。若原本存在的部署记录缺失、找不到数据库、资源目录或原密钥，或身份核对失败，停止并保护现场。旧本地团队版从未使用安装器登记时，核实来源后走第 4 节的快照迁入流程。禁止删除或改名现有数据库、清理数据卷、重置管理员、选择临时路径或调用 `--init-new` 继续。
- 确认从未部署且已获授权时，才使用明确的空数据目录首次安装。需要操作者输入 sudo、Codex 登录或超管密码时，在目标主机的交互环境输入。部署报告只记录路径、状态和检查结果。
- 检查目录权限、DNS、磁盘和端口占用。Mac 的网页监听用 8443，Web 进程使用 `127.0.0.1:18080`，Ubuntu 的网页监听用 443。优先复用属于本实例的监听进程。授权范围内可改变 Codex 监听端口，发现其它程序占用网页端口时先报告冲突。

### 必须开通办公局域网访问

macOS 和 Ubuntu 均须提供同一办公局域网内其他设备可使用的 HTTPS 登录页。检查主机上的 Python 3、实际网卡地址、端口与防火墙。路由器建议为服务器保留 DHCP 租约，或由网络管理员配置固定地址。禁止将 Web 的 18080、数据库、Codex 端口对外开放，禁止配置公网转发。

- macOS 用 `ifconfig` 核对以太网或 Wi-Fi 的 IPv4，Ubuntu 用 `ip -4 addr show up`。确认该地址属于办公网卡。排除 VPN、容器网桥和访客网络。全新安装只有一张符合条件的网卡时可自动选取。无法确定时向部署人员核实办公网卡。
- 在终端设置 `TRADE_HELPER_BIND_IP` 为实际办公网 IPv4，例如 `192.168.10.20`。未设置 `TRADE_HELPER_HOST` 时直接以 IP 登录。有稳定内网域名时可同时设置该变量，确认它解析到指定 IP。禁止用 localhost、回环地址、通配地址或公网地址交付。
- 使用 IP 部署时，先清除终端里过期的网络变量。macOS 每次启动代理及两平台执行安装器时会核对本机网卡，旧 IP 已失效时自动选择唯一符合条件的内网 IPv4。若配置了内网域名则保留域名并重新解析。多网卡无法唯一判断时显式指定。Ubuntu 已创建容器的端口映射不会因 Docker 重启而改变，换网后使用原版本的安装器重新绑定。沿用原数据目录和安装方式，执行普通升级。检测到地址失效时在停服前纠正。
- macOS 运行中换网时，可由超管从部署机的 `https://localhost:8443/login` 进入「系统状态」，核对代理绑定和当前网卡。在可信办公网点击「刷新访问地址」并确认，然后复验登录链接和员工设备。页面检测不会自行切换网络。Caddy 的控制端点仅使用数据目录内的 `services/caddy.sock`，权限 0600，禁止改成对外监听的管理端口。已配置内网域名时确认其唯一解析到新 IP。
- macOS 防火墙若询问是否允许 caddy 接受传入连接，请部署人员核对可执行文件并允许该应用。Ubuntu 检查办公网至 TCP 443 的入站规则。保留防火墙及其他服务原有的访问限制。

### macOS 选择服务范围

默认 `TRADE_HELPER_LAUNCHD_SCOPE=system`，使用系统级 LaunchDaemon 和 `sudo`，适合无人值守的 Mac mini。允许随账号登录启动、注销停止时，在已登录桌面的部署账号下设置 `export TRADE_HELPER_LAUNCHD_SCOPE=user`。两种范围都必须配置局域网 HTTPS。已有安装按数据目录的 `launchd-scope` 或已注册的 plist 确认并沿用原范围，用户级每次调用安装器都要指定 `user`。禁止在另一范围重复注册。

## 2. 安装并启动 Codex App Server

在计划运行 Codex 的主机上，用已授权的专用部署账户执行。安装脚本固定项目联调的 Codex `0.171.0`，启动脚本设置团队版需要的 `trade_helper_assistant` 权限配置。先确认所选服务账户和工作目录用于本项目。已有服务沿用原地址和令牌文件。复用前核对运行组件和搜索能力，普通模型回复无法验证搜索是否可用。

```bash
agent_codex_dir="$HOME/.local/share/trade-helper-codex"
mkdir -p "$agent_codex_dir/bin" "$agent_codex_dir/work"
bash ops/install-codex.sh "$agent_codex_dir/bin/codex"
export PATH="$agent_codex_dir/bin:$PATH"
codex --version
codex login status
```

安装脚本从经 SHA-256 校验的官方 `codex-package` 中安装 `codex`、`codex-code-mode-host` 和 `codex-exec-server`。在团队专用目录中，这三个可执行文件必须同级。旧安装即使版本号正确，也要执行上面的安装命令以补齐缺失组件。不要覆盖个人 Codex 安装或重置登录。

如果 App Server 已在运行，核实其实际使用上述目录。无需重复注册或更换端口，直接继续第 3 节。若有潜客任务失败，先按第 5 节排查。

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

- **macOS** 单独注册 `local.trade-helper-team.codex`。团队版安装器管理数据库、网页、后台进程、自动备份和代理。用 Python `plistlib` 生成 plist，将上面四个参数的绝对路径及监听地址写入 `ProgramArguments` 数组。设置 `RunAtLoad`、`KeepAlive` 为 true。环境变量 `PATH` 将专用 bin 目录放在前面，并包含 `/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin`。`HOME` 指向实际 Codex 登录账号的主目录，日志写入该账户私有目录。用 `plutil -lint` 检查后，按选定范围安装。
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

完成下方安装步骤后，确认 Web、worker 服务都使用该 URL，且两个服务都能读取令牌文件。

### Ubuntu Compose 或跨主机

容器内的 `127.0.0.1` 是容器自身。使用 Web 和 worker 都能解析并信任的 `wss://` 地址。让 TLS 反向代理转发到第 2 步实际监听的回环端口，并透传 WebSocket 握手与认证头。代理外部端口可以与 Codex 监听端口不同。代理配置示例见[部署指南的 AI 部分](README.md#4-配置-codex-app-server)。

1. 确认代理及证书就绪。从部署网络验证实际域名和端口，确认 Web 和 worker 都信任该证书。
2. 在 Ubuntu 上，已有部署先把令牌安全地复制到原数据目录中的 `keys/codex-app-server.token`，确保部署账号的容器 UID 能读。全新部署先执行下方安装步骤，待安装器创建目录后再复制令牌，以满足首次安装的空目录检查。
3. 导出实际的 `TRADE_HELPER_CODEX_URL` 和 `TRADE_HELPER_CODEX_TOKEN_FILE=/data/keys/codex-app-server.token`。Ubuntu 安装器会把明确传入的值写入 `compose.env`。跨主机 macOS 也用同一个 `wss://` URL，令牌路径设置为原生进程可读的主机绝对路径。

升级时保留原有 `TRADE_HELPER_CODEX_MODEL` 和数据库里的团队模型、推理强度。旧版首次升级后推理强度跟随 App Server，保留原有行为。超管在「AI 连接」保存的模型优先，其次使用部署变量，均未指定时跟随 App Server。验收无需更改团队模型或 Codex 个人配置。换端口时，先验证 App Server 的新监听，再更新代理上游或团队版 URL。仅修改 AI 配置时，按部署指南重载服务。

## 4. 安装或升级

准备实际的办公内网地址、数据和备份路径。使用完整、可追溯的发布包。保留已有部署的运行配置和原发布包。按实际情况只选一个入口。

| 情况 | 执行方式 |
| --- | --- |
| 确认从未部署 | `./install.sh --init-new`。成功后妥善保管密钥，初始化超管，按下文核实首份自动备份。 |
| 已有安装，需要升级 | 按[升级手册](UPGRADE-AGENT.md)依次执行 `bash ops/upgrade.sh --check` 和 `bash ops/upgrade.sh --apply`。升级前记录队列状态和业务核验基准，保留原数据库服务。安装器在升级时暂停投递、停止业务服务，生成并校验升级前快照后才迁移。记录快照路径。重试须使用同一目标发布包和同一备份路径。 |
| macOS 旧本地团队版迁入新安装，或从快照恢复到独立目标 | 先按[恢复到独立目标](README.md#恢复到独立目标)核验来源、创建并验证 v2 快照。显式指定独立空目标 `TRADE_HELPER_DATA_DIR` 和现有 `TRADE_HELPER_BACKUP_DIR`。执行 `./install.sh --restore-from "$snapshot" "$original_mail_key"`。两个参数分别是备份目录内的快照目录和原邮箱密钥文件的绝对路径。使用原账号登录，不初始化超管。 |

任一检查失败时保留原目录、密钥、快照和部署状态文件。不要清理 PostgreSQL 目录、改写登记或通过新 Compose 项目绕过升级。恢复后保持投递暂停，核验账户、客户、附件和历史邮件后再由操作者决定切换。旧实例和新实例不得同时处理同一批邮件。

macOS 安装器若提示「局域网验收未通过。本机服务已运行」，此时本机发布已完成，邮件队列已回到原状态。不要重新初始化或回滚数据库。核对防火墙的 Caddy 入站授权和实际办公网 IP，按[网页入口复验](README.md#3-初始化和验收网页入口)检查局域网 HTTPS、后台心跳和员工登录。若全新实例尚未签发管理员令牌，通过该节中的 `admin_setup` 操作在本机签发。

### 核验默认的每日自动备份

全新安装、恢复安装和升级都默认配置备份服务。无需额外创建 cron 或其他定时任务。沿用安装器登记的备份根目录，自动快照位于其 `daily/` 子目录。北京时间每天 03:00 在线备份数据库、资源和收件附件，保持投递队列原状态。默认保留最近 14 个成功备份日。新快照通过校验并登记后才清理旧的自动快照。禁止手动删除历史备份、密钥或升级快照来通过验收。

首次安装等待操作者创建超管，服务每分钟检查一次。已有超管的实例启动时会检查当前周期，缺少备份时自动补做一次。用户级 Mac 只有登录后才运行。关机或注销数天后只补当前周期。每日备份失败会在 15 分钟后重试。

1. 在原服务范围确认 macOS 的 `local.trade-helper-team.backup` 或 Ubuntu Compose 的 `backup` 正在运行。确认安装器输出的实际备份目录及剩余空间。
2. 等首份快照写入后按[每日自动备份验收](README.md#每日自动备份验收)执行只读的 `daily_backup --verify`。记录输出的快照目录和校验结果。该命令只校验当前周期的自动备份。缺少记录、校验失败或只有升级备份时，不能宣称自动备份验收通过。
3. 在超管「系统状态」核对最近自动备份时间。失败时先查备份日志、可用空间、目录权限和原密钥，保留失败现场和已有快照。修复原因后等待重试并复核。手工维护、恢复及升级前确认没有进行中的备份，手工停服范围需包含自动备份进程。

## 5. 按实际运行结果验收

1. 用正确主机名和可信根证书访问 `/api/v1/health/ready?workers=true`，要求 HTTP 200。检查实际登录页 `/login`。用根证书显式验证成功后，再通过员工设备的正常浏览器访问，确认无证书警告。依照部署人员提供的指纹核对根证书，按用户授权和设备策略设置信任，禁止跳过校验。macOS 入口为 `https://<办公网 IP 或域名>:8443/login`，Ubuntu 为 `https://<办公网 IP 或域名>/login`。[证书和检查命令](README.md#3-初始化和验收网页入口)见部署指南。仅全新实例通过 `/setup` 初始化超管。
2. 检查 Web 和 worker 的有效 `TRADE_HELPER_CODEX_URL`。Ubuntu 可分别执行 `"${team_compose[@]}" exec -T web printenv TRADE_HELPER_CODEX_URL` 和 worker 对应命令。macOS 从实际加载的 Web、worker 服务配置核对对应键值。报告 URL、服务状态和可访问性，凭据保持在本机。
3. 超管登录后查看「系统状态」，确认 SMTP、IMAP 和助手进程有新心跳。核对「外部访问地址」与 Caddy 的 HTTPS 登录地址。在另一台获授权的员工设备上确认地址可达、证书受信及登录页可用。仅有本机验证条件时报告跨设备验收待完成。不能用 localhost、回环源地址探测、跳过证书校验或端口监听代替跨设备验收。进入「AI 连接」点击「刷新模型」，核对最近读取时间、可用模型数量、连接地址、当前模型和推理强度的来源。若指定模型或档位已不可用，报告给管理员，保留原设置。点击「测试连接」，等待 worker 成功回复，核对本次测试时间、实际模型和请求档位。模型列表可读只代表 Web 能连接服务。用测试任务核对执行日志、AI 活动时间、进程心跳与实时推送。反向代理须允许同源 SSE，禁止缓存进度和邮件预览。
   潜客研究需单独验证。经用户授权后用管理员账号发起一次小规模研究，或重新提交指定的失败任务。在「详情」确认出现「公开来源检索完成」，并检查候选来源。不要自动录入客户。若只有「助手开始研究」且日志报告 `failed to spawn code-mode host` 或 `host executable was not found`，按第 2 节修复运行组件后重试。组件齐全仍没有搜索事件时，核对所用模型、账号的搜索能力及 App Server 日志。保留原有本机命令和网络权限限制。潜客研究最长 15 分钟，助手执行时每 30 秒更新心跳。
4. 确认服务由长驻服务管理器启动。升级后用原账号登录，抽查原有客户，下载并核对附件，检查邮箱连接和投递状态。验证重启后数据路径、身份和账户仍一致。首次部署至少完成一次隔离恢复演练，确认恢复库投递暂停，附件与原记录相符。
5. 交付时报告平台、服务范围及登录依赖、局域网登录地址、根证书路径与 SHA-256 指纹、跨设备验收结果、数据目录、每日备份执行时间、保留周期、实际快照路径与校验结果、同盘风险、Codex 实际监听、团队版连接 URL、模型来源及测试结果、投递状态和未通过的验收项。密钥、令牌和密码保留在授权存储。

故障定位按「App Server 在指定端口监听 → 使用代理时检查转发与证书 → Web 和 worker 均能访问目标 → 令牌匹配 → App Server 已登录且模型可用」执行。避免仅凭网页打开或端口可达就宣布安装完成。
