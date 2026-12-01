import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';
import { z } from 'zod/v4';
import { buildFullSquadDemoState } from '../demo-storyboard.js';
import {
  computeReviewVerdict,
  type FindingStatus,
  type PipelineState,
  type ReviewFinding,
  type ReviewVerdict,
  type ScreenshotEntry,
  type Severity,
  type StageId,
} from '../types.js';
import {
  buildStageTimelineGroups,
  ConcurrencyLimiter,
  deriveUnifiedAgents,
  reconstructPipelineAtScrub,
  ScreenshotCache,
  shouldApplyStateVersion,
  toFileUri,
  type StageTimelineGroup,
} from './helpers.js';
import { createIcon, type IconName } from './icons.js';
import { buildPixelCloudFormationCanvas } from './pipeline-canvas.js';
import {
  createPixelHeaderAvatar,
  createPixelRoleAvatar,
  PIXEL_ROLE_PALETTE,
} from './pixel-art.js';

type ActiveTab = 'pipeline' | 'screenshots' | 'findings';
type InspectorSelection = { kind: 'agent'; id: string } | { kind: 'stage'; id: StageId } | null;
type SeverityFilter = 'ALL' | Severity;
type StatusFilter = 'open' | 'all';
type CompareMode = 'split' | 'side';

interface ToastState {
  message: string;
  isError: boolean;
}

const MAX_IN_FLIGHT = 2;
const POLL_INTERVAL_MS = 2000;
const ToggleAuxPaneResultSchema = z
  .object({
    isError: z.boolean().optional(),
  })
  .passthrough();

const app = new App({ name: 'Wukong Panel', version: '0.1.0' }, {});

let currentState: PipelineState | null = null;
let currentVerdict: ReviewVerdict | null = null;
let activeTab: ActiveTab = 'pipeline';
let selection: InspectorSelection = null;
const expandedStageOverrides = new Map<StageId, boolean>();
let scrubCount: number | null = null; // null = Live
let replayTimer: number | null = null;
let replaySpeed: 1 | 2 = 1;
let activePipelineSync: (() => void) | null = null;

let severityFilter: SeverityFilter = 'ALL';
let statusFilter: StatusFilter = 'open';
const compareModeByGroup = new Map<string, CompareMode>();
const splitPercentByGroup = new Map<string, number>();

const screenshotCache = new ScreenshotCache();
const pendingMutations = new Set<string>();
let toast: ToastState | null = null;
let toastTimer: number | null = null;

let lightboxItem: { entry: ScreenshotEntry; dataUrl: string } | null = null;
let lastLightboxShotId: string | null = null;

const limiter = new ConcurrencyLimiter(MAX_IN_FLIGHT);
const isBrowserCompanion =
  window.parent === window || document.documentElement.dataset.wpTransport === 'http';
const sidecarUiToken =
  new URLSearchParams(window.location.search).get('token')?.trim() || null;
let pollInFlight = false;
let lastKnownVersion: number | undefined;
let companionEventSource: EventSource | null = null;

function companionPostHeaders(): Record<string, string> {
  return {
    'Content-Type': 'application/json',
    'X-Wukong-Panel': '1',
    ...(sidecarUiToken ? { 'X-Sidecar-Token': sidecarUiToken } : {}),
  };
}

async function callBrowserCompanionApi<T>(
  name: string,
  args: Record<string, unknown>,
): Promise<T> {
  if (name === 'panel_get_state') {
    const qs =
      typeof args.sinceVersion === 'number'
        ? `?sinceVersion=${encodeURIComponent(String(args.sinceVersion))}`
        : '';
    const res = await fetch(`/api/state${qs}`, { cache: 'no-store' });
    const data = (await res.json()) as Record<string, unknown>;
    if (!res.ok) throw new Error(String(data.error ?? `HTTP ${res.status}`));
    return data as T;
  }
  if (name === 'panel_get_screenshot') {
    const id = String(args.id ?? '');
    const res = await fetch(`/api/screenshot?id=${encodeURIComponent(id)}`, {
      cache: 'no-store',
    });
    const data = (await res.json()) as Record<string, unknown>;
    if (!res.ok && data.ok !== false) {
      throw new Error(String(data.error ?? `HTTP ${res.status}`));
    }
    return data as T;
  }
  if (name === 'panel_set_finding_status') {
    const res = await fetch('/api/finding-status', {
      method: 'POST',
      headers: companionPostHeaders(),
      body: JSON.stringify({ id: args.id, status: args.status }),
    });
    const data = (await res.json()) as Record<string, unknown>;
    if (!res.ok) throw new Error(String(data.error ?? `HTTP ${res.status}`));
    return data as T;
  }
  if (name === 'panel_demo_action') {
    const res = await fetch('/api/demo', {
      method: 'POST',
      headers: companionPostHeaders(),
      body: JSON.stringify({ action: args.action }),
    });
    const data = (await res.json()) as Record<string, unknown>;
    if (!res.ok) throw new Error(String(data.error ?? `HTTP ${res.status}`));
    return data as T;
  }
  throw new Error(`Unsupported companion API action: ${name}`);
}

async function copyTextSafe(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to execCommand fallback
  }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

async function callServerLimited<T = Record<string, unknown>>(
  name: string,
  args: Record<string, unknown>,
): Promise<T> {
  return limiter.run(async () => {
    if (isBrowserCompanion) {
      return callBrowserCompanionApi<T>(name, args);
    }
    const res = await app.callServerTool({ name, arguments: args });
    if (res.isError) {
      const text = res.content?.find((c) => c.type === 'text')?.text ?? `${name} 调用失败`;
      throw new Error(text);
    }
    return (res.structuredContent ?? {}) as T;
  });
}

function showToast(message: string, isError = false): void {
  toast = { message, isError };
  if (toastTimer !== null) {
    window.clearTimeout(toastTimer);
  }
  toastTimer = window.setTimeout(() => {
    toast = null;
    render();
  }, 4500);
  render();
}

