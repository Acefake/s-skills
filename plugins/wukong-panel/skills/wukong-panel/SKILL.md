---
name: wukong-panel
description: "「打开 wukong 面板」「同步到 Wukong Panel」「把分身、截图和评审放进面板」「Codex 浏览器看悟空面板」。在 Antigravity 原生侧边栏或 Codex 本地浏览器伴侣中，用 16-bit 像素 7 角色筋斗云动画联动 Wukong 流水线阶段、并行分身、截图对比与 P0/P1/P2 评审清单。Use when synchronizing pipeline stages, parallel subagents, UI screenshots, or review findings to the Wukong Panel MCP App or local browser companion."
disable-model-invocation: true
---

# Wukong Panel 流水线与 7 角色分身联动

本技能用于把当前会话中的 **6 阶段流水线**、**7 角色并行子代理（像素分身云阵）**、**截图前后对比证据** 与 **评审发现（P0/P1/P2）** 同步到 `Wukong Panel`（Antigravity 右侧常驻侧边栏，或 Codex / Claude Code 本地 `127.0.0.1` 浏览器伴侣）。

## 工具探测原则（不硬编码前缀）

不同宿主下工具可能暴露为 `wukong_panel_*` 或 `<插件名>_panel_wukong_panel_*`。调用前按工具名后缀匹配当前会话实际可用的工具；未找到对应工具时直接降级为纯文本输出，不报错中断主任务。

## 宿主打开方式

- **Antigravity**：
  - 调用 `wukong_panel_open({})` 打开右侧常驻 `aux_pane` / `global` MCP App 侧边栏。
  - 若已启用内置 Sidecar（`sidecars/panel/sidecar.json`，ID `wukong-panel/panel`），还可在对话中直接输出可点击胶囊链接 `[Wukong Panel](sidecar://wukong-panel/panel/)`，实现与 Swarm UI 相同的一键开关侧边栏入口。
- **Codex（CLI / IDE / Desktop）**：
  - 安装配置：在仓库根目录运行 `powershell -NoProfile -File plugins/wukong-panel/scripts/setup_codex.ps1`（或在 `~/.codex/config.toml` 配置 `[mcp_servers.wukong_panel]` 并传入 `--web` 参数）。
  - 打开面板：调用 `wukong_panel_open({ openBrowser: true })` 按需启动回环地址 `http://127.0.0.1:<端口>/` 伴侣页并自动打开浏览器；Codex 无 Antigravity 专有 `sidecar://` 协议，在回复中直接输出可点击 Markdown 链接 `[打开 Wukong Panel](http://127.0.0.1:<端口>/)` 即可一键打开。
  - 离线单独查看：`node plugins/wukong-panel/dist/server.mjs --data-dir="$HOME/.codex/wukong-panel-data" --web-only`。
- **Claude Code**：安装 `wukong-panel` 插件后通过根 `.mcp.json` 自动挂载本地 stdio MCP + `--web` 浏览器伴侣，调用 `wukong_panel_open({ openBrowser: true })` 查看面板。

## 标准同步顺序

1. **开工自动打开面板 + 一键入口胶囊**：进入第 2 档及以上任务或并行分身时，先调 `wukong_panel_stage`（设 `resetBeforeUpdate: true` 写入标题、档位与首个运行阶段），再立刻调用 `wukong_panel_open`（Antigravity 传 `{}` 自动触发右侧 `aux_pane` 弹出；Codex / Claude Code 传 `{ openBrowser: true }` 自动打开浏览器伴侣），并在首条进度回复附一键入口（Antigravity 在 Sidecar 已启用时输出 `[Wukong Panel](sidecar://wukong-panel/panel/)`，否则提示右上角 `+ → Wukong Panel`；Codex 输出 `[打开 Wukong Panel](http://127.0.0.1:<端口>/)`）。
2. **推进流水线阶段**：在 `spec`、`plan`、`implement`、`verify`、`review`、`deliver` 切换时调用 `wukong_panel_stage`，写明 `status`（`pending` / `running` / `done` / `failed` / `skipped`）与简短 `summary`。
3. **同步并行子代理（7 角色像素分身云阵）**：派发或回收子代理 / 群体工作者时调用 `wukong_panel_agent`：
   - 传 `id`（如 `code-scout`、`plan-architect`、`core-author`、`docs-sync`、`e2e-tester`、`pro-verifier`）、`role`（`research` / `planner` / `author` / `docs` / `tester` / `verifier` / `coordinator`）、`group`（工作云岛分组名，如 `探索与规划`、`实现与文档`、`测试与评审`）、`status`（`working` / `waiting` / `done` / `blocked`）、`task` 与 `message`；
   - 需要移除分身时传 `id` 与 `remove: true`。
4. **登记截图证据**：界面前后对比或验证截图保存后，调用 `wukong_panel_screenshot` 传入本地路径、`stageId`、`title`；前后对比给两张图传相同 `group` 与 `role: "before" / "after"`。工具只登记元数据，不把图片字节塞进模型上下文。
5. **同步评审清单**：在 `ask-review` 或自审输出发现后，逐条调用 `wukong_panel_finding` 写入 `severity`（`P0`/`P1`/`P2`）、`title`、`detail`、`filePath`、`lineStart`/`lineEnd`；修复或复核后传同一 `id` 更新 `status` 为 `fixed` 或 `wontfix`。
