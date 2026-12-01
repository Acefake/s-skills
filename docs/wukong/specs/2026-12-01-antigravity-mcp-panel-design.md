# Antigravity MCP App 最小原型（`wukong-panel`）设计规格

- 日期：2026-12-01
- 状态：已确认，待实现
- 位置：`experiments/wukong-panel/`（独立实验插件，挂载至 `~/.gemini/config/plugins/wukong-panel`，不触碰 `plugins/wukong/` 与 `plugin-versions.lock.json`）

---

## 1. 目标与范围

在 Antigravity 右侧辅助面板（`aux_pane`）和左侧全局入口（`global`）提供 `wukong-panel` 最小原型，打造三合一可视化工作台：

1. **流水线进度与时间线回放**：6 个标准阶段（`spec → plan → implement → verify → review → deliver`），支持节点状态高亮、点击查看阶段摘要，以及拖动时间线回看历史事件。
2. **截图证据与对比**：登记本地截图元数据，按组自动配对 `before / after` 并支持滑块对比与并排对比，点击放大预览；源文件缺失或超限时降级提示。
3. **评审清单联动**：展示 `P0 / P1 / P2` 发现与 `ask-review` 结论（`不建议合并 / 修后合并 / 可合并`），支持按严重度与状态过滤、状态即时持久化（`open / fixed / wontfix`）、调用 `com.google.antigravity/toggle-aux-pane` 在侧边打开源码，以及调用 `app.sendMessage()` 把单条修复指令发回主对话。

### 不在本期范围

- 不改动 `plugins/wukong/` 主插件代码与 `plugin-versions.lock.json`。
- 不监听 Antigravity 宿主私有内存中的 subagent 内部事件流（由模型调用 `wukong_panel_*` 工具显式同步）。
- 不引入外部 CDN 脚本或独立 HTTP/WebSocket 服务端口。

---

## 2. 技术方案与取舍

| 方案 | 做法 | 取舍 |
| --- | --- | --- |
| **方案 1（采用）**：Node/TS 单体打包 + `tools/call` 轮询 | `@modelcontextprotocol/sdk`（服务端）+ `@modelcontextprotocol/ext-apps`（前端），`esbuild` 分别打包为 `dist/server.mjs` 与单文件 `dist/app.html`，状态原子落盘到 `${PLUGIN_DATA}/state.json` | 本机已具备 Node v22；前后端共享 TS 类型；运行时零 `node_modules`、零端口冲突；满足默认 CSP `default-src 'none'`；未来可直接合入 `plugins/wukong/` |
| 方案 2：Python MCP Server + Vite/React | 用 `.venv` Python 写服务端、Vite 构建前端 | 依赖本机 `.venv` 路径，类型需跨语言双份维护，迁移到零依赖插件包更重 |
| 方案 3：本地 HTTP/WS 推送 + 放开 `connectDomains` | 另起本地 WS 服务推送事件 | 需处理端口冲突、鉴权和 CSP 放行，偏离官方推荐的 `tools/call` 路径 |

---

## 3. 核心数据结构

```ts
export type Tier = 0 | 1 | 2 | 3;
export type StageId = 'spec' | 'plan' | 'implement' | 'verify' | 'review' | 'deliver';
export type StageStatus = 'pending' | 'running' | 'done' | 'failed' | 'skipped';
export type Severity = 'P0' | 'P1' | 'P2';
export type FindingStatus = 'open' | 'fixed' | 'wontfix';

export interface StageNode {
  id: StageId;
  label: string;
  status: StageStatus;
  summary?: string;
  updatedAt?: string;
}

export interface TimelineEvent {
  seq: number;
  at: string;
  stageId: StageId;
  kind: 'stage' | 'screenshot' | 'finding' | 'note';
  message: string;
}

export interface ScreenshotEntry {
  id: string;
  stageId: StageId;
  title: string;
  caption?: string;
  filePath: string; // 仅服务端读盘或 builtin://demo/*，模型结果与前端不暴露任意读盘能力
  mimeType: 'image/png' | 'image/jpeg' | 'image/webp' | 'image/svg+xml';
  group?: string;
  role?: 'before' | 'after' | 'evidence';
  createdAt: string;
}

export interface ReviewFinding {
  id: string;
  severity: Severity;
  title: string;
  detail: string;
  filePath?: string;
  lineStart?: number;
  lineEnd?: number;
  status: FindingStatus;
  createdAt: string;
  updatedAt: string;
}

export interface PipelineState {
  version: number;
  runId: string;
  title: string;
  tier: Tier;
  updatedAt: string;
  stages: StageNode[];
  events: TimelineEvent[];
  screenshots: ScreenshotEntry[];
  findings: ReviewFinding[];
}
```