function isAbortLikeError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  const msg = err instanceof Error ? err.message : String(err);
  return /abort|cancel|closed|teardown/i.test(msg);
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function iconButton(
  icon: IconName,
  label: string,
  className: string,
  onClick: () => void,
  disabled = false,
): HTMLButtonElement {
  const btn = el('button', className);
  btn.type = 'button';
  btn.disabled = disabled;
  btn.append(createIcon(icon, 13));
  if (label) {
    btn.append(document.createTextNode(label));
  }
  btn.onclick = onClick;
  return btn;
}

function formatTime(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function findingStatusLabel(status: FindingStatus): string {
  switch (status) {
    case 'open': return '未解决';
    case 'fixed': return '已修复';
    case 'wontfix': return '已忽略';
  }
}

function applyState(next: PipelineState, verdict?: ReviewVerdict): void {
  if (!shouldApplyStateVersion(currentState?.version, next.version)) {
    return;
  }
  const prevVersion = currentState?.version;
  const prevRunId = currentState?.runId;
  currentState = next;
  currentVerdict = verdict ?? computeReviewVerdict(next.findings);
  lastKnownVersion = next.version;
  screenshotCache.syncWithState(next);

  if (prevRunId && prevRunId !== next.runId) {
    stopReplay();
    scrubCount = null;
    selection = null;
    expandedStageOverrides.clear();
  }

  if (prevVersion !== next.version) {
    // Snap back to Live and stop playback whenever timeline shrinks to or below the scrubbed index.
    if (scrubCount !== null && scrubCount >= next.events.length) {
      stopReplay();
      scrubCount = null;
    }
    const workers = next.agents.filter((a) => a.role !== 'coordinator');
    if (selection?.kind === 'agent' && !workers.some((a) => a.id === selection!.id)) {
      selection = null;
    }
    if (!selection && workers.length > 0) {
      const activeWorker = workers.find((a) => a.status === 'working' || a.status === 'blocked');
      if (activeWorker) {
        selection = { kind: 'agent', id: activeWorker.id };
      }
    }
  }
  render();
  if (activeTab === 'screenshots') {
    ensureVisibleScreenshotsLoaded();
  }
}

function extractStateFromToolResult(structured: Record<string, unknown> | undefined): void {
  if (!structured) return;
  const maybeState = structured.state as PipelineState | undefined;
  if (maybeState && typeof maybeState.version === 'number' && Array.isArray(maybeState.stages)) {
    const maybeVerdict = structured.verdict as ReviewVerdict | undefined;
    applyState(maybeState, maybeVerdict);
  }
}

async function pollStateOnce(): Promise<void> {
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const payload = await callServerLimited<{
      unchanged?: boolean;
      version?: number;
      state?: PipelineState;
      verdict?: ReviewVerdict;
    }>('panel_get_state', lastKnownVersion !== undefined ? { sinceVersion: lastKnownVersion } : {});
    if (payload.unchanged) {
      if (typeof payload.version === 'number') {
        lastKnownVersion = payload.version;
      }
      return;
    }
    if (payload.state) {
      if (!currentState || payload.state.version > currentState.version) {
        applyState(payload.state, payload.verdict);
      }
    }
  } catch (err) {
    if (!isAbortLikeError(err)) {
      console.warn('[wukong-panel] poll failed:', err);
    }
  } finally {
    pollInFlight = false;
  }
}

function ensureScreenshotLoaded(entry: ScreenshotEntry): void {
  if (!currentState) return;
  if (!screenshotCache.needsLoad(currentState, entry)) return;
  const stateVersionAtFetch = currentState.version;
  const fp = screenshotCache.markLoading(currentState, entry);
  void callServerLimited<{
    id: string;
    ok: boolean;
    dataUrl?: string;
    error?: string;
  }>('panel_get_screenshot', { id: entry.id })
    .then((res) => {
      if (res.ok && res.dataUrl) {
        screenshotCache.markReady(entry.id, fp, res.dataUrl);
      } else {
        screenshotCache.markError(
          entry.id,
          fp,
          res.error ?? '无法加载截图',
          currentState?.version ?? stateVersionAtFetch,
        );
      }
      render();
    })
    .catch((err) => {
      if (isAbortLikeError(err)) {
        screenshotCache.dropIfMatching(entry.id, fp);
        return;
      }
      screenshotCache.markError(
        entry.id,
        fp,
        err instanceof Error ? err.message : String(err),
        currentState?.version ?? stateVersionAtFetch,
      );
      render();
    });
}

function ensureVisibleScreenshotsLoaded(): void {
  if (!currentState) return;
  for (const shot of currentState.screenshots) {
    ensureScreenshotLoaded(shot);
  }
}

function stopReplay(): void {
  if (replayTimer !== null) {
    window.clearInterval(replayTimer);
    replayTimer = null;
  }
}

function syncPipelineOrRender(): void {
  if (activeTab === 'pipeline' && activePipelineSync) {
    activePipelineSync();
  } else {
    render();
  }
}

function startReplay(totalEvents: number): void {
  stopReplay();
  if (totalEvents === 0) return;
  if (scrubCount === null || scrubCount >= totalEvents) {
    scrubCount = 1;
  }
  selection = null;
  syncPipelineOrRender();
  const intervalMs = replaySpeed === 2 ? 550 : 1050;
  replayTimer = window.setInterval(() => {
    if (!currentState) {
      stopReplay();
      return;
    }
    const max = currentState.events.length;
    if (scrubCount === null || scrubCount >= max) {
      scrubCount = null;
      stopReplay();
      syncPipelineOrRender();
      return;
    }
    scrubCount += 1;
    if (scrubCount >= max) {
      scrubCount = null;
      stopReplay();
    }
    syncPipelineOrRender();
  }, intervalMs);
}

