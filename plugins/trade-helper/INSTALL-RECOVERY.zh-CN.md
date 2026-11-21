# 安装配置与失败恢复

安装器更新客户端配置时先写同目录临时文件，完成刷新后再原子替换。原有非外贸助手配置继续保留；配置没有变化时不重写、不增加备份。

Skills 先复制到暂存目录再切换。相同内容重复安装不会重新复制；替换已有内容时保留唯一名称的备份。配置备份同样使用唯一名称，避免同秒运行覆盖。

客户端注册阶段使用操作系统文件锁。另一个安装器正在修改注册时返回 `INSTALL_ALREADY_RUNNING`，进程退出后系统释放锁。

一次安装选择多个客户端时，在修改前保存所选客户端配置和 Skills 快照。任一客户端配置、MCP 验收或注册验收失败，恢复本次改动。该事务不恢复或覆盖客户业务数据。运行环境先在独立代际目录完成安装，再验收 MCP 和客户端注册；全部通过后才原子更新活动环境选择文件。失败会恢复注册及选择文件，旧环境保留。

自动恢复本身失败时返回 `CLIENT_CONFIG_ROLLBACK_FAILED`，原始快照保留在仅当前用户可访问的恢复目录。错误消息指出目录，目录中的 `recovery.txt` 将快照编号对应到原路径；不要删除恢复目录，先完成恢复。正常成功或成功回滚后会清理临时快照。

其他注册错误包括 `CLIENT_CONFIG_INVALID`、`CLIENT_CONFIG_NOT_WRITABLE`、`CLIENT_CONFIG_WRITE_FAILED`。自动检测只把可执行客户端列为可用；只有历史配置目录时返回 `CLIENT_EXECUTABLE_MISSING`。用户明确指定 `--client` 时仍允许预先生成对应客户端配置；Codex 注册需要可执行的 Codex CLI。

命令行参数错误在中文和 JSON 模式下均返回退出码 2；安装失败返回非零。macOS 和 Windows 双击入口保留安装子进程的失败退出码。

## Codex 状态恢复范围与依据

安装器只添加本地 `trade-helper-local` marketplace，保存 `CODEX_HOME/config.toml` 和 `CODEX_HOME/plugins/cache/trade-helper-local/trade-helper` 的原状。没有设置 `CODEX_HOME` 时使用 `~/.codex`。不会读取登录凭据或备份其他插件与客户资料。

2026-11-16 核对 upstream HEAD 为 `75fc67e8f4284a669eebd90ab6bc9ef7697e876e`。固定源码依据：

