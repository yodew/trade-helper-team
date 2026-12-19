# Trade Helper 团队版升级手册（供 Codex 和其他 Agent 执行）

用户只需把本文链接和升级要求交给有目标主机终端权限的 Codex。由 Agent 自动发现实例、选版、预检、执行、验收并汇报。默认升级到最新正式版。若指定版本则只取该正式标签。仅咨询、发布代码或请求预检时不执行生产变更。

## 1. 确认目标和原实例

1. 在获授权的部署机使用原部署账号。阅读[安装手册第一节](INSTALL-AGENT.md#1-确认生产主机和原数据)，核对 macOS 或 Ubuntu、办公网、服务范围、当前数据库、可用空间和备份挂载。检查有无正在进行的维护。保留旧发布包及原服务配置、Caddy CA、原邮箱密钥的受保护副本。报告中不得输出密码、令牌、密钥、连接串或客户内容。
2. 从 `$HOME/.config/trade-helper-team/installation` 读取数据目录，对照正在运行的服务，读取该目录的 `release-version`、`backup-directory`，核对两处 `database-identity`。macOS 复用 `launchd-scope`，Ubuntu 复用 `trade-helper-team` 项目、`compose.env`、原挂载和旧镜像。数据库必须在线。完全停服时只按原配置启动原数据库，不创建新库。
3. **有未完成的升级时优先恢复该次操作。** 存在 `upgrade-state` 时，读取其中的目标标识和备份路径，定位原发布包，核对 `bash ops/release-id.sh` 后直接按第 3 节继续。禁止改用新标签。遇到状态缺失、旧本地版未登记、目录冲突、密钥不匹配、锁或来源不明时停止并报告。此前从未登记的旧本地版按[独立恢复流程](README.md#恢复到独立目标)另行处理。
4. 全程禁止 `--init-new`、重置管理员、删除登记或快照、初始化数据库、删除数据卷、切换到空目录、手工降级迁移或对生产库覆盖恢复。不得将在线数据目录作为 Git 工作区。

## 2. 选定正式版并锁定源码

使用官方仓库。以下 Bash 命令可从任意目录执行。由 Agent 先确认发布包存放位置独立于原数据和备份目录。默认使用部署账号主目录下的独立目录。指定版本时把第一行改为对应的完整标签，例如 `requested=team-v0.2.0`。不要使用浮动分支、历史插件标签或预发布包。

```bash
requested=latest
set -euo pipefail
umask 077
repo=https://github.com/yodew/trade-helper-team.git
tag="$(git ls-remote --refs --tags "$repo" 'refs/tags/team-v*' | python3 -c '
import re, sys
tags = [line.split()[-1].split("/")[-1] for line in sys.stdin]
tags = [t for t in tags if re.fullmatch(r"team-v[0-9]+\.[0-9]+\.[0-9]+", t)]
requested = sys.argv[1]
if not tags or (requested != "latest" and requested not in tags):
    sys.exit("没有匹配的团队版正式标签")
print(max(tags, key=lambda t: tuple(map(int,t[6:].split(".")))) if requested == "latest" else requested)
' "$requested")"
root="$HOME/.local/share/trade-helper-team-releases"
mkdir -p "$root"
stage="$(mktemp -d "$root/$tag.XXXXXX")"
git clone --depth 1 --single-branch --branch "$tag" "$repo" "$stage"
commit="$(git -C "$stage" rev-parse "refs/tags/$tag^{commit}")"
test "$commit" = "$(git -C "$stage" rev-parse HEAD)"
cd "$stage/apps/trade-helper-team"
test "team-v$(cat server/trade_helper_team/VERSION)" = "$tag"
printf '%s\n' "$tag" "$commit" "$stage"
bash ops/release-id.sh
```

记录标签、完整提交、发布包路径和目标标识。读取该提交的 `AGENTS.md`、[更新记录](../../../CHANGELOG.md) 和本手册，按从旧到新核对所有跨越版本的变更、迁移、停服和前置条件。若有中间版本要求，逐版升级并验收。旧自定义发布名或相同版本不同摘要须先核对来源。当前版本更新时禁止降级。

## 3. 预检和执行

在上一步固定的 `apps/trade-helper-team` 内运行。原部署使用的独立备份目录可以位于同一内置硬盘。确认外置备份盘仍挂载。保留旧代码和旧快照，预留新快照、构建及迁移空间。

```bash
bash ops/upgrade.sh --check
```

预检只读取部署登记、目录、原库身份、密钥指纹和业务计数。记录账号、客户、资源、邮箱、草稿、收件、投递、助手任务计数及投递暂停状态。确认已完成超管初始化。核对现有 [每日备份](README.md#每日自动备份验收) 和原附件样本。确认在途发信、助手任务、自动备份结束并进入维护窗口。任何核验失败先解决原因，禁止绕过。若完整发布标识已相同且无未完成升级，直接验收，无需重装。

```bash
bash ops/upgrade.sh --apply
```

该命令重复预检后调用同一发布包的 `./install.sh`。由安装器记录队列状态，暂停投递、停止业务服务，生成并校验 `*-before-upgrade` 快照后才迁移、启动并检查服务。记录输出的快照路径。保留 Codex App Server 的原监听、模型和凭据。安装器按原状态恢复投递，原来暂停的队列继续暂停。不要额外启动另一套服务或手动恢复队列。

## 4. 验收和异常处理

- 复查 `bash ops/upgrade.sh --check`。已安装与目标标识应相同。比对前后计数、投递状态和原附件样本。若同步或队列恢复引起变化，逐项核实。发现异常减少、原账号无法登录、出现初始化页或密钥不符时停止交付，保留现场，避免继续写入或重复发信。
- 按[安装手册](INSTALL-AGENT.md)核验受信 HTTPS 登录、`/api/v1/health/ready?workers=true`、员工设备、原账号及超管「系统状态」版本、三个后台心跳、AI 连接和自动备份。使用原授权会话或由操作者本机登录。不得索要聊天中的密码。生产验收不主动发送邮件。无员工设备、登录权限或系统授权时明确标记待验项。
- 失败后保留 `upgrade-state`、`upgrade-state.verified`、日志、原路径和已验证快照。先核对是否已完成本机发布。若仅局域网验收失败，修复网络后复验。升级中断则修复原因后在原发布包重试第 3 节。快照丢失或损坏时找回原快照。需要回退时另获授权，在独立空目标恢复与旧包匹配的快照，保持投递暂停，核实待核实邮件、迁移后的新增业务和切换方案。禁止两套实例并行投递。
- 报告原版本、目标版本及提交、变更摘要、备份路径和校验、数据对比、队列、原账号与附件、HTTPS 地址、后台和未通过项。只有实际核验通过的项目才能报告成功。
