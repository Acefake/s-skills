import { promises as fs } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  RESOURCE_MIME_TYPE,
  registerAppResource,
  registerAppTool,
} from '@modelcontextprotocol/ext-apps/server';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod/v4';
import { PanelStore } from './store.js';
import {
  computeReviewVerdict,
  type PipelineState,
  type Tier,
} from './types.js';
import {
  launchLocalBrowser,
  startWebCompanion,
  type WebCompanionHandle,
} from './web-companion.js';

const APP_URI = 'ui://wukong-panel/app.html';
const MAX_APP_HTML_BYTES = 10 * 1024 * 1024;

const StageIdSchema = z.enum(['spec', 'plan', 'implement', 'verify', 'review', 'deliver']);
const StageStatusSchema = z.enum(['pending', 'running', 'done', 'failed', 'skipped']);
const AgentRoleSchema = z.enum([
  'coordinator',
  'research',
  'planner',
  'author',
  'docs',
  'tester',
  'verifier',
]);
const AgentStatusSchema = z.enum(['working', 'waiting', 'done', 'blocked']);
const SeveritySchema = z.enum(['P0', 'P1', 'P2']);
const FindingStatusSchema = z.enum(['open', 'fixed', 'wontfix']);
const ScreenshotRoleSchema = z.enum(['before', 'after', 'evidence']);
const TierSchema = z.union([z.literal(0), z.literal(1), z.literal(2), z.literal(3)]);

interface CliOptions {
  dataDir: string;
  appHtmlPath: string;
  enableWeb: boolean;
  webOnly: boolean;
  sidecar: boolean;
  webPort: number;
}

function parsePort(raw: string | undefined): number {
  if (!raw) return 0;
  const parsed = Number.parseInt(raw.trim(), 10);
  return Number.isInteger(parsed) && parsed >= 0 && parsed <= 65535 ? parsed : 0;
}

function resolveSidecarPluginDataDir(execDataDir: string | undefined): string | null {
  const raw = execDataDir?.trim();
  if (!raw) return null;
  let cur = path.resolve(raw);
  const trail: string[] = [];
  for (;;) {
    const base = path.basename(cur);
    if (base === 'sidecar_data') {
      const pluginName = trail[trail.length - 1];
      if (!pluginName) return null;
      return path.join(path.dirname(cur), 'plugin_data', pluginName);
    }
    const parent = path.dirname(cur);
    if (parent === cur) return null;
    trail.push(base);
    cur = parent;
  }
}

function parseCliOptions(argv: readonly string[]): CliOptions {
  const hereDir = path.dirname(fileURLToPath(import.meta.url));
  let explicitDataDir: string | null = null;
  let appHtmlPath =
    process.env.WUKONG_PANEL_APP_HTML?.trim() ||
    path.join(hereDir, 'app.html');
  let enableWeb = /^(1|true|yes)$/i.test(process.env.WUKONG_PANEL_WEB?.trim() ?? '');
  let webOnly = false;
  let sidecar = false;
  let explicitWebPort: number | null = null;

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg.startsWith('--data-dir=')) {
      const val = arg.slice('--data-dir='.length).trim();
      if (val) explicitDataDir = val;
    } else if (arg === '--data-dir' && argv[i + 1]) {
      const val = argv[i + 1].trim();
      if (val) explicitDataDir = val;
      i += 1;
    } else if (arg.startsWith('--app-html=')) {
      const val = arg.slice('--app-html='.length).trim();
      if (val) appHtmlPath = val;
    } else if (arg === '--app-html' && argv[i + 1]) {
      const val = argv[i + 1].trim();
      if (val) appHtmlPath = val;
      i += 1;
    } else if (arg === '--web') {
      enableWeb = true;
    } else if (arg === '--web-only') {
      enableWeb = true;
      webOnly = true;
    } else if (arg === '--sidecar') {
      enableWeb = true;
      webOnly = true;
      sidecar = true;
    } else if (arg.startsWith('--web-port=')) {
      enableWeb = true;
      explicitWebPort = parsePort(arg.slice('--web-port='.length));
    } else if (arg === '--web-port' && argv[i + 1]) {
      enableWeb = true;
      explicitWebPort = parsePort(argv[i + 1]);
      i += 1;
    }
  }

  const dataDir =
    explicitDataDir ||
    process.env.WUKONG_PANEL_DATA_DIR?.trim() ||
    (sidecar ? resolveSidecarPluginDataDir(process.env.ANTIGRAVITY_EXECUTABLE_DATA_DIR) : null) ||
    path.join(os.homedir(), '.wukong', 'panel-data');

  const webPort =
    explicitWebPort !== null
      ? explicitWebPort
      : sidecar
        ? parsePort(process.env.ANTIGRAVITY_SIDECAR_WEB_PORT) ||
          parsePort(process.env.WUKONG_PANEL_WEB_PORT) ||
          parsePort(process.env.PORT)
        : parsePort(process.env.WUKONG_PANEL_WEB_PORT) ||
          parsePort(process.env.ANTIGRAVITY_SIDECAR_WEB_PORT) ||
          parsePort(process.env.PORT);

  return {
    dataDir: path.resolve(dataDir),
    appHtmlPath: path.resolve(appHtmlPath),
    enableWeb,
    webOnly,
    sidecar,
    webPort,
  };
}