async function runDemoAction(action: 'load' | 'reset'): Promise<void> {
  if (pendingMutations.has(`demo:${action}`)) return;
  pendingMutations.add(`demo:${action}`);
  render();
  try {
    const res = await callServerLimited<{ state?: PipelineState; verdict?: ReviewVerdict }>(
      'panel_demo_action',
      { action },
    );
    stopReplay();
    scrubCount = null;
    selection = null;
    expandedStageOverrides.clear();
    screenshotCache.clear();
    if (res.state) {
      let nextState = res.state;
      let nextVerdict = res.verdict;
      // If an older in-memory MCP server process returned the legacy 3-agent demo,
      // upgrade seamlessly to the shared 7-role 26-beat storyboard so animation plays immediately.
      if (action === 'load' && nextState.agents.length < 6) {
        nextState = buildFullSquadDemoState({
          version: nextState.version,
          runId: nextState.runId,
          findingFilePathA: nextState.findings[0]?.filePath,
          findingFilePathB: nextState.findings[1]?.filePath,
        });
        nextVerdict = computeReviewVerdict(nextState.findings);
      }
      applyState(nextState, nextVerdict);
      if (action === 'load' && nextState.events.length > 1) {
        activeTab = 'pipeline';
        scrubCount = 1;
        startReplay(nextState.events.length);
      }
    }
    showToast(
      action === 'load'
        ? '已启动 7 角色全流程工作动画演示（可随时暂停或拖动进度条）'
        : '已清空面板状态',
    );
  } catch (err) {
    showToast(err instanceof Error ? err.message : String(err), true);
  } finally {
    pendingMutations.delete(`demo:${action}`);
    render();
  }
}

async function updateFindingStatus(id: string, status: FindingStatus): Promise<void> {
  const key = `finding:${id}`;
  if (pendingMutations.has(key)) return;
  pendingMutations.add(key);
  render();
  try {
    const res = await callServerLimited<{ state?: PipelineState; verdict?: ReviewVerdict }>(
      'panel_set_finding_status',
      { id, status },
    );
    if (res.state) {
      applyState(res.state, res.verdict);
    }
  } catch (err) {
    showToast(err instanceof Error ? err.message : String(err), true);
  } finally {
    pendingMutations.delete(key);
    render();
  }
}

async function openSourceFile(filePath: string): Promise<void> {
  if (isBrowserCompanion) {
    const copied = await copyTextSafe(filePath);
    showToast(
      copied ? `已复制文件路径：${filePath}` : `本地文件路径：${filePath}`,
    );
    return;
  }
  const uri = toFileUri(filePath);
  if (!uri) {
    showToast(`非绝对路径，无法跳转文件视图：${filePath}`, true);
    return;
  }
  try {
    const result = await app.request(
      {
        method: 'com.google.antigravity/toggle-aux-pane',
        params: { tabType: 'fileView', uri },
      } as unknown as Parameters<typeof app.request>[0],
      ToggleAuxPaneResultSchema,
    );
    if (result?.isError) {
      showToast(`当前视图不支持打开文件页签，文件路径：${filePath}`, true);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    showToast(`跳转源码失败（${msg}），路径：${filePath}`, true);
  }
}

async function sendFixToChat(finding: ReviewFinding): Promise<void> {
  const loc = finding.filePath
    ? `${finding.filePath}${finding.lineStart ? `:${finding.lineStart}${finding.lineEnd ? `-${finding.lineEnd}` : ''}` : ''}`
    : '未指定文件';
  const prompt = [
    `请修复 Wukong Panel 中的评审项 ${finding.id} [${finding.severity}]：${finding.title}`,
    `位置：${loc}`,
    `详情：${finding.detail}`,
    `修完并验证后，请调用 wukong_panel_finding 将 ${finding.id} 更新为 fixed。`,
  ].join('\n');

  if (isBrowserCompanion) {
    const copied = await copyTextSafe(prompt);
    showToast(
      copied
        ? `已复制 ${finding.id} 修复指令，直接粘贴回 Codex / 终端对话即可`
        : `请手动复制修复项 ${finding.id}（浏览器未授予剪贴板权限）`,
      !copied,
    );
    return;
  }

  const caps = app.getHostCapabilities();
  if (!caps?.message) {
    showToast('当前视图不支持向对话发送消息', true);
    return;
  }

  try {
    const res = await app.sendMessage({
      role: 'user',
      content: [{ type: 'text', text: prompt }],
    });
    if (res?.isError) {
      showToast('宿主拒绝发送修复指令', true);
    } else {
      showToast(`已将 ${finding.id} 修复指令发送到当前对话`);
    }
  } catch (err) {
    showToast(err instanceof Error ? err.message : String(err), true);
  }
}

function openLightbox(entry: ScreenshotEntry, dataUrl: string): void {
  lastLightboxShotId = entry.id;
  lightboxItem = { entry, dataUrl };
  render();
  const closeBtn = document.getElementById('wp-lightbox-close');
  closeBtn?.focus();
}

function closeLightbox(): void {
  if (!lightboxItem) return;
  const restoreId = lastLightboxShotId;
  lightboxItem = null;
  lastLightboxShotId = null;
  render();
  if (restoreId) {
    const target = document.querySelector<HTMLElement>(`[data-shot-id="${CSS.escape(restoreId)}"]`);
    target?.focus();
  }
}

window.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && lightboxItem) {
    event.preventDefault();
    closeLightbox();
  }
});

function buildHeader(state: PipelineState): HTMLElement {
  const header = el('header', 'wp-header');

  const left = el('div', 'wp-title-group');
  left.append(createPixelHeaderAvatar(30));
  left.append(el('h1', 'wp-title', state.title));

  header.append(left, el('span', 'wp-badge wp-badge-tier wp-num', `T${state.tier}`));
  return header;
}

function buildTabs(state: PipelineState): HTMLElement {
  const nav = el('nav', 'wp-tabs');
  nav.setAttribute('role', 'tablist');

  const openFindings = state.findings.filter((f) => f.status === 'open').length;
  const items: Array<{ id: ActiveTab; icon: IconName; label: string; count?: number }> = [
    { id: 'pipeline', icon: 'pipeline', label: '流水线' },
    { id: 'screenshots', icon: 'screenshots', label: '截图证据', count: state.screenshots.length },
    { id: 'findings', icon: 'findings', label: '评审清单', count: openFindings },
  ];

  for (const item of items) {
    const btn = el(
      'button',
      activeTab === item.id ? 'wp-tab is-active' : 'wp-tab',
    );
    btn.type = 'button';
    btn.setAttribute('role', 'tab');
    btn.setAttribute('aria-selected', activeTab === item.id ? 'true' : 'false');
    btn.append(createIcon(item.icon, 14), document.createTextNode(item.label));
    if (item.count !== undefined) {
      btn.append(el('span', 'wp-tab-count wp-num', String(item.count)));
    }
    btn.onclick = () => {
      activeTab = item.id;
      render();
      if (activeTab === 'screenshots') {
        ensureVisibleScreenshotsLoaded();
      }
    };
    nav.append(btn);
  }
  return nav;
}

