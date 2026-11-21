# 工作台前端开发

本目录使用 React、TypeScript 和 Vite。普通用户使用随插件附带的构建成品，不需要安装 Node 或前端依赖。

开发者使用 Node 24 与 pnpm 11：

```bash
pnpm install --frozen-lockfile
pnpm lint
pnpm test
pnpm build
```

构建输出位于 `../src/trade_helper/workbench_static`，由本机 Python 服务同源交付。构建后通过 `python -m trade_helper.cli workbench open` 打开，不能直接访问 Vite 地址代替已认证业务验收。`dev` 只用于组件开发，正式验收使用构建成品与真实本地服务。

开发时 react-grab/react-scan 仅在 Vite DEV 中加载，可用 `VITE_DISABLE_REACT_DEVTOOLS=1` 关闭。正式资源不包含这些工具、源码映射或远程字体。静态扫描为 `pnpm run doctor --json`（注意 `pnpm doctor` 是包管理器自己的命令）。

用户操作与平台验收边界统一见 [工作台说明](../WORKBENCH.zh-CN.md)。两主题设计与本轮可访问性检查范围见 [DESIGN.md](DESIGN.md)。