function summarizeState(state: PipelineState): string {
  const verdict = computeReviewVerdict(state.findings);
  const doneCount = state.stages.filter((s) => s.status === 'done').length;
  const active = state.stages.find((s) => s.status === 'running' || s.status === 'failed');
  const stageDesc = active ? `${active.label} (${active.status})` : `${doneCount}/${state.stages.length} 已完成`;
  const workers = state.agents.filter((a) => a.role !== 'coordinator');
  const agentDone = workers.filter((a) => a.status === 'done').length;
  const agentSegment = workers.length > 0 ? ` · 分身 ${agentDone}/${workers.length} 完成` : '';
  return [
    `[${state.title}] 档位 T${state.tier} · 版本 v${state.version}`,
    `阶段：${stageDesc}${agentSegment} · 截图 ${state.screenshots.length} 张 · 评审结论：${verdict.label} (P0:${verdict.p0} / P1:${verdict.p1} / P2:${verdict.p2})`,
  ].join('\n');
}

function statePayload(state: PipelineState): Record<string, unknown> {
  return {
    state,
    verdict: computeReviewVerdict(state.findings),
  };
}

function toolErrorResult(message: string) {
  return {
    isError: true,
    content: [{ type: 'text' as const, text: message }],
  };
}

async function readAppHtml(appHtmlPath: string): Promise<string> {
  const stat = await fs.stat(appHtmlPath);
  if (!stat.isFile()) {
    throw new Error(`App HTML is not a regular file: ${appHtmlPath}`);
  }
  if (stat.size <= 0) {
    throw new Error(`App HTML is empty: ${appHtmlPath}`);
  }
  if (stat.size > MAX_APP_HTML_BYTES) {
    throw new Error(`App HTML exceeds ${MAX_APP_HTML_BYTES} bytes: ${appHtmlPath}`);
  }
  return fs.readFile(appHtmlPath, 'utf-8');
}

export interface PanelRuntime {
  server: McpServer;
  store: PanelStore;
  ensureWebCompanion: () => Promise<WebCompanionHandle>;
  getWebUrl: () => string | null;
  close: () => Promise<void>;
}