function buildStageTimelineRow(
  group: StageTimelineGroup,
  isExpanded: boolean,
  verdict: ReviewVerdict,
  onToggle: () => void,
): HTMLElement {
  const row = el('div', `wp-st-row status-${group.status}${isExpanded ? ' is-expanded' : ''}`);

  const rail = el('div', 'wp-st-rail');
  rail.append(el('span', `wp-st-dot status-${group.status}`), el('span', 'wp-st-line'));

  const body = el('div', 'wp-st-body');
  const canCollapse = group.status !== 'running' && group.status !== 'failed';
  const headBtn = el('button', 'wp-st-head');
  headBtn.type = 'button';
  headBtn.setAttribute('aria-expanded', isExpanded ? 'true' : 'false');
  if (!canCollapse && isExpanded) {
    headBtn.classList.add('is-pinned');
    headBtn.disabled = true;
  } else {
    headBtn.onclick = onToggle;
  }

  const headLeft = el('span', 'wp-st-head-left');
  headLeft.append(
    el('span', 'wp-st-title', group.label),
    el('span', `wp-st-pill status-${group.status}`, group.statusText),
  );
  if (group.stageId === 'review' && verdict.code !== 'mergeable') {
    headLeft.append(
      el(
        'span',
        verdict.code === 'block' ? 'wp-badge wp-sev-P0' : 'wp-badge wp-sev-P1',
        `P0:${verdict.p0} P1:${verdict.p1}`,
      ),
    );
  }

  const timeText = formatTime(group.latestAt);
  const headRight = el('span', 'wp-st-head-right wp-num');
  if (isExpanded) {
    headRight.textContent = canCollapse && timeText
      ? `收起 ▴ · ${timeText}`
      : canCollapse
        ? '收起 ▴'
        : timeText;
  } else {
    const countLabel = group.entries.length > 0 ? `${group.entries.length} 条明细 ▾` : '展开 ▾';
    headRight.textContent = timeText ? `${countLabel} · ${timeText}` : countLabel;
  }

  headBtn.append(headLeft, headRight);
  body.append(headBtn);

  if (isExpanded) {
    const card = el('div', `wp-st-card status-${group.status}`);
    const role = group.primaryAgent?.role ?? 'coordinator';
    card.append(createPixelRoleAvatar(role, 34));

    const textCol = el('div', 'wp-st-card-text');
    const titleEl = el('div', 'wp-st-card-title');
    if (group.primaryAgent) {
      const roleTitle = group.primaryAgent.task?.trim() || PIXEL_ROLE_PALETTE[role]?.label || '分身';
      titleEl.append(
        el('span', 'wp-st-actor-code', group.primaryAgent.name),
        document.createTextNode(` · ${roleTitle}`),
      );
    } else {
      titleEl.textContent = `${group.label} · ${group.statusText}`;
    }
    textCol.append(titleEl, el('div', 'wp-st-card-desc', group.headline));
    card.append(textCol);
    body.append(card);

    if (group.entries.length > 1) {
      const details = el('div', 'wp-st-details');
      for (const entry of group.entries.slice(1)) {
        const item = el('div', 'wp-st-detail-row');
        const msg = el('span', 'wp-st-detail-msg');
        if (entry.actor) {
          msg.append(el('span', 'wp-st-actor', `${entry.actor}: `));
        }
        msg.append(document.createTextNode(entry.text));
        item.append(msg, el('span', 'wp-st-detail-time wp-num', formatTime(entry.at)));
        details.append(item);
      }
      body.append(details);
    }
  } else {
    const summary = el('div', 'wp-st-summary');
    if (group.primaryAgent) {
      summary.append(el('span', 'wp-st-actor', `${group.primaryAgent.name}: `));
    }
    summary.append(document.createTextNode(group.headline));
    body.append(summary);
  }

  row.append(rail, body);
  return row;
}