评审结论计算规则与 `ask-review` 保持一致：
- 存在未解决（`open`）`P0` → `不建议合并`（`block`）
- 无未解决 `P0` 且存在未解决 `P1` → `修后合并`（`fix_before_merge`）
- 其余情况 → `可合并`（`mergeable`）

---

## 4. MCP 接口与 UI 协议

- **UI 资源**：`ui://wukong-panel/app.html`，MIME `text/html;profile=mcp-app`，`_meta.ui.prefersBorder = false`。每次 `resources/read` 从磁盘读取打包后的 `dist/app.html`（上限 10 MiB，构建门禁控制 < 2 MiB），便于迭代 UI 而无需重启服务。
- **模型可调用工具（4 个，工具名不硬编码插件前缀）**：
  1. `wukong_panel_open`：全部参数可选（支持入口空参 `{}` 打开），声明 `_meta.ui.resourceUri` 与 `com.google.antigravity/ui.entrypoints`（`aux_pane` + `global`），返回摘要与 `{ state, verdict }`。
  2. `wukong_panel_stage`：更新标题、验证档位、阶段状态与摘要（支持 `resetBeforeUpdate` 开启新一轮流水线），追加 `TimelineEvent`。
  3. `wukong_panel_screenshot`：校验文件存在、扩展名白名单（`.png/.jpg/.jpeg/.webp/.svg`）与大小（≤ 5 MiB），仅登记元数据（不把图片 base64 放进模型 `CallToolResult`）。
  4. `wukong_panel_finding`：新增或按 `id` 更新 `P0/P1/P2` 发现，包含路径与起止行号。
- **面板专用工具（`visibility: ["app"]`，4 个）**：
  1. `panel_get_state({ sinceVersion? })`：前端每 2 秒轻量轮询；版本未变返回 `{ unchanged: true, version }`。
  2. `panel_get_screenshot({ id })`：按已登记 `id` 读取图片返回 `data:` URI（内置演示图生成内嵌 SVG data URI）。
  3. `panel_set_finding_status({ id, status })`：用户点击「已修 / 忽略 / 重开」时立即原子落盘。
  4. `panel_demo_action({ action: "load" | "reset" })`：一键载入演示数据或清空重置。

---

## 5. 安全、并发与错误处理

- **防路径遍历与轨迹膨胀**：`panel_get_screenshot` 仅接受已登记在 `state.screenshots` 中的 `id`，拒绝任意路径参数；模型侧 `wukong_panel_screenshot` 永不返回 base64 图片字节，规避 1 MiB 轨迹上限。
- **防 XSS**：前端使用 DOM API（`textContent` / 显式转义），禁止把工具输入拼接进未转义 `innerHTML`。
- **CSP 合规**：单文件 HTML 内联 CSS 与 IIFE JS，构建脚本校验不包含任何外链 `http(s)://` `<script>` 或 `<link>`。
- **原子写入与串行队列**：`PanelStore` 使用串行异步队列写盘，通过同目录临时文件 + `rename`（含 Windows `EPERM`/`EBUSY` 短暂重试）避免并发覆盖或半截 JSON；坏文件自动回退为空闲状态并打印警告到 `stderr`（严禁写 `stdout` 污染 JSON-RPC）。
- **宿主并发与能力降级**：前端对 `callServerTool` 做 ≤ 2 并发限流（低于宿主 4 并发上限），切页或关闭视图中止时不弹窗报错；`打开源码` 处理 `-32601` / `isError` 降级提示；`发回修复` 仅在 `getHostCapabilities()?.message` 可用时启用。

---

## 6. 迁入 `plugins/wukong/` 路径

1. 原型使用独立的 `experiments/wukong-panel/`，与 `plugins/wukong/` 完全隔离。
2. 验收通过后，只需将 `mcp_config.json`、`dist/server.mjs`、`dist/app.html` 移入 `plugins/wukong/`，在现有技能（`run-plan`、`control-ui`、`ask-review`、`debug`）按工具后缀探测启用即可，且 `mcp_config.json` 仅由 Antigravity 读取，不影响 Claude Code 与 Codex。

---

## 7. 压力自检

1. **10 倍数据量**：若流水线持续运行产生大量事件，时间线只保留最近 200 条（`MAX_TIMELINE_EVENTS = 200`），避免 `state.json` 和轮询响应无限膨胀；图片仅按可视需求懒加载并缓存在前端 `Map` 中。
2. **文件被删除或移动**：截图文件在登记后被删除时，`panel_get_screenshot` 返回 `{ ok: false, error }`，界面展示降级占位卡，不崩溃。
3. **跨会话/多工具并发**：工具调用通过 `PanelStore` 串行队列执行；Windows 下文件锁冲突通过临时文件写 + 重命名重试规避。