function createPanelServer(options: CliOptions): PanelRuntime {
  const store = new PanelStore(options.dataDir);
  let companion: WebCompanionHandle | null = null;
  let companionStarting: Promise<WebCompanionHandle> | null = null;

  const ensureWebCompanion = async (): Promise<WebCompanionHandle> => {
    if (companion) return companion;
    if (!companionStarting) {
      const startWithFallback = async (): Promise<WebCompanionHandle> => {
        try {
          const sidecarToken = options.sidecar
            ? process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN?.trim() || undefined
            : undefined;
          return await startWebCompanion({
            store,
            appHtmlPath: options.appHtmlPath,
            port: options.webPort,
            sidecarMode: options.sidecar,
            sidecarToken,
          });
        } catch (err) {
          const code = (err as NodeJS.ErrnoException)?.code;
          if (code === 'EADDRINUSE' && options.webPort > 0 && !options.sidecar) {
            console.error(
              `[wukong-panel] Port ${options.webPort} in use, falling back to an ephemeral loopback port.`,
            );
            return startWebCompanion({
              store,
              appHtmlPath: options.appHtmlPath,
              port: 0,
              sidecarMode: false,
            });
          }
          throw err;
        }
      };

      companionStarting = startWithFallback()
        .then((handle) => {
          companion = handle;
          console.error(`[wukong-panel] Local browser companion listening at ${handle.url}`);
          return handle;
        })
        .catch((err) => {
          companionStarting = null;
          throw err;
        });
    }
    return companionStarting;
  };

  const server = new McpServer({
    name: 'wukong-panel',
    version: '0.1.0',
  });

  registerAppResource(
    server,
    'Wukong Panel',
    APP_URI,
    {
      description: 'Wukong 流水线、截图对比与 P0/P1/P2 评审看板',
      mimeType: RESOURCE_MIME_TYPE,
      _meta: {
        ui: {
          prefersBorder: false,
        },
      },
    },
    async () => {
      const html = await readAppHtml(options.appHtmlPath);
      return {
        contents: [
          {
            uri: APP_URI,
            mimeType: RESOURCE_MIME_TYPE,
            text: html,
            _meta: {
              ui: {
                prefersBorder: false,
              },
            },
          },
        ],
      };
    },
  );

  registerAppTool(
    server,
    'wukong_panel_open',
    {
      title: 'Wukong Panel',
      description: '打开或刷新 Wukong Panel 侧边栏（在 Codex/终端等宿主可传 openBrowser: true 返回并打开本地浏览器伴侣地址），查看当前流水线阶段、像素分身云阵、截图证据与评审清单。',
      inputSchema: {
        loadDemo: z.boolean().optional().describe('可选：为 true 时载入 7 角色全流程演练数据以便预览效果'),
        openBrowser: z.boolean().optional().describe('可选：为 true 时按需启动 127.0.0.1 本地浏览器伴侣并在系统浏览器中打开（适用于 Codex CLI/Desktop 等宿主）'),
      },
      _meta: {
        ui: {
          resourceUri: APP_URI,
        },
        'com.google.antigravity/ui': {
          entrypoints: [
            { type: 'aux_pane', title: 'Wukong Panel' },
            { type: 'global', title: 'Wukong Panel' },
          ],
        },
      },
    },
    async (args) => {
      const state = args?.loadDemo ? await store.loadDemo() : await store.getState();
      let webUrl: string | undefined;
      let browserLaunched: boolean | undefined;

      if (args?.openBrowser || options.enableWeb || companion) {
        try {
          const handle = await ensureWebCompanion();
          webUrl = handle.url;
          if (args?.openBrowser) {
            const res = await launchLocalBrowser(handle.url);
            browserLaunched = res.launched;
          }
        } catch (err) {
          console.error('[wukong-panel] Failed to start web companion:', err);
        }
      }

      const summary = summarizeState(state);
      const hint = webUrl
        ? `浏览器伴侣地址：${webUrl}${browserLaunched ? '（已自动在浏览器打开）' : '（点击或复制该地址在浏览器查看）'}`
        : '提示：Antigravity 右侧 Wukong Panel 将自动弹出；若此前手动关闭过，可点右上角「+ → Wukong Panel」或左侧栏「Wukong Panel」打开。';
      const text = `${summary}\n${hint}`;
      return {
        content: [{ type: 'text', text }],
        structuredContent: {
          ...statePayload(state),
          ...(webUrl ? { webUrl } : {}),
          ...(browserLaunched !== undefined ? { browserLaunched } : {}),
        },
      };
    },
  );

  server.registerTool(
    'wukong_panel_stage',
    {
      title: 'Sync Pipeline Stage',
      description: '更新 Wukong Panel 的流水线标题、验证档位与阶段状态，并追加时间线事件。',
      inputSchema: {
        stageId: StageIdSchema.describe('阶段标识'),
        status: StageStatusSchema.describe('阶段状态'),
        title: z.string().optional().describe('可选：任务标题'),
        tier: TierSchema.optional().describe('可选：验证档位 0-3'),
        summary: z.string().optional().describe('可选：当前阶段摘要'),
        note: z.string().optional().describe('可选：写入时间线的事件描述'),
        resetBeforeUpdate: z.boolean().optional().describe('可选：为 true 时先清空旧流水线再更新'),
      },
    },
    async (args) => {
      try {
        const state = await store.updateStage({
          stageId: args.stageId,
          status: args.status,
          title: args.title,
          tier: args.tier as Tier | undefined,
          summary: args.summary,
          note: args.note,
          resetBeforeUpdate: args.resetBeforeUpdate,
        });
        return {
          content: [{ type: 'text', text: summarizeState(state) }],
          structuredContent: statePayload(state),
        };
      } catch (error) {
        return toolErrorResult(error instanceof Error ? error.message : String(error));
      }
    },
  );

  server.registerTool(
    'wukong_panel_screenshot',
    {
      title: 'Attach Screenshot Evidence',
      description: '登记本地截图到 Wukong Panel（仅保存元数据，不把图片字节放进模型结果）。支持同 group 下 before/after 对比。',
      inputSchema: {
        stageId: StageIdSchema.describe('所属阶段'),
        title: z.string().describe('截图标题'),
        filePath: z.string().describe('本地截图文件路径（png/jpg/jpeg/webp/svg，≤ 5 MiB）'),
        caption: z.string().optional().describe('可选：说明文字'),
        group: z.string().optional().describe('可选：对比分组名（同组 before/after 自动配对对比）'),
        role: ScreenshotRoleSchema.optional().describe('可选：before / after / evidence'),
        id: z.string().optional().describe('可选：指定截图 ID 以更新已有条目'),
      },
    },
    async (args) => {
      try {
        const { entry, state } = await store.addScreenshot(args);
        return {
          content: [
            {
              type: 'text',
              text: `已登记截图 ${entry.id}（${entry.role ?? 'evidence'}）：${entry.title}\n${summarizeState(state)}`,
            },
          ],
          structuredContent: {
            screenshot: entry,
            ...statePayload(state),
          },
        };
      } catch (error) {
        return toolErrorResult(error instanceof Error ? error.message : String(error));
      }
    },
  );

  server.registerTool(
    'wukong_panel_finding',
    {
      title: 'Upsert Review Finding',
      description: '新增或按 ID 更新一条 P0/P1/P2 评审发现，并自动重算合并结论。',
      inputSchema: {
        severity: SeveritySchema.describe('严重程度：P0 / P1 / P2'),
        title: z.string().describe('问题标题'),
        detail: z.string().describe('触发条件、后果与修复建议'),
        filePath: z.string().optional().describe('可选：源码文件路径'),
        lineStart: z.number().int().positive().optional().describe('可选：起始行号'),
        lineEnd: z.number().int().positive().optional().describe('可选：结束行号'),
        status: FindingStatusSchema.optional().describe('可选：open / fixed / wontfix'),
        id: z.string().optional().describe('可选：已有发现 ID（如 F-001）'),
      },
    },
    async (args) => {
      try {
        const { finding, state } = await store.upsertFinding(args);
        const verdict = computeReviewVerdict(state.findings);
        return {
          content: [
            {
              type: 'text',
              text: `已同步评审项 ${finding.id} [${finding.severity}] (${finding.status})：${finding.title}\n当前结论：${verdict.label}`,
            },
          ],
          structuredContent: {
            finding,
            ...statePayload(state),
          },
        };
      } catch (error) {
        return toolErrorResult(error instanceof Error ? error.message : String(error));
      }
    },
  );

  server.registerTool(
    'wukong_panel_agent',
    {
      title: 'Sync Subagent Clone',
      description: '在 Wukong Panel 的「分身」云阵视图中新增、更新或移除并行子代理 / 群体工作者。',
      inputSchema: {
        id: z.string().min(1).describe('分身标识（如 protocol-author、verifier）'),
        status: AgentStatusSchema.optional().describe('状态：working / waiting / done / blocked（remove=true 时可省略）'),
        name: z.string().optional().describe('可选：展示名称'),
        role: AgentRoleSchema.optional().describe('可选：角色（author / docs / research / verifier / tester / coordinator）'),
        group: z.string().optional().describe('可选：所属云岛分组名（如 协议修复与文档）'),
        task: z.string().optional().describe('可选：当前分工说明'),
        message: z.string().optional().describe('可选：最新协同消息'),
        remove: z.boolean().optional().describe('可选：为 true 时从云阵中移除该分身'),
      },
    },
    async (args) => {
      try {
        const result = await store.upsertAgent(args);
        const text = result.removed
          ? `已收回分身 @${args.id}\n${summarizeState(result.state)}`
          : `已同步分身 @${result.agent!.id} [${result.agent!.status}] (${result.agent!.group})\n${summarizeState(result.state)}`;
        return {
          content: [{ type: 'text', text }],
          structuredContent: {
            ...(result.agent ? { agent: result.agent } : {}),
            ...(result.removed ? { removed: true } : {}),
            ...statePayload(result.state),
          },
        };
      } catch (error) {
        return toolErrorResult(error instanceof Error ? error.message : String(error));
      }
    },
  );

  registerAppTool(
    server,
    'panel_get_state',
    {
      title: 'Panel Get State',
      description: 'App-only polling endpoint for Wukong Panel state.',
      inputSchema: {
        sinceVersion: z.number().int().nonnegative().optional(),
      },
      _meta: {
        ui: {
          visibility: ['app'],
        },
      },
    },
    async (args) => {
      const result = await store.getStateIfChanged(args?.sinceVersion);
      if (result.unchanged) {
        return {
          content: [{ type: 'text', text: `unchanged@${result.version}` }],
          structuredContent: { unchanged: true, version: result.version },
        };
      }
      return {
        content: [{ type: 'text', text: `state@${result.state.version}` }],
        structuredContent: {
          unchanged: false,
          version: result.state.version,
          ...statePayload(result.state),
        },
      };
    },
  );

  registerAppTool(
    server,
    'panel_get_screenshot',
    {
      title: 'Panel Get Screenshot',
      description: 'App-only lazy loader for registered screenshot data URLs.',
      inputSchema: {
        id: z.string().min(1),
      },
      _meta: {
        ui: {
          visibility: ['app'],
        },
      },
    },
    async (args) => {
      const result = await store.readScreenshotDataUrl(args.id);
      return {
        content: [{ type: 'text', text: result.ok ? `loaded:${result.id}` : (result.error ?? 'error') }],
        structuredContent: result as unknown as Record<string, unknown>,
      };
    },
  );

  registerAppTool(
    server,
    'panel_set_finding_status',
    {
      title: 'Panel Set Finding Status',
      description: 'App-only endpoint to persist finding status changes immediately.',
      inputSchema: {
        id: z.string().min(1),
        status: FindingStatusSchema,
      },
      _meta: {
        ui: {
          visibility: ['app'],
        },
      },
    },
    async (args) => {
      try {
        const state = await store.setFindingStatus(args.id, args.status);
        return {
          content: [{ type: 'text', text: `${args.id}->${args.status}` }],
          structuredContent: statePayload(state),
        };
      } catch (error) {
        return toolErrorResult(error instanceof Error ? error.message : String(error));
      }
    },
  );

  registerAppTool(
    server,
    'panel_demo_action',
    {
      title: 'Panel Demo Action',
      description: 'App-only endpoint to load demo data or reset state.',
      inputSchema: {
        action: z.enum(['load', 'reset']),
      },
      _meta: {
        ui: {
          visibility: ['app'],
        },
      },
    },
    async (args) => {
      const state = args.action === 'load' ? await store.loadDemo() : await store.reset();
      return {
        content: [{ type: 'text', text: `demo:${args.action}@${state.version}` }],
        structuredContent: statePayload(state),
      };
    },
  );

  return {
    server,
    store,
    ensureWebCompanion,
    getWebUrl: () => companion?.url ?? null,
    close: async () => {
      if (companion) {
        await companion.close();
        companion = null;
      }
    },
  };
}

async function main(): Promise<void> {
  const options = parseCliOptions(process.argv.slice(2));
  const runtime = createPanelServer(options);

  const shutdown = () => {
    void runtime.close().finally(() => process.exit(0));
  };
  process.once('SIGINT', shutdown);
  process.once('SIGTERM', shutdown);

  if (options.enableWeb) {
    await runtime.ensureWebCompanion();
  }

  if (options.webOnly) {
    const url = runtime.getWebUrl();
    if (url) {
      console.error(`[wukong-panel] Standalone web companion ready at ${url}`);
    }
    return;
  }

  const transport = new StdioServerTransport();
  await runtime.server.connect(transport);
}

main().catch((error) => {
  console.error('[wukong-panel] Fatal server error:', error);
  process.exit(1);
});