function buildPipelineTab(state: PipelineState, verdict: ReviewVerdict): HTMLElement {
  const wrap = el('section', 'wp-stack');
  const total = state.events.length;

  // 1. Persistent Swarm-style timeline bar (stays mounted during scrub/replay to preserve pointer drag & keyboard focus)
  const transport = el('div', 'wp-transport');
  const controls = el('div', 'wp-transport-controls');

  const startBtn = iconButton('skip-back', '', 'wp-btn-icon', () => {
    stopReplay();
    scrubCount = 0;
    syncInPlace();
  });
  startBtn.title = '回到起点';

  const prevBtn = iconButton('chevron-left', '', 'wp-btn-icon', () => {
    stopReplay();
    const cur = scrubCount === null ? total : scrubCount;
    scrubCount = Math.max(0, cur - 1);
    syncInPlace();
  });
  prevBtn.title = '上一步';

  const playBtn = iconButton('play', '', 'wp-btn-icon', () => {
    if (replayTimer !== null) {
      stopReplay();
      syncInPlace();
    } else {
      startReplay(total);
    }
  });

  const nextBtn = iconButton('chevron-right', '', 'wp-btn-icon', () => {
    stopReplay();
    const cur = scrubCount === null ? total : scrubCount;
    const next = Math.min(total, cur + 1);
    scrubCount = next >= total ? null : next;
    syncInPlace();
  });
  nextBtn.title = '下一步';

  controls.append(startBtn, prevBtn, playBtn, nextBtn);
  transport.append(controls);

  const slider = el('input', 'wp-range');
  slider.type = 'range';
  slider.min = '0';
  slider.max = String(Math.max(1, total));
  slider.disabled = total === 0;
  slider.setAttribute('aria-label', '时间线回放滑块');
  slider.oninput = () => {
    stopReplay();
    const val = Number.parseInt(slider.value, 10);
    scrubCount = val >= total ? null : val;
    syncInPlace();
  };
  transport.append(slider);

  const seqLabel = el('span', 'wp-event-seq wp-num');
  transport.append(seqLabel);

  const speedBtn = el('button', 'wp-btn wp-btn-sm wp-num', `${replaySpeed}x`);
  speedBtn.type = 'button';
  speedBtn.title = '切换回放倍速';
  speedBtn.disabled = total === 0;
  speedBtn.onclick = () => {
    replaySpeed = replaySpeed === 1 ? 2 : 1;
    if (replayTimer !== null && currentState) {
      startReplay(currentState.events.length);
    } else {
      syncInPlace();
    }
  };
  transport.append(speedBtn);

  const liveBtn = el('button', 'wp-btn wp-btn-sm', 'Live');
  liveBtn.type = 'button';
  liveBtn.onclick = () => {
    stopReplay();
    scrubCount = null;
    syncInPlace();
  };
  transport.append(liveBtn);
  wrap.append(transport);

  const bodyHost = el('div', 'wp-stack');
  wrap.append(bodyHost);

  const syncInPlace = (): void => {
    const snapshot = reconstructPipelineAtScrub(state, scrubCount);
    const { agents: unifiedAgents, isSyntheticSingle } = deriveUnifiedAgents(state, snapshot);
    const visibleCount = snapshot.visibleEvents.length;

    startBtn.disabled = total === 0 || visibleCount === 0;
    prevBtn.disabled = total === 0 || visibleCount <= 0;
    playBtn.disabled = total === 0;
    playBtn.title = replayTimer !== null ? '暂停回放' : '播放回放';
    playBtn.replaceChildren(createIcon(replayTimer !== null ? 'pause' : 'play', 13));
    nextBtn.disabled = total === 0 || visibleCount >= total;
    if (document.activeElement !== slider) {
      slider.value = String(total === 0 ? 0 : visibleCount);
    }
    seqLabel.textContent = `${visibleCount}/${total}`;
    speedBtn.textContent = `${replaySpeed}x`;
    liveBtn.disabled = !snapshot.isReplay;

    // 2. Compact 6-Stage Progress Ribbon
    const ribbon = el('div', 'wp-stage-ribbon');
    ribbon.setAttribute('aria-label', '流水线阶段进度');
    snapshot.stages.forEach((stage, idx) => {
      if (idx > 0) {
        const prevDone = snapshot.stages[idx - 1].status === 'done';
        ribbon.append(el('span', prevDone ? 'wp-stage-sep is-done' : 'wp-stage-sep'));
      }
      const isSelected = selection?.kind === 'stage' && selection.id === stage.id;
      const chip = el(
        'button',
        `wp-stage-chip status-${stage.status}${isSelected ? ' is-selected' : ''}`,
      );
      chip.type = 'button';
      if (stage.status === 'done') {
        chip.append(createIcon('check', 11));
      } else if (stage.status === 'failed') {
        chip.append(createIcon('alert', 11));
      }
      chip.append(document.createTextNode(stage.label.split(' ')[0]));
      chip.onclick = () => {
        selection = { kind: 'stage', id: stage.id };
        expandedStageOverrides.set(stage.id, true);
        syncInPlace();
      };
      ribbon.append(chip);
    });

    // 3. Single Unified 16-bit Pixel Cloud-Squad Canvas
    const activeAgentId =
      selection?.kind === 'agent' && unifiedAgents.some((a) => a.id === selection!.id)
        ? selection.id
        : (snapshot.recentAgentId && unifiedAgents.some((a) => a.id === snapshot.recentAgentId)
            ? snapshot.recentAgentId
            : (unifiedAgents.find((a) => a.status === 'blocked' || a.status === 'working')?.id ??
              unifiedAgents[0]?.id ??
              null));

    const canvas = buildPixelCloudFormationCanvas({
      agents: unifiedAgents,
      isSyntheticSingle,
      selectedAgentId: activeAgentId,
      recentAgentId: snapshot.recentAgentId,
      onSelectAgent: (id) => {
        selection = { kind: 'agent', id };
        expandedStageOverrides.clear();
        syncInPlace();
      },
    });

    // 4. Collapsible Stage Timeline Stepper
    const inspector = el('div', 'wp-stage-timeline');
    const groups = buildStageTimelineGroups(
      snapshot.stages,
      unifiedAgents,
      snapshot.visibleEvents,
    );

    if (groups.length === 0) {
      inspector.append(
        el(
          'div',
          'wp-shot-placeholder',
          total === 0
            ? '暂无事件，调用 wukong_panel_stage / wukong_panel_agent 同步进度。'
            : '已回退到流水线起点。',
        ),
      );
    } else {
      const hasRunningOrFailed = groups.some(
        (g) => g.status === 'running' || g.status === 'failed',
      );
      const groupMatchesSelection = (g: StageTimelineGroup): boolean => {
        if (!selection) return false;
        if (selection.kind === 'stage') return g.stageId === selection.id;
        return (
          g.primaryAgent?.id === selection.id ||
          g.entries.some((e) => e.actorId === selection!.id)
        );
      };
      const hasMatchedSelection = groups.some(groupMatchesSelection);
      groups.forEach((group, idx) => {
        const override = expandedStageOverrides.get(group.stageId);
        const defaultExpanded =
          group.status === 'running' ||
          group.status === 'failed' ||
          groupMatchesSelection(group) ||
          (!hasRunningOrFailed && !hasMatchedSelection && idx === 0);
        const isExpanded =
          group.status === 'running' || group.status === 'failed'
            ? true
            : (override ?? defaultExpanded);

        inspector.append(
          buildStageTimelineRow(group, isExpanded, verdict, () => {
            expandedStageOverrides.set(group.stageId, !isExpanded);
            syncInPlace();
          }),
        );
      });
    }

    bodyHost.replaceChildren(ribbon, canvas, inspector);
  };

  activePipelineSync = syncInPlace;
  syncInPlace();
  return wrap;
}