- [本地 marketplace 添加与配置持久化测试](https://github.com/openai/codex/blob/75fc67e8f4284a669eebd90ab6bc9ef7697e876e/codex-rs/core-plugins/src/marketplace_add.rs#L301)：本地来源登记到用户 config.toml，保留原路径，不复制 marketplace 到受管目录。
- [插件缓存目录布局](https://github.com/openai/codex/blob/75fc67e8f4284a669eebd90ab6bc9ef7697e876e/codex-rs/core-plugins/src/store.rs#L102)：按 marketplace、插件、版本组织缓存；安装在对应插件目录内切换。
- [插件安装及删除范围](https://github.com/openai/codex/blob/75fc67e8f4284a669eebd90ab6bc9ef7697e876e/codex-rs/core-plugins/src/store.rs#L302)。

隔离 HOME 测试将假 Codex 的 marketplace、插件开关与 MCP 注册持久化到同一配置路径，并在插件缓存中写入安装内容。注入后续注册验收失败后，检查原配置字节、旧缓存和此前禁用状态全部恢复。假客户端不能替代真实平台验收；未来 Codex 改变持久化布局时需要更新兼容测试。

## 当前验证边界

- macOS：真实 POSIX 原子替换、只读目录、中文空格目录、MCP 启动、shell 失败退出码，以及隔离 HOME 多客户端失败恢复。
- Windows：覆盖 `runtime/Scripts/python.exe` 路径选择和 JSON 注册保真；Windows 文件锁分支与 PowerShell 入口仍需真实 Windows 验收。不得将假客户端或 macOS 路径测试标记为 Windows 实测通过。
- 验证不使用真实邮箱和真实客户数据库，不发送真实邮件，不修改开发者已安装客户端。

## 生命周期入口

在完整插件目录内使用相同安装入口，默认 action 仍为 install，既有命令保持可用：

```bash
python3 scripts/install.py --action status --client codex --json
python3 scripts/install.py --action repair --client codex --install-missing --json
python3 scripts/install.py --action update --client codex --install-missing --json
python3 scripts/install.py --action uninstall --client codex --json
```

可重复 `--client` 选择多个客户端，修改类操作支持 `--dry-run`。`status` 不创建工作区、数据库或运行环境，不同步依赖、不修复配置；未安装返回 `not_installed`，健康为 `ready`，存在问题为 `needs_repair`。有错误时退出码非零。检查会核对实际 MCP 命令、参数及必需 Skill 文件，而非只检查目录或命令退出码。

`repair` 对健康安装返回 `unchanged`，保留原配置字节。需要补齐缺项时，已有 Skill 内容保持不变，只补缺失文件；JSON 客户端更新运行命令时保留 `env` 和其他扩展字段，尤其自定义数据配置路径。与既有远程同名 MCP 冲突时拒绝替换。

`install` 对相同运行代码和依赖复用健康环境；`update` 在全新代际内重新安装。虚拟环境不在安装后改名，避免破坏绝对启动路径；选择文件位于工作区 `runtime-state.json`，上一代保留供恢复。无选择文件的旧安装仍可使用旧 runtime 布局。原生插件启动器在有选择文件时执行已验收的代际，不能以新源码覆盖它。候选环境若不兼容现有数据库，初始化验收失败，不修改原库版本或切换旧环境。

客户端注册、选择文件或验收失败时恢复原状态。自动恢复自身失败时，除私有恢复快照外也保留候选环境，避免仍指向它的注册失效。不要手工删除恢复材料。邮件投递或数据维护进行中返回 `DELIVERY_OR_MAINTENANCE_ACTIVE`，不强制切换或中断投递。

### Codex 配置保全

Codex 常规 MCP 列表不包含全部限制字段，不能据此重建注册。安装器还会只读解析用户配置中的对应 MCP 表，仅向父进程返回是否存在无法保留的设置，不输出配置内容。普通环境变量保留，传给原生命令时抑制原始输出；包含工具白名单、黑名单、审批等扩展设置时，若当前原生更新命令无法完整保留，则返回 `CODEX_CUSTOM_CONFIG_REQUIRES_REVIEW`，原环境与配置保持不变。无法完整读取用户配置时返回 `CODEX_CONFIG_UNVERIFIED`，不会假设它没有自定义设置。

原生命令限制依据：[Codex MCP 命令源码](https://github.com/openai/codex/blob/main/codex-rs/cli/src/mcp_cmd.rs)。2026-11-17 核对 list/get 为不同字段投影，add 创建新配置并使用默认限制值，因此不能把 list/get 当作完整备份。

### 卸载与保留

`uninstall` 移除选中客户端内本插件拥有的 MCP 注册和未修改的 Skills，默认保留客户数据库、附件、邮箱配置、备份、工作区及全部运行代际。不会清空数据目录，也不会发送或补发邮件。自定义同名注册和修改过的 Skill 保留，并返回 warning；若同名 MCP 因自定义而保留，状态为 `uninstalled_with_retained_settings`、该客户端注册状态为 `retained_custom`，不能宣称已移除它。重复卸载是空操作。清除业务数据不属于此命令，需要另行明确选择与确认。

1.0.0 的发布验收范围为 macOS。

活动发送保护同时包含运行环境级门和数据库级门：运行环境级门按受管解释器所在目录识别安装归属，因此显式指定其他客户库、客户端自定义业务 HOME 或外置配置文件，仍会阻止该运行环境在 SMTP 进行中切换；数据库级门继续阻止恢复抹掉投递状态。

## 无系统 Python 的受管引导

macOS/Linux 使用 `sh scripts/bootstrap-run.sh --client CLIENT --install-missing --json`；Windows PowerShell 使用 `& .\scripts\bootstrap-run.ps1 --client CLIENT --install-missing --json`。本地双击入口和 GitHub 引导均委托到同一路径，旧 `python3 scripts/install.py` 入口保持兼容。

引导先验证官方 uv 0.13.1 归档的固定 SHA-256，再解包和执行。摘要与架构映射随包发布在 `bootstrap-assets.tsv`；没有“跳过校验”选项。可用 `TRADE_HELPER_BOOTSTRAP_ARCHIVE` 指向预先取得的离线归档，仍必须通过相同摘要。下载、校验或版本检查失败时不执行归档，也不切换原环境。

受管 uv 位于安装 HOME 的 `tools/uv`，Python 位于 `tools/python`，缓存位于 `cache/uv`。Python 固定使用经该 uv 版本内置目录解析的 3.12 系列，下载包的摘要由 uv 验证；优先国内镜像，失败回退官方源。`--no-bin --no-registry` 限定安装范围。Python 入口缺 uv 时也使用此校验引导，不再通过全局/用户 pip 安装 uv。已有兼容 uv 可以继续使用。

状态与 dry-run 不下载依赖；没有 `--install-missing` 时不准备缺失依赖。引导参数错误返回退出码 2 和 `INVALID_ARGUMENTS`；校验失败返回 `BOOTSTRAP_CHECKSUM_MISMATCH` 等错误。正常 JSON 标准输出只包含最终对象，进度进入标准错误。

macOS ARM64 已在隔离 HOME、中文空格目录且屏蔽系统 Python 命令的环境中，真实下载 uv/Python、安装依赖并完成 14 工具/3 资源 SDK 验收。重复安装及状态检查后，活动选择、数据库、统一配置和客户端注册字节不变。宿主本身仍装有 Python，因此这不等同于无 Python 干净系统 VM。Windows 无当前主机实测记录。

macOS 成品验收使用空用户目录、最小 PATH 和系统沙盒限制预装开发工具。通过安装器注册后，使用受管 Python 启动 MCP；旧宿主清单中的 `python3` 入口保留给已有 Python 的环境。已用真实 Codex、Claude Code、Qwen Code、Kimi Code CLI 和 Cursor CLI 验证注册或连接。Cursor 首次使用本地 MCP 时按客户端流程批准。

引导来源：固定版本 [uv 0.13.1 发布](https://github.com/astral-sh/uv/releases/tag/0.13.1)、[Python 下载摘要检查](https://github.com/astral-sh/uv/blob/0.13.1/crates/uv-python-managed/src/downloads.rs)、[同版内置下载目录](https://github.com/astral-sh/uv/blob/0.13.1/crates/uv-python-managed/download-metadata.json)。摘要取自 GitHub 发布资产元数据，Python 3.12 对应 macOS/Windows 目录项均带摘要；未使用远程可变脚本作为未校验执行入口。

## 生成诊断包

安装后可运行 `trade-helper diagnostics --output 诊断.zip --json`。文件必须使用新名称。诊断包包含插件、系统和运行环境版本、各项检查状态及错误码。客户库、业务记录、配置、访问日志和凭证不会被打包。可先查看 ZIP 内唯一的 `diagnostics.json` 再决定是否分享。
