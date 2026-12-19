# Trade Helper 团队版开发入口

本仓库用于开发独立运行的 Trade Helper 团队版。项目范围、架构、实施顺序和验收标准见 [团队版开发指引](apps/trade-helper-team/AGENTS.md)。

## 安装与升级

- 用户要求升级时，自动按 [Agent 升级手册](apps/trade-helper-team/ops/UPGRADE-AGENT.md) 和 [更新记录](CHANGELOG.md) 执行。默认选择最新的 `team-vX.Y.Z` 正式标签，锁定提交，核对原部署、数据和备份，执行预检、升级及验收。已中断的升级先找回原目标包。不要要求用户手动运行命令或提供密码。
- 安装、启动或验收时，使用 [Agent 安装手册](apps/trade-helper-team/ops/INSTALL-AGENT.md)。已有实例禁止重新初始化。仅提交、推送或打标签时不操作生产服务。

## 开发

- 团队网页是员工和超管的业务入口。客户、资源、邮箱、权限和审计由团队版后端管理。
- 团队版维护邮件和潜客任务的指令、模板和输出校验，通过 Codex App Server 执行 AI 任务。潜客搜索由 AI 助手完成。
- 个人工作台和旧 Trade Helper 插件均不在团队版交付范围内。旧版本仅供核对业务规则和历史数据格式。
- 开发前读取团队版开发指引，并按 [首版迭代计划](apps/trade-helper-team/ITERATIONS.md) 和验收条件推进。