function buildShotFrame(entry: ScreenshotEntry): HTMLElement {
  const frame = el('div', 'wp-shot-frame');
  const cached = screenshotCache.get(entry.id);
  if (!cached || cached.status === 'loading') {
    frame.append(el('div', 'wp-shot-placeholder', '正在加载截图…'));
    return frame;
  }
  if (cached.status === 'error' || !cached.dataUrl) {
    frame.append(el('div', 'wp-shot-error', cached.error ?? '截图文件不可用'));
    return frame;
  }
  const img = el('img', 'wp-shot-img');
  img.src = cached.dataUrl;
  img.alt = entry.title;
  img.tabIndex = 0;
  img.dataset.shotId = entry.id;
  img.onclick = () => openLightbox(entry, cached.dataUrl!);
  img.onkeydown = (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      openLightbox(entry, cached.dataUrl!);
    }
  };
  frame.append(img);
  return frame;
}

function buildComparisonCard(
  groupName: string,
  before: ScreenshotEntry,
  after: ScreenshotEntry,
): HTMLElement {
  const card = el('article', 'wp-shot-panel');
  const mode = compareModeByGroup.get(groupName) ?? 'split';
  const splitPct = splitPercentByGroup.get(groupName) ?? 50;

  const head = el('div', 'wp-shot-head');
  const titleWrap = el('div');
  titleWrap.append(
    el('div', 'wp-shot-title', `对比组：${groupName}`),
    el('div', 'wp-shot-caption', `${before.title}  vs  ${after.title}`),
  );

  const toggleGroup = el('div', 'wp-segmented');
  const splitBtn = el('button', mode === 'split' ? 'wp-seg-btn is-active' : 'wp-seg-btn');
  splitBtn.type = 'button';
  splitBtn.append(createIcon('split', 12), document.createTextNode('滑块'));
  splitBtn.onclick = () => {
    compareModeByGroup.set(groupName, 'split');
    render();
  };
  const sideBtn = el('button', mode === 'side' ? 'wp-seg-btn is-active' : 'wp-seg-btn');
  sideBtn.type = 'button';
  sideBtn.append(createIcon('columns', 12), document.createTextNode('并排'));
  sideBtn.onclick = () => {
    compareModeByGroup.set(groupName, 'side');
    render();
  };
  toggleGroup.append(splitBtn, sideBtn);
  head.append(titleWrap, toggleGroup);
  card.append(head);

  const beforeCached = screenshotCache.get(before.id);
  const afterCached = screenshotCache.get(after.id);

  if (
    mode === 'split' &&
    beforeCached?.status === 'ready' &&
    afterCached?.status === 'ready' &&
    beforeCached.dataUrl &&
    afterCached.dataUrl
  ) {
    const stage = el('div', 'wp-darkroom');
    const beforeImg = el('img', 'wp-darkroom-layer');
    beforeImg.src = beforeCached.dataUrl;
    beforeImg.alt = before.title;

    const afterWrap = el('div', 'wp-darkroom-after-wrap');
    afterWrap.style.clipPath = `inset(0 0 0 ${splitPct}%)`;
    const afterImg = el('img', 'wp-darkroom-layer');
    afterImg.src = afterCached.dataUrl;
    afterImg.alt = after.title;
    afterWrap.append(afterImg);

    const divider = el('div', 'wp-darkroom-divider');
    divider.style.left = `${splitPct}%`;

    const knob = el('div', 'wp-darkroom-knob');
    knob.style.left = `${splitPct}%`;
    knob.append(createIcon('grip', 14));

    const range = el('input', 'wp-range');
    range.type = 'range';
    range.min = '0';
    range.max = '100';
    range.value = String(splitPct);
    range.setAttribute('aria-label', `${groupName} 对比滑块`);

    const applyPct = (pct: number) => {
      const clamped = Math.max(0, Math.min(100, Math.round(pct)));
      splitPercentByGroup.set(groupName, clamped);
      afterWrap.style.clipPath = `inset(0 0 0 ${clamped}%)`;
      divider.style.left = `${clamped}%`;
      knob.style.left = `${clamped}%`;
      range.value = String(clamped);
    };

    const updateFromPointer = (clientX: number) => {
      const rect = stage.getBoundingClientRect();
      if (rect.width <= 0) return;
      applyPct(((clientX - rect.left) / rect.width) * 100);
    };

    let dragging = false;
    stage.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      dragging = true;
      stage.setPointerCapture(e.pointerId);
      updateFromPointer(e.clientX);
    });
    stage.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      updateFromPointer(e.clientX);
    });
    stage.addEventListener('pointerup', (e) => {
      dragging = false;
      if (stage.hasPointerCapture(e.pointerId)) {
        stage.releasePointerCapture(e.pointerId);
      }
    });
    stage.addEventListener('pointercancel', () => {
      dragging = false;
    });

    stage.append(
      beforeImg,
      afterWrap,
      divider,
      knob,
      el('span', 'wp-darkroom-tag is-left', 'Before'),
      el('span', 'wp-darkroom-tag is-right', 'After'),
    );

    const sliderRow = el('div', 'wp-slider-row');
    range.oninput = () => applyPct(Number.parseInt(range.value, 10));
    sliderRow.append(el('span', undefined, 'Before'), range, el('span', undefined, 'After'));
    card.append(stage, sliderRow);
  } else {
    const sideGrid = el('div', 'wp-compare-side');
    for (const [label, item] of [
      ['Before', before],
      ['After', after],
    ] as const) {
      const col = el('div', 'wp-stack');
      col.append(el('span', 'wp-badge', `${label} · ${item.id}`), buildShotFrame(item));
      sideGrid.append(col);
    }
    card.append(sideGrid);
  }

  return card;
}

