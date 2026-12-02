import {
  STAGE_LABELS,
  STAGE_ORDER,
  type AgentEntry,
  type AgentRole,
  type AgentStatus,
  type PipelineState,
  type ScreenshotEntry,
  type StageId,
  type StageNode,
  type StageStatus,
  type TimelineEvent,
} from '../types.js';

export interface ScreenshotCacheItem {
  fingerprint: string;
  status: 'loading' | 'ready' | 'error';
  dataUrl?: string;
  error?: string;
  errorAtVersion?: number;
}

/**
 * Convert a local filesystem path (Windows drive, Windows UNC, or POSIX) into a valid file:// URI.
 * Encodes each path segment with encodeURIComponent so spaces, '#', '?', and '%' are never truncated.
 */
export function toFileUri(filePath: string): string | null {
  const trimmed = filePath.trim();
  if (!trimmed) return null;
  if (/^file:\/\//i.test(trimmed)) return trimmed;

  const normalized = trimmed.replace(/\\/g, '/');

  // Windows UNC: //server/share/path...
  const uncMatch = /^\/\/([^/]+)\/(.+)$/.exec(normalized);
  if (uncMatch) {
    const host = encodeURIComponent(uncMatch[1]);
    const rest = uncMatch[2]
      .split('/')
      .map((seg) => encodeURIComponent(seg))
      .join('/');
    return `file://${host}/${rest}`;
  }

  // Windows drive letter: C:/path...
  const driveMatch = /^([a-zA-Z]:)\/(.*)$/.exec(normalized);
  if (driveMatch) {
    const drive = driveMatch[1];
    const rest = driveMatch[2]
      .split('/')
      .map((seg) => encodeURIComponent(seg))
      .join('/');
    return `file:///${drive}/${rest}`;
  }

  // POSIX absolute path: /path... (excluding // UNC already handled)
  const posixMatch = /^\/(?!\/)(.*)$/.exec(normalized);
  if (posixMatch) {
    const rest = posixMatch[1]
      .split('/')
      .map((seg) => encodeURIComponent(seg))
      .join('/');
    return `file:///${rest}`;
  }

  return null;
}

/**
 * Guard against out-of-order polling responses rolling back newer UI state.
 */
export function shouldApplyStateVersion(
  currentVersion: number | undefined,
  nextVersion: number,
): boolean {
  if (currentVersion === undefined) return true;
  return nextVersion >= currentVersion;
}

export function screenshotFingerprint(runId: string, entry: ScreenshotEntry): string {
  return `${runId}|${entry.filePath}|${entry.mimeType}`;
}

/**
 * Fingerprint-aware screenshot cache with invalidation on run switch, entry update, and retry on version bump.
 */
export class ScreenshotCache {
  private readonly items = new Map<string, ScreenshotCacheItem>();
  private lastRunId: string | null = null;

  clear(): void {
    this.items.clear();
  }

  get(id: string): ScreenshotCacheItem | undefined {
    return this.items.get(id);
  }

  syncWithState(state: PipelineState): void {
    if (this.lastRunId !== null && this.lastRunId !== state.runId) {
      this.items.clear();
    }
    this.lastRunId = state.runId;

    const activeIds = new Set<string>();
    for (const entry of state.screenshots) {
      activeIds.add(entry.id);
      const existing = this.items.get(entry.id);
      const fp = screenshotFingerprint(state.runId, entry);
      if (!existing) continue;
      if (existing.fingerprint !== fp) {
        this.items.delete(entry.id);
      } else if (
        existing.status === 'error' &&
        existing.errorAtVersion !== undefined &&
        state.version > existing.errorAtVersion
      ) {
        // Allow retry when pipeline state advances after a transient error.
        this.items.delete(entry.id);
      }
    }

    for (const cachedId of [...this.items.keys()]) {
      if (!activeIds.has(cachedId)) {
        this.items.delete(cachedId);
      }
    }
  }

  needsLoad(state: PipelineState, entry: ScreenshotEntry): boolean {
    const existing = this.items.get(entry.id);
    if (!existing) return true;
    const fp = screenshotFingerprint(state.runId, entry);
    if (existing.fingerprint !== fp) return true;
    if (
      existing.status === 'error' &&
      existing.errorAtVersion !== undefined &&
      state.version > existing.errorAtVersion
    ) {
      return true;
    }
    return false;
  }

  markLoading(state: PipelineState, entry: ScreenshotEntry): string {
    const fp = screenshotFingerprint(state.runId, entry);
    this.items.set(entry.id, { fingerprint: fp, status: 'loading' });
    return fp;
  }

  markReady(id: string, fingerprint: string, dataUrl: string): boolean {
    const current = this.items.get(id);
    if (!current || current.fingerprint !== fingerprint) return false;
    this.items.set(id, { fingerprint, status: 'ready', dataUrl });
    return true;
  }

  markError(id: string, fingerprint: string, error: string, stateVersion: number): boolean {
    const current = this.items.get(id);
    if (!current || current.fingerprint !== fingerprint) return false;
    this.items.set(id, {
      fingerprint,
      status: 'error',
      error,
      errorAtVersion: stateVersion,
    });
    return true;
  }

  dropIfMatching(id: string, fingerprint: string): void {
    const current = this.items.get(id);
    if (current && current.fingerprint === fingerprint) {
      this.items.delete(id);
    }
  }
}

/**
 * Strict async semaphore using while-loop re-checking so synchronous microtask re-entrancy
 * can never exceed maxInFlight.
 */
export class ConcurrencyLimiter {
  private inFlight = 0;
  private readonly waiters: Array<() => void> = [];

  constructor(readonly maxInFlight: number) {
    if (maxInFlight < 1) {
      throw new Error('maxInFlight must be >= 1');
    }
  }

  async run<T>(task: () => Promise<T>): Promise<T> {
    while (this.inFlight >= this.maxInFlight) {
      await new Promise<void>((resolve) => this.waiters.push(resolve));
    }
    this.inFlight += 1;
    try {
      return await task();
    } finally {
      this.inFlight -= 1;
      const next = this.waiters.shift();
      if (next) next();
    }
  }
}

export interface ScrubSnapshot {
  stages: StageNode[];
  agents: AgentEntry[];
  activeStageId: StageId;
  recentAgentId?: string;
  visibleEvents: TimelineEvent[];
  isReplay: boolean;
}

const STAGE_EVENT_RE = /^\[([a-z]+)\]\s+(pending|running|done|failed|skipped):\s*(.*)$/s;
const AGENT_EVENT_RE = /^@([^\s]+)\s+\[(working|waiting|done|blocked)\]:\s*(.*)$/s;
const AGENT_REMOVE_RE = /^收回分身\s+@([^\s]+)/;

/**
 * Reconstruct historical stage statuses, active Wukong clones, and recent active agent
 * when scrubbing or playing back the timeline animation.
 */
export function reconstructPipelineAtScrub(
  state: PipelineState,
  scrubCount: number | null,
): ScrubSnapshot {
  const total = state.events.length;
  if (scrubCount === null || scrubCount >= total) {
    const runningOrFailed = state.stages.find(
      (s) => s.status === 'running' || s.status === 'failed',
    );
    let activeStageId: StageId = 'spec';
    if (runningOrFailed) {
      activeStageId = runningOrFailed.id;
    } else {
      for (let i = state.stages.length - 1; i >= 0; i -= 1) {
        if (state.stages[i].status === 'done') {
          activeStageId = state.stages[i].id;
          break;
        }
      }
    }
    return {
      stages: state.stages,
      agents: state.agents,
      activeStageId,
      visibleEvents: state.events,
      isReplay: false,
    };
  }

  const clamped = Math.max(0, scrubCount);
  const visibleEvents = state.events.slice(0, clamped);
  const stages: StageNode[] = STAGE_ORDER.map((id) => ({
    id,
    label: STAGE_LABELS[id],
    status: 'pending',
  }));
  const stageMap = new Map<StageId, StageNode>(stages.map((s) => [s.id, s]));

  const knownAgents = new Map<string, AgentEntry>();
  for (const a of state.agents) {
    knownAgents.set(a.id, a);
    if (!knownAgents.has(a.name)) {
      knownAgents.set(a.name, a);
    }
  }
  const replayAgents = new Map<string, AgentEntry>();

  let activeStageId: StageId = 'spec';
  let recentAgentId: string | undefined;

  for (const ev of visibleEvents) {
    if (ev.kind === 'stage') {
      const m = STAGE_EVENT_RE.exec(ev.message);
      if (m) {
        const target = stageMap.get(m[1] as StageId);
        if (target) {
          target.status = m[2] as StageStatus;
          target.summary = m[3];
          target.updatedAt = ev.at;
        }
      }
    } else if (ev.kind === 'agent') {
      const rm = AGENT_REMOVE_RE.exec(ev.message);
      if (rm) {
        replayAgents.delete(rm[1]);
      } else {
        const am = AGENT_EVENT_RE.exec(ev.message);
        if (am) {
          const agentKey = am[1];
          const status = am[2] as AgentStatus;
          const msg = am[3];
          const template = knownAgents.get(agentKey);
          const id = template?.id ?? agentKey;
          replayAgents.set(id, {
            id,
            name: template?.name ?? agentKey,
            role: template?.role ?? STAGE_TO_ROLE[ev.stageId] ?? 'author',
            group: template?.group ?? STAGE_LABELS[ev.stageId],
            status,
            task: template?.task ?? msg,
            lastMessage: msg,
            updatedAt: ev.at,
          });
          recentAgentId = id;
          // Reflect stage running/failed live when a clone starts working, hits blocked, or resumes
          const st = stageMap.get(ev.stageId);
          if (st) {
            if (status === 'blocked' && (st.status === 'pending' || st.status === 'running')) {
              st.status = 'failed';
              st.summary = msg;
              st.updatedAt = ev.at;
            } else if (status === 'working' && st.status !== 'running') {
              st.status = 'running';
              st.summary = msg;
              st.updatedAt = ev.at;
            }
          }
        }
      }
    }
    activeStageId = ev.stageId;
  }

  return {
    stages,
    agents: [...replayAgents.values()],
    activeStageId,
    recentAgentId,
    visibleEvents,
    isReplay: true,
  };
}

const STAGE_TO_ROLE: Record<StageId, AgentRole> = {
  spec: 'research',
  plan: 'planner',
  implement: 'author',
  verify: 'tester',
  review: 'verifier',
  deliver: 'docs',
};

function stageStatusToAgentStatus(status: StageStatus): AgentStatus {
  switch (status) {
    case 'done':
    case 'skipped':
      return 'done';
    case 'running':
      return 'working';
    case 'failed':
      return 'blocked';
    default:
      return 'waiting';
  }
}

/**
 * Unify single-agent and multi-agent views: when no parallel worker clones exist,
 * synthesize one active Wukong executor cloud island for the current stage so the canvas
 * always presents a single cohesive cloud-squad scene with zero mode switching.
 */
export function deriveUnifiedAgents(
  state: PipelineState,
  snapshot: ScrubSnapshot,
): { agents: AgentEntry[]; isSyntheticSingle: boolean } {
  const workers = snapshot.agents.filter((a) => a.role !== 'coordinator');
  if (workers.length > 0) {
    return { agents: workers, isSyntheticSingle: false };
  }
  const activeStage =
    snapshot.stages.find((s) => s.id === snapshot.activeStageId) ?? snapshot.stages[0];
  const stageId: StageId = activeStage?.id ?? 'spec';
  const synthetic: AgentEntry = {
    id: `wukong-${stageId}`,
    name: `wukong · ${stageId}`,
    role: STAGE_TO_ROLE[stageId],
    group: activeStage?.label ?? STAGE_LABELS[stageId],
    status: stageStatusToAgentStatus(activeStage?.status ?? 'pending'),
    task: activeStage?.summary ?? '等待推进此阶段',
    lastMessage: activeStage?.summary,
    updatedAt: activeStage?.updatedAt ?? state.updatedAt,
  };
  return { agents: [synthetic], isSyntheticSingle: true };
}

export interface AgentIsland {
  groupName: string;
  agents: AgentEntry[];
  doneCount: number;
  totalCount: number;
  status: AgentStatus;
}

/**
 * Group non-coordinator worker clones into named cloud islands while preserving insertion order.
 */
export function groupAgentsByIsland(agents: readonly AgentEntry[]): AgentIsland[] {
  const grouped = new Map<string, AgentEntry[]>();
  for (const agent of agents) {
    if (agent.role === 'coordinator') continue;
    const key = agent.group.trim() || '并行工作区';
    const list = grouped.get(key) ?? [];
    list.push(agent);
    grouped.set(key, list);
  }

  const islands: AgentIsland[] = [];
  for (const [groupName, list] of grouped) {
    const doneCount = list.filter((a) => a.status === 'done').length;
    let status: AgentStatus = 'waiting';
    if (list.some((a) => a.status === 'blocked')) status = 'blocked';
    else if (list.some((a) => a.status === 'working')) status = 'working';
    else if (doneCount === list.length && list.length > 0) status = 'done';

    islands.push({
      groupName,
      agents: list,
      doneCount,
      totalCount: list.length,
      status,
    });
  }
  return islands;
}

export interface IslandPlacement {
  island: AgentIsland;
  cx: number;
  cy: number;
  width: number;
  height: number;
  cloneOffsets: Array<{ agent: AgentEntry; dx: number; dy: number }>;
}

export interface CloudFormationLayout {
  viewWidth: number;
  viewHeight: number;
  islands: IslandPlacement[];
  coordinator: { x: number; y: number };
}

/**
 * Pure non-overlapping layout solver for 1..N cloud islands and 1..M clones per island.
 * Guarantees safe margins inside [0..viewWidth, 0..viewHeight] with zero overlap or clipping.
 */
export function computeCloudFormationLayout(
  islands: readonly AgentIsland[],
): CloudFormationLayout {
  const viewWidth = 560;
  const maxColsPerIsland = 2;
  const sideMargin = 14;
  const colGap = 24;
  const rowGap = 58;
  const topPadding = 66;
  const labelBelowCloud = 28;
  const coordAreaHeight = 196;

  if (islands.length === 0) {
    return {
      viewWidth,
      viewHeight: 280,
      islands: [],
      coordinator: { x: viewWidth / 2, y: 126 },
    };
  }

  // Max 2 islands per row so each island has generous horizontal room (up to 254px)
  const islandsPerRow = islands.length === 1 ? 1 : 2;
  const maxIslandW =
    islandsPerRow === 1
      ? 320
      : Math.floor((viewWidth - sideMargin * 2 - colGap) / 2); // 254px

  const rows: AgentIsland[][] = [];
  for (let i = 0; i < islands.length; i += islandsPerRow) {
    rows.push(islands.slice(i, i + islandsPerRow));
  }

  const placements: IslandPlacement[] = [];
  let cursorY = topPadding;

  for (const row of rows) {
    const rowBoxes = row.map((island) => {
      const count = island.agents.length;
      const cols = Math.min(maxColsPerIsland, Math.max(1, count));
      const cloneRows = Math.ceil(count / cols);
      const cellW = cols === 1 ? 136 : 112;
      const width = Math.min(maxIslandW, Math.max(198, cols * cellW + 30));
      const cloneRowH = 134;
      const height = cloneRows === 1 ? 98 : cloneRows * cloneRowH + 20;

      const cloneOffsets: Array<{ agent: AgentEntry; dx: number; dy: number }> = [];
      for (let idx = 0; idx < count; idx += 1) {
        const r = Math.floor(idx / cols);
        const rowLen = Math.min(cols, count - r * cols);
        const c = idx % cols;
        const stepX = rowLen === 1 ? 0 : Math.min(108, (width - 88) / (rowLen - 1));
        const startX = -((rowLen - 1) * stepX) / 2;
        const startY = cloneRows === 1 ? 0 : -((cloneRows - 1) * cloneRowH) / 2 + 24;
        cloneOffsets.push({
          agent: island.agents[idx],
          dx: startX + c * stepX,
          dy: startY + r * cloneRowH,
        });
      }

      return { island, width, height, cloneOffsets };
    });

    const rowMaxH = Math.max(...rowBoxes.map((b) => b.height));
    const cy = cursorY + rowMaxH / 2;

    if (rowBoxes.length === 1) {
      const box = rowBoxes[0];
      placements.push({
        island: box.island,
        cx: viewWidth / 2,
        cy,
        width: box.width,
        height: box.height,
        cloneOffsets: box.cloneOffsets,
      });
    } else {
      const leftBox = rowBoxes[0];
      const rightBox = rowBoxes[1];
      const leftCenter = sideMargin + maxIslandW / 2;
      const rightCenter = viewWidth - sideMargin - maxIslandW / 2;
      placements.push(
        {
          island: leftBox.island,
          cx: leftCenter,
          cy,
          width: leftBox.width,
          height: leftBox.height,
          cloneOffsets: leftBox.cloneOffsets,
        },
        {
          island: rightBox.island,
          cx: rightCenter,
          cy,
          width: rightBox.width,
          height: rightBox.height,
          cloneOffsets: rightBox.cloneOffsets,
        },
      );
    }

    cursorY += rowMaxH + labelBelowCloud + rowGap;
  }

  // Coordinator image is 170px tall centered at coordinatorY; leaves clean sky gap below group labels
  const coordinatorY = cursorY + 64;
  const viewHeight = Math.max(396, coordinatorY + coordAreaHeight - 84);

  return {
    viewWidth,
    viewHeight,
    islands: placements,
    coordinator: { x: viewWidth / 2, y: coordinatorY },
  };
}

export interface ParsedStageEntry {
  seq: number;
  at: string;
  stageId: StageId;
  kind: TimelineEvent['kind'];
  actorId?: string;
  actor?: string;
  actorRole?: AgentRole;
  text: string;
}

export interface StageTimelineGroup {
  stageId: StageId;
  label: string;
  status: StageStatus;
  statusText: string;
  latestAt?: string;
  latestSeq: number;
  primaryAgent?: {
    id: string;
    name: string;
    role: AgentRole;
    task?: string;
  };
  headline: string;
  entries: ParsedStageEntry[];
}

function stageTimelineStatusText(stageId: StageId, status: StageStatus): string {
  switch (status) {
    case 'running':
      return '进行中';
    case 'done':
      return stageId === 'verify' || stageId === 'review' ? '已通过' : '已完成';
    case 'failed':
      return '受阻';
    case 'skipped':
      return '已跳过';
    default:
      return '待推进';
  }
}

/**
 * Strip raw protocol prefixes (`[stage] status:`, `@agent [status]:`) from a timeline event.
 */
export function parseTimelineEvent(
  event: TimelineEvent,
  agentByKey: ReadonlyMap<string, AgentEntry>,
): ParsedStageEntry {
  const raw = event.message.trim();
  const agentMatch = AGENT_EVENT_RE.exec(raw);
  if (agentMatch) {
    const key = agentMatch[1];
    const matched = agentByKey.get(key);
    return {
      seq: event.seq,
      at: event.at,
      stageId: event.stageId,
      kind: event.kind,
      actorId: matched?.id ?? key,
      actor: matched?.name ?? key,
      actorRole: matched?.role ?? STAGE_TO_ROLE[event.stageId],
      text: agentMatch[3].trim() || raw,
    };
  }

  const stageMatch = STAGE_EVENT_RE.exec(raw);
  if (stageMatch) {
    return {
      seq: event.seq,
      at: event.at,
      stageId: event.stageId,
      kind: event.kind,
      text: stageMatch[3].trim() || raw,
    };
  }

  return {
    seq: event.seq,
    at: event.at,
    stageId: event.stageId,
    kind: event.kind,
    text: raw,
  };
}

/**
 * Group visible timeline events by pipeline stage into a collapsible reverse-chronological
 * stepper: active/failed stages surface first, followed by completed stages with de-duplicated details.
 */
export function buildStageTimelineGroups(
  stages: readonly StageNode[],
  agents: readonly AgentEntry[],
  visibleEvents: readonly TimelineEvent[],
): StageTimelineGroup[] {
  const agentByKey = new Map<string, AgentEntry>();
  for (const agent of agents) {
    agentByKey.set(agent.id, agent);
    if (!agentByKey.has(agent.name)) {
      agentByKey.set(agent.name, agent);
    }
  }

  const entriesByStage = new Map<StageId, ParsedStageEntry[]>();
  for (const ev of visibleEvents) {
    const parsed = parseTimelineEvent(ev, agentByKey);
    const list = entriesByStage.get(ev.stageId) ?? [];
    list.push(parsed);
    entriesByStage.set(ev.stageId, list);
  }

  const groups: StageTimelineGroup[] = [];
  for (const stage of stages) {
    const rawEntries = entriesByStage.get(stage.id) ?? [];
    if (stage.status === 'pending' && rawEntries.length === 0) {
      continue;
    }

    // Deduplicate identical cleaned messages within the same stage, keeping newest timestamp
    // while preserving actor attribution if an older duplicate came from an agent event.
    const dedupedNewestFirst: ParsedStageEntry[] = [];
    const keptByNorm = new Map<string, ParsedStageEntry>();
    for (let i = rawEntries.length - 1; i >= 0; i -= 1) {
      const entry = rawEntries[i];
      const norm = entry.text.replace(/\s+/g, ' ').trim();
      const existing = norm ? keptByNorm.get(norm) : undefined;
      if (existing) {
        if (!existing.actorId && entry.actorId) {
          existing.actorId = entry.actorId;
          existing.actor = entry.actor;
          existing.actorRole = entry.actorRole;
        }
        continue;
      }
      const copy: ParsedStageEntry = { ...entry };
      if (norm) keptByNorm.set(norm, copy);
      dedupedNewestFirst.push(copy);
    }

    const latestEntry = dedupedNewestFirst[0];
    const latestAgentEntry = dedupedNewestFirst.find((e) => e.actorId);
    const matchedAgent = latestAgentEntry?.actorId
      ? agentByKey.get(latestAgentEntry.actorId)
      : undefined;

    const primaryAgent = matchedAgent
      ? {
          id: matchedAgent.id,
          name: matchedAgent.name,
          role: matchedAgent.role,
          task: matchedAgent.task,
        }
      : latestAgentEntry?.actorId
        ? {
            id: latestAgentEntry.actorId,
            name: latestAgentEntry.actor ?? latestAgentEntry.actorId,
            role: latestAgentEntry.actorRole ?? STAGE_TO_ROLE[stage.id],
          }
        : undefined;

    const headline =
      latestEntry?.text ||
      stage.summary?.trim() ||
      '等待流水线推进到此阶段';

    groups.push({
      stageId: stage.id,
      label: stage.label.split(' ')[0],
      status: stage.status,
      statusText: stageTimelineStatusText(stage.id, stage.status),
      latestAt: latestEntry?.at ?? stage.updatedAt,
      latestSeq: latestEntry?.seq ?? 0,
      primaryAgent,
      headline,
      entries: dedupedNewestFirst,
    });
  }

  const stageRank = new Map<StageId, number>(STAGE_ORDER.map((id, idx) => [id, idx]));
  const isActive = (s: StageStatus): boolean => s === 'running' || s === 'failed';

  groups.sort((a, b) => {
    const activeDiff = Number(isActive(b.status)) - Number(isActive(a.status));
    if (activeDiff !== 0) return activeDiff;
    if (b.latestSeq !== a.latestSeq) return b.latestSeq - a.latestSeq;
    return (stageRank.get(b.stageId) ?? 0) - (stageRank.get(a.stageId) ?? 0);
  });

  return groups;
}
