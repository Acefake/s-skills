# Antigravity MCP App 最小原型（`wukong-panel`）实现计划

- 对应规格：[2026-12-01-antigravity-mcp-panel-design.md](../specs/2026-12-01-antigravity-mcp-panel-design.md)
- 目标目录：`experiments/wukong-panel/`
- 全局约束：
  - 不修改 `plugins/wukong/` 与 `plugin-versions.lock.json`。
  - 不执行 `git commit` / `git push`。
  - 精确依赖版本：`@modelcontextprotocol/sdk@^1.32.2`、`@modelcontextprotocol/ext-apps@^1.7.5`、`zod@^3.25.76`、`esbuild@^0.28.2`、`typescript@^5.8.3`、`@types/node@^22.0.0`。
  - 产物必须零运行时 `node_modules`（`dist/server.mjs` + 单文件 `dist/app.html`）。

---

## 任务 1：初始化插件脚手架与配置

- 文件：
  - `experiments/wukong-panel/package.json`
  - `experiments/wukong-panel/tsconfig.json`
  - `experiments/wukong-panel/plugin.json`
  - `experiments/wukong-panel/mcp_config.json`
  - `experiments/wukong-panel/skills/wukong-panel/SKILL.md`
- 步骤：写入配置与技能说明，执行 `npm install`，检查安装后的 SDK 类型定义确认 `_meta` 与 `ext-apps/server` 注册接口。
- 验证：`node_modules` 安装完成且无版本冲突。

## 任务 2：领域类型与原子持久化存储

- 文件：
  - `experiments/wukong-panel/src/types.ts`
  - `experiments/wukong-panel/src/store.ts`
- 接口：`PanelStore` 提供 `getState`、`getStateIfChanged`、`updateStage`、`addScreenshot`、`readScreenshotDataUrl`、`upsertFinding`、`setFindingStatus`、`loadDemo`、`reset`；`computeReviewVerdict` 计算 `block / fix_before_merge / mergeable`。
- 验证：`npm run typecheck` 通过。

## 任务 3：Stdio MCP Server 与工具/资源注册

- 文件：`experiments/wukong-panel/src/server.ts`
- 要求：
  - 解析 `--data-dir=` 与 `--app-html=`。
  - 注册 `ui://wukong-panel/app.html`（`text/html;profile=mcp-app`，`prefersBorder: false`）。
  - 注册 4 个模型工具（`wukong_panel_open`、`wukong_panel_stage`、`wukong_panel_screenshot`、`wukong_panel_finding`）与 4 个面板专用工具（`panel_get_state`、`panel_get_screenshot`、`panel_set_finding_status`、`panel_demo_action`）。
  - 严禁向 `stdout` 输出非 MCP 帧日志。
- 验证：`npm run typecheck` 通过。

## 任务 4：单文件 MCP App 前端与打包脚本

- 文件：
  - `experiments/wukong-panel/src/app/template.html`
  - `experiments/wukong-panel/src/app/styles.css`
  - `experiments/wukong-panel/src/app/index.ts`
  - `experiments/wukong-panel/scripts/build.mjs`
- 要求：
  - 接入 `@modelcontextprotocol/ext-apps`（`connect()` 前注册全部回调，同步宿主主题变量）。
  - 三 Tab（流水线 + 时间线回放、截图证据 + before/after 滑块/并排对比、P0/P1/P2 评审清单 + 打开源码 + 发回修复 + 状态持久化）。
  - ≤ 2 并发 `callServerTool` 限流；严格 DOM 安全渲染，无未转义 `innerHTML`。
  - `build.mjs` 产出 `dist/server.mjs` 与内联单文件 `dist/app.html`（检查体积 < 2 MiB 且无外链脚本/样式）。
- 验证：`npm run typecheck && npm run build` 成功产出 `dist/server.mjs` 与 `dist/app.html`。

## 任务 5：单元测试、Stdio 集成测试与本地挂载

- 文件：
  - `experiments/wukong-panel/test/store.test.mjs`
  - `experiments/wukong-panel/test/mcp-server.test.mjs`
  - `experiments/wukong-panel/scripts/mount_agy.ps1`
- 验证：
  - `npm test` 全部通过（含通过真实 `StdioClientTransport` 验证 `tools/list` `_meta`、资源读取与 8 个工具全链路）。
  - 运行 `mount_agy.ps1` 创建 `~/.gemini/config/plugins/wukong-panel` 目录联接。
  - 运行 `python scripts/check_marketplace.py` 确认未影响主插件，再完成自审与只读子代理评审。