function buildScreenshotsTab(state: PipelineState): HTMLElement {
  if (state.screenshots.length === 0) {
    const empty = el('div', 'wp-empty');
    empty.append(el('div', undefined, '还没有截图证据。可调用 wukong_panel_screenshot 登记，或载入演示数据预览暗房对比。'));
    const actions = el('div', 'wp-empty-actions');
    actions.append(
      iconButton('sparkle', '载入演示数据', 'wp-btn wp-btn-gold', () => void runDemoAction('load')),
    );
    empty.append(actions);
    return empty;
  }

  const stack = el('section', 'wp-stack');
  const pairedIds = new Set<string>();
  const byGroup = new Map<string, ScreenshotEntry[]>();

  for (const shot of state.screenshots) {
    if (shot.group) {
      const arr = byGroup.get(shot.group) ?? [];
      arr.push(shot);
      byGroup.set(shot.group, arr);
    }
  }

  for (const [groupName, items] of byGroup) {
    const before = items.find((i) => i.role === 'before');
    const after = items.find((i) => i.role === 'after');
    if (before && after) {
      pairedIds.add(before.id);
      pairedIds.add(after.id);
      stack.append(buildComparisonCard(groupName, before, after));
    }
  }

  const standalone = state.screenshots.filter((s) => !pairedIds.has(s.id));
  if (standalone.length > 0) {
    const grid = el('div', 'wp-shot-grid');
    for (const entry of standalone) {
      const card = el('article', 'wp-shot-panel');
      const head = el('div', 'wp-shot-head');
      head.append(
        el('div', 'wp-shot-title', `${entry.id} · ${entry.title}`),
        el('span', 'wp-badge', `${entry.stageId} / ${entry.role ?? 'evidence'}`),
      );
      card.append(head);
      if (entry.caption) {
        card.append(el('div', 'wp-shot-caption', entry.caption));
      }
      card.append(buildShotFrame(entry));
      grid.append(card);
    }
    stack.append(grid);
  }

  return stack;
}

function buildFindingsTab(state: PipelineState, verdict: ReviewVerdict): HTMLElement {
  const wrap = el('section', 'wp-stack');

  const verdictClass =
    verdict.code === 'block'
      ? 'wp-verdict-seal is-block'
      : verdict.code === 'fix_before_merge'
        ? 'wp-verdict-seal is-fix'
        : 'wp-verdict-seal is-mergeable';
  const verdictSeal = el('div', verdictClass);
  const verdictTitle = el('span', 'wp-verdict-title');
  verdictTitle.append(
    createIcon(verdict.code === 'mergeable' ? 'check' : 'alert', 15),
    document.createTextNode(`评审结论：${verdict.label}`),
  );
  verdictSeal.append(
    verdictTitle,
    el(
      'span',
      'wp-badge wp-num',
      `未解决 P0: ${verdict.p0} · P1: ${verdict.p1} · P2: ${verdict.p2}`,
    ),
  );
  wrap.append(verdictSeal);

  const filterRow = el('div', 'wp-filter-row');
  const sevGroup = el('div', 'wp-segmented');
  for (const sev of ['ALL', 'P0', 'P1', 'P2'] as const) {
    const btn = el(
      'button',
      severityFilter === sev ? 'wp-seg-btn is-active' : 'wp-seg-btn',
      sev === 'ALL' ? '全部级别' : sev,
    );
    btn.type = 'button';
    btn.onclick = () => {
      severityFilter = sev;
      render();
    };
    sevGroup.append(btn);
  }

  const statusGroup = el('div', 'wp-segmented');
  for (const [val, label] of [
    ['open', '仅未解决'],
    ['all', '全部状态'],
  ] as const) {
    const btn = el('button', statusFilter === val ? 'wp-seg-btn is-active' : 'wp-seg-btn', label);
    btn.type = 'button';
    btn.onclick = () => {
      statusFilter = val;
      render();
    };
    statusGroup.append(btn);
  }

  filterRow.append(sevGroup, statusGroup);
  wrap.append(filterRow);

  const filtered = state.findings.filter((f) => {
    if (severityFilter !== 'ALL' && f.severity !== severityFilter) return false;
    if (statusFilter === 'open' && f.status !== 'open') return false;
    return true;
  });

  if (filtered.length === 0) {
    const empty = el(
      'div',
      'wp-empty',
      state.findings.length === 0
        ? '暂无评审项。可调用 wukong_panel_finding 写入。'
        : '当前筛选条件下没有匹配的评审项。',
    );
    wrap.append(empty);
    return wrap;
  }

  const canMessage = isBrowserCompanion || Boolean(app.getHostCapabilities()?.message);
  const list = el('div', 'wp-triage-list');
  for (const item of filtered) {
    const row = el(
      'article',
      item.status === 'open' ? 'wp-triage-row' : 'wp-triage-row is-resolved',
    );

    const head = el('div', 'wp-finding-head');
    head.append(
      el('span', `wp-sev wp-sev-${item.severity}`, item.severity),
      el('span', 'wp-badge wp-num', `${item.id} · ${findingStatusLabel(item.status)}`),
      el('span', 'wp-finding-title', item.title),
    );
    row.append(head);
    row.append(el('p', 'wp-finding-detail', item.detail));

    if (item.filePath) {
      const lineSuffix = item.lineStart
        ? `:${item.lineStart}${item.lineEnd ? `-${item.lineEnd}` : ''}`
        : '';
      const fileChip = el('button', 'wp-file-chip');
      fileChip.type = 'button';
      fileChip.title = isBrowserCompanion ? '复制文件路径' : '在侧边栏打开源码';
      fileChip.append(
        createIcon('external-file', 12),
        document.createTextNode(`${item.filePath}${lineSuffix}`),
      );
      fileChip.onclick = () => void openSourceFile(item.filePath!);
      row.append(fileChip);
    }

    const actions = el('div', 'wp-finding-actions');
    const busy = pendingMutations.has(`finding:${item.id}`);

    if (canMessage) {
      actions.append(
        iconButton(
          'send',
          isBrowserCompanion ? '复制修复指令' : '发回修复',
          'wp-btn wp-btn-sm wp-btn-coral',
          () => void sendFixToChat(item),
        ),
      );
    }

    if (item.status !== 'fixed') {
      actions.append(
        iconButton(
          'check',
          '标记已修',
          'wp-btn wp-btn-sm',
          () => void updateFindingStatus(item.id, 'fixed'),
          busy,
        ),
      );
    }

    if (item.status !== 'wontfix') {
      actions.append(
        iconButton(
          'x',
          '忽略',
          'wp-btn wp-btn-sm',
          () => void updateFindingStatus(item.id, 'wontfix'),
          busy,
        ),
      );
    }

    if (item.status !== 'open') {
      actions.append(
        iconButton(
          'sparkle',
          '重开',
          'wp-btn wp-btn-sm',
          () => void updateFindingStatus(item.id, 'open'),
          busy,
        ),
      );
    }

    row.append(actions);
    list.append(row);
  }
  wrap.append(list);

  return wrap;
}

