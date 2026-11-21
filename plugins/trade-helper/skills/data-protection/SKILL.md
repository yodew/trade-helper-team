---
name: data-protection
description: Back up, verify, preview restoration of, restore, or explicitly migrate the local Trade Helper customer database. Use when the user asks to 备份客户资料, 校验备份, 恢复客户数据, 迁移历史客户库, or 回退插件版本. Preserve historical data and require a current preview plus explicit confirmation before restoration.
---

# 客户数据保护

默认使用中文。通过受管运行环境运行 `trade-helper data ... --json`，把路径、校验摘要和确认令牌留在内部。备份只包含 SQLite 客户、标签、事件、邮件计划和投递记录以及扩展表，不包含 SMTP 密钥、原始样品文件或插件程序。

## 备份与校验

- 用户要求备份时运行 `trade-helper data backup --json`，可按用户指定位置增加 `--backups-dir`，自定义客户库增加 `--db`。备份使用 SQLite 一致性复制，不能直接复制活动数据库的主文件来代替。
- 校验运行 `trade-helper data verify --backup BACKUP --json`。备份 SQLite 文件和相邻 `.sha256` 文件需一起保留。缺失、损坏或不匹配的校验文件不能通过手工重写校验值来绕过。
- 用户持有以前手工保存、没有校验文件的数据库时，可经用户选择后把该文件作为 `backup --db LEGACY_FILE` 的只读来源，生成新的一致性备份；不修改原始文件，不把没有来源证据的文件称作可信历史备份。

## 恢复

1. 运行 `trade-helper data restore-preview --backup BACKUP --json`，必要时带 `--db`。
2. 向用户展示当前与恢复后的客户、标签、跟进和邮件记录数量，以及恢复会替换当前资料的范围。只有用户明确确认这个具体预览后才能继续。要求备份、检查、升级插件或开发功能均不等于确认恢复真实客户资料。
3. 使用该预览内部返回的 `confirmation_token`，运行 `trade-helper data restore --backup BACKUP --confirm TOKEN --json`。不要捏造令牌、把令牌展示给普通用户或记录到日志。
4. 数据或备份变化导致确认过期时，重新预览并重新取得对新预览的确认。恢复成功时说明恢复前状态已另行保留安全备份；恢复本身不发送任何邮件。

## 显式迁移

用户授权迁移或升级历史客户数据时，运行 `trade-helper data migrate --json`，自定义来源增加 `--db`。当前仅支持把已识别的版本 0 结构显式登记为版本 2，迁移前备份并记录迁移账本。版本 2 返回 `unchanged`。未来版本、结构不匹配或迁移记录异常时停止，保留原件，不清理标签、不重建客户 ID、不修改版本来强行启动。

## 失败处理

- `DATABASE_BUSY` 或 `DATABASE_COPY_TIMEOUT`：等待写入完成，或关闭占用该客户库的其他程序后重试；不要终止不属于插件的进程。
- `BACKUP_NOT_STANDALONE`：选择由本工具生成的独立备份；活动 WAL 数据库应通过一致性备份生成快照。
- 校验、迁移账本或结构异常：保留文件，说明未完成操作和可用备份；不要静默忽略错误。
- 恢复失败时保留恢复前安全备份，不反复自动恢复、不自动发送旧邮件计划。


## 程序回退

用户要求回退程序版本时，先生成并校验当前客户库的完整备份。检查 0.2.0 至 0.3.2 时，让旧程序使用已校验备份的独立副本。旧版查询也会运行初始化，可能合并仅大小写或空格不同的标签。当前业务库继续由新版管理，待核实邮件在新版投递历史中查看。