function buildLightbox(): HTMLElement | null {
  if (!lightboxItem) return null;
  const overlay = el('div', 'wp-lightbox');
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.onclick = (e) => {
    if (e.target === overlay) closeLightbox();
  };

  const inner = el('div', 'wp-lightbox-inner');
  const bar = el('div', 'wp-lightbox-bar');
  bar.append(el('strong', undefined, `${lightboxItem.entry.id} · ${lightboxItem.entry.title}`));

  const closeBtn = iconButton('x', '关闭 (ESC)', 'wp-btn wp-btn-sm', () => closeLightbox());
  closeBtn.id = 'wp-lightbox-close';
  bar.append(closeBtn);

  const img = el('img', 'wp-lightbox-img');
  img.src = lightboxItem.dataUrl;
  img.alt = lightboxItem.entry.title;

  inner.append(bar, img);
  if (lightboxItem.entry.caption) {
    inner.append(el('div', 'wp-shot-caption', lightboxItem.entry.caption));
  }
  overlay.append(inner);
  return overlay;
}

function render(): void {
  const root = document.getElementById('app');
  if (!root) return;
  activePipelineSync = null;

  const fragment = document.createDocumentFragment();
  if (!currentState) {
    fragment.append(el('div', 'wp-empty', '正在同步 Wukong Panel 状态…'));
  } else {
    const verdict = currentVerdict ?? computeReviewVerdict(currentState.findings);
    fragment.append(buildHeader(currentState));

    if (toast) {
      const toastEl = el('div', toast.isError ? 'wp-toast is-error' : 'wp-toast');
      toastEl.append(el('span', undefined, toast.message));
      toastEl.append(
        iconButton('x', '', 'wp-btn-icon', () => {
          toast = null;
          render();
        }),
      );
      fragment.append(toastEl);
    }

    fragment.append(buildTabs(currentState));

    if (activeTab === 'pipeline') {
      fragment.append(buildPipelineTab(currentState, verdict));
    } else if (activeTab === 'screenshots') {
      fragment.append(buildScreenshotsTab(currentState));
    } else {
      fragment.append(buildFindingsTab(currentState, verdict));
    }
  }

  const box = buildLightbox();
  if (box) fragment.append(box);

  root.replaceChildren(fragment);
}

function applyThemeAndVars(
  theme?: 'light' | 'dark',
  variables?: Parameters<typeof applyHostStyleVariables>[0],
): void {
  if (theme) {
    applyDocumentTheme(theme);
    document.documentElement.dataset.theme = theme;
  }
  if (variables) {
    applyHostStyleVariables(variables);
  }
}

function applyHostContext(): void {
  const ctx = app.getHostContext();
  applyThemeAndVars(ctx?.theme, ctx?.styles?.variables);
}

async function bootstrapBrowserCompanion(): Promise<void> {
  const mq = window.matchMedia?.('(prefers-color-scheme: dark)');
  const syncTheme = () => {
    const theme = mq?.matches ? 'dark' : 'light';
    applyThemeAndVars(theme);
  };
  syncTheme();
  mq?.addEventListener?.('change', syncTheme);

  window.addEventListener('message', (event) => {
    const data = event.data as { type?: unknown; theme?: unknown } | null;
    if (
      data &&
      typeof data === 'object' &&
      data.type === 'theme-change' &&
      (data.theme === 'light' || data.theme === 'dark')
    ) {
      applyThemeAndVars(data.theme);
    }
  });

  await pollStateOnce();

  if (typeof EventSource !== 'undefined') {
    const es = new EventSource('/api/events');
    companionEventSource = es;
    es.addEventListener('state', (ev) => {
      try {
        const payload = JSON.parse((ev as MessageEvent).data) as {
          state?: PipelineState;
          verdict?: ReviewVerdict;
        };
        if (payload.state && (!currentState || payload.state.version > currentState.version)) {
          applyState(payload.state, payload.verdict);
        }
      } catch {
        // ignore malformed SSE frame
      }
    });
    window.addEventListener('beforeunload', () => {
      es.close();
      companionEventSource = null;
    });
  }

  window.setInterval(() => {
    if (!companionEventSource || companionEventSource.readyState !== EventSource.OPEN) {
      void pollStateOnce();
    }
  }, POLL_INTERVAL_MS);
}

async function bootstrap(): Promise<void> {
  if (isBrowserCompanion) {
    await bootstrapBrowserCompanion();
    return;
  }

  // Register handlers BEFORE connect() so initial tool input/result are never missed.
  app.ontoolinput = () => {
    render();
  };
  app.ontoolresult = (result) => {
    extractStateFromToolResult(result.structuredContent as Record<string, unknown> | undefined);
  };
  app.ontoolcancelled = (params) => {
    if (params.reason) {
      showToast(`工具调用已取消：${params.reason}`, true);
    }
  };
  app.onhostcontextchanged = (ctx) => {
    applyThemeAndVars(ctx.theme, ctx.styles?.variables);
  };

  await app.connect();
  applyHostContext();
  await pollStateOnce();
  window.setInterval(() => {
    void pollStateOnce();
  }, POLL_INTERVAL_MS);
}

bootstrap().catch((err) => {
  console.error('[wukong-panel] failed to connect:', err);
  const root = document.getElementById('app');
  if (root) {
    const errBox = el('div', 'wp-empty', `MCP App 初始化失败：${err instanceof Error ? err.message : String(err)}`);
    root.replaceChildren(errBox);
  }
});
