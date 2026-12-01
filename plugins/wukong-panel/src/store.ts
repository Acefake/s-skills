import { promises as fs } from 'node:fs';
import path from 'node:path';
import { buildFullSquadDemoState } from './demo-storyboard.js';
import {
  MAX_SCREENSHOT_BYTES,
  MAX_TIMELINE_EVENTS,
  STAGE_LABELS,
  STAGE_ORDER,
  type AgentEntry,
  type AgentRole,
  type AgentStatus,
  type FindingStatus,
  type PipelineState,
  type ReviewFinding,
  type ScreenshotEntry,
  type ScreenshotMime,
  type ScreenshotRole,
  type Severity,
  type StageId,
  type StageNode,
  type StageStatus,
  type Tier,
  type TimelineEvent,
} from './types.js';

const ALLOWED_IMAGE_EXTS: Record<string, ScreenshotMime> = {
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
};

const BUILTIN_BEFORE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="720" height="420" viewBox="0 0 720 420">
  <rect width="720" height="420" fill="#181b20"/>
  <rect x="24" y="24" width="672" height="56" rx="8" fill="#232830" stroke="#3b4252"/>
  <text x="44" y="58" fill="#e5e9f0" font-family="sans-serif" font-size="16" font-weight="bold">Dashboard Header (Before)</text>
  <rect x="470" y="34" width="120" height="34" rx="6" fill="#bf616a"/>
  <text x="486" y="56" fill="#fff" font-family="sans-serif" font-size="13">Save Changes</text>
  <rect x="570" y="34" width="110" height="34" rx="6" fill="#ebcb8b" opacity="0.9"/>
  <text x="586" y="56" fill="#181b20" font-family="sans-serif" font-size="13">Overlap!</text>
  <rect x="24" y="100" width="672" height="296" rx="10" fill="#1f242c" stroke="#2e3440"/>
  <rect x="44" y="124" width="280" height="120" rx="8" fill="#2b313c"/>
  <text x="64" y="160" fill="#d8dee9" font-family="sans-serif" font-size="14">Filter Bar: clipped at 720px</text>
  <rect x="64" y="182" width="240" height="16" rx="4" fill="#bf616a" opacity="0.65"/>
  <text x="64" y="220" fill="#88c0d0" font-family="monospace" font-size="12">issue: action buttons collide</text>
</svg>`;

const BUILTIN_AFTER_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="720" height="420" viewBox="0 0 720 420">
  <rect width="720" height="420" fill="#181b20"/>
  <rect x="24" y="24" width="672" height="56" rx="8" fill="#232830" stroke="#4c566a"/>
  <text x="44" y="58" fill="#eceff4" font-family="sans-serif" font-size="16" font-weight="bold">Dashboard Header (After)</text>
  <rect x="442" y="34" width="110" height="34" rx="6" fill="#4c566a"/>
  <text x="472" y="56" fill="#eceff4" font-family="sans-serif" font-size="13">Cancel</text>
  <rect x="564" y="34" width="116" height="34" rx="6" fill="#a3be8c"/>
  <text x="582" y="56" fill="#181b20" font-family="sans-serif" font-size="13" font-weight="bold">Save Changes</text>
  <rect x="24" y="100" width="672" height="296" rx="10" fill="#1f242c" stroke="#3b4252"/>
  <rect x="44" y="124" width="632" height="120" rx="8" fill="#2b313c"/>
  <text x="64" y="160" fill="#eceff4" font-family="sans-serif" font-size="14">Responsive Flex Wrap: clean 12px gap</text>
  <rect x="64" y="182" width="380" height="16" rx="4" fill="#a3be8c" opacity="0.75"/>
  <text x="64" y="220" fill="#a3be8c" font-family="monospace" font-size="12">verified: 0 overlap across 375px-1440px</text>
</svg>`;

const BUILTIN_EVIDENCE_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="720" height="420" viewBox="0 0 720 420">
  <rect width="720" height="420" fill="#14181f"/>
  <rect x="28" y="28" width="664" height="364" rx="10" fill="#1c212b" stroke="#3b4252"/>
  <text x="52" y="68" fill="#88c0d0" font-family="monospace" font-size="16" font-weight="bold">VERIFY EVIDENCE · PLAYWRIGHT + UNIT</text>
  <line x1="52" y1="86" x2="668" y2="86" stroke="#2e3440"/>
  <text x="52" y="124" fill="#a3be8c" font-family="monospace" font-size="14">[PASS] header responsive layout (375px / 768px / 1280px)</text>
  <text x="52" y="156" fill="#a3be8c" font-family="monospace" font-size="14">[PASS] keyboard focus order and ESC close</text>
  <text x="52" y="188" fill="#ebcb8b" font-family="monospace" font-size="14">[WARN] 1 P1 finding queued for review fix</text>
  <rect x="52" y="232" width="616" height="126" rx="8" fill="#13171e" stroke="#2e3440"/>
  <text x="72" y="266" fill="#d8dee9" font-family="monospace" font-size="13">Tests: 14 passed, 0 failed</text>
  <text x="72" y="294" fill="#d8dee9" font-family="monospace" font-size="13">Tier: T2 (Module + UI Screenshot Evidence)</text>
  <text x="72" y="322" fill="#81a1c1" font-family="monospace" font-size="13">Artifact ready for ask-review inspection</text>
</svg>`;

const BUILTIN_DEMO_IMAGES: Record<string, string> = {
  'builtin://demo/before': BUILTIN_BEFORE_SVG,
  'builtin://demo/after': BUILTIN_AFTER_SVG,
  'builtin://demo/evidence': BUILTIN_EVIDENCE_SVG,
};

function nowIso(): string {
  return new Date().toISOString();
}

function makeRunId(): string {
  return `run-${Date.now().toString(36)}`;
}

function createDefaultStages(): StageNode[] {
  return STAGE_ORDER.map((id) => ({
    id,
    label: STAGE_LABELS[id],
    status: 'pending',
  }));
}

function createEmptyState(version = 1): PipelineState {
  return {
    version,
    runId: makeRunId(),
    title: '未开始流水线',
    tier: 1,
    updatedAt: nowIso(),
    stages: createDefaultStages(),
    agents: [],
    events: [],
    screenshots: [],
    findings: [],
  };
}

function appendEvent(
  state: PipelineState,
  stageId: StageId,
  kind: TimelineEvent['kind'],
  message: string,
): void {
  const lastSeq = state.events.length > 0 ? state.events[state.events.length - 1].seq : 0;
  state.events.push({
    seq: lastSeq + 1,
    at: nowIso(),
    stageId,
    kind,
    message,
  });
  if (state.events.length > MAX_TIMELINE_EVENTS) {
    state.events.splice(0, state.events.length - MAX_TIMELINE_EVENTS);
  }
}

function nextId(prefix: string, existingIds: Iterable<string>): string {
  let max = 0;
  const pattern = new RegExp(`^${prefix}-(\\d+)$`);
  for (const id of existingIds) {
    const match = pattern.exec(id);
    if (match) {
      const n = Number.parseInt(match[1], 10);
      if (n > max) max = n;
    }
  }
  return `${prefix}-${String(max + 1).padStart(3, '0')}`;
}

function svgToDataUrl(svg: string): string {
  return `data:image/svg+xml;base64,${Buffer.from(svg, 'utf-8').toString('base64')}`;
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export interface UpdateStageInput {
  resetBeforeUpdate?: boolean;
  title?: string;
  tier?: Tier;
  stageId: StageId;
  status: StageStatus;
  summary?: string;
  note?: string;
}

export interface AddScreenshotInput {
  id?: string;
  stageId: StageId;
  title: string;
  caption?: string;
  filePath: string;
  group?: string;
  role?: ScreenshotRole;
}

export interface UpsertFindingInput {
  id?: string;
  severity: Severity;
  title: string;
  detail: string;
  filePath?: string;
  lineStart?: number;
  lineEnd?: number;
  status?: FindingStatus;
}

export interface UpsertAgentInput {
  id: string;
  name?: string;
  role?: AgentRole;
  group?: string;
  status?: AgentStatus;
  task?: string;
  message?: string;
  remove?: boolean;
}

export interface ScreenshotDataResult {
  id: string;
  ok: boolean;
  mimeType?: ScreenshotMime;
  dataUrl?: string;
  error?: string;
}

export class PanelStore {
  readonly dataDir: string;
  readonly statePath: string;

  private state: PipelineState | null = null;
  private lastDiskStatKey: string | null = null;
  private writeCounter = 0;
  private queue: Promise<unknown> = Promise.resolve();
  private readonly listeners = new Set<(state: PipelineState) => void>();

  constructor(dataDir: string) {
    this.dataDir = path.resolve(dataDir);
    this.statePath = path.join(this.dataDir, 'state.json');
  }

  subscribe(listener: (state: PipelineState) => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private notifyListeners(state: PipelineState): void {
    for (const listener of [...this.listeners]) {
      try {
        listener(structuredClone(state));
      } catch {
        // Listener errors must never break store persistence.
      }
    }
  }

  private enqueue<T>(fn: () => Promise<T>): Promise<T> {
    const run = this.queue.then(fn, fn);
    this.queue = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  }

  private async getDiskStatKey(): Promise<string | null> {
    try {
      const st = await fs.stat(this.statePath);
      return `${st.mtimeMs}:${st.size}:${st.ino}`;
    } catch {
      return null;
    }
  }

  private async tryReadStateFromDisk(): Promise<
    { ok: true; state: PipelineState } | { ok: false; enoent: boolean; error?: unknown }
  > {
    try {
      const raw = await fs.readFile(this.statePath, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<PipelineState>;
      if (
        parsed &&
        typeof parsed.version === 'number' &&
        Array.isArray(parsed.stages) &&
        Array.isArray(parsed.events) &&
        Array.isArray(parsed.screenshots) &&
        Array.isArray(parsed.findings)
      ) {
        const byId = new Map<string, StageNode>();
        for (const s of parsed.stages) {
          if (s && typeof s.id === 'string') {
            byId.set(s.id, s);
          }
        }
        const normalizedStages: StageNode[] = STAGE_ORDER.map((id) => {
          const found = byId.get(id);
          if (found) {
            return {
              id,
              label: typeof found.label === 'string' ? found.label : STAGE_LABELS[id],
              status: found.status,
              summary: found.summary,
              updatedAt: found.updatedAt,
            };
          }
          return { id, label: STAGE_LABELS[id], status: 'pending' };
        });

        return {
          ok: true,
          state: {
            version: parsed.version,
            runId: typeof parsed.runId === 'string' ? parsed.runId : makeRunId(),
            title: typeof parsed.title === 'string' ? parsed.title : '未命名流水线',
            tier:
              parsed.tier === 0 || parsed.tier === 1 || parsed.tier === 2 || parsed.tier === 3
                ? parsed.tier
                : 1,
            updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : nowIso(),
            stages: normalizedStages,
            agents: Array.isArray(parsed.agents) ? parsed.agents : [],
            events: parsed.events,
            screenshots: parsed.screenshots,
            findings: parsed.findings,
          },
        };
      }
      return { ok: false, enoent: false, error: new Error('Invalid state schema') };
    } catch (error) {
      const code = (error as NodeJS.ErrnoException)?.code;
      return { ok: false, enoent: code === 'ENOENT', error };
    }
  }

  private async syncFromDiskLocked(notifyOnChange: boolean): Promise<boolean> {
    const statKey = await this.getDiskStatKey();
    if (!statKey) return false;
    if (this.state && this.lastDiskStatKey === statKey) return false;

    const read = await this.tryReadStateFromDisk();
    if (!read.ok) {
      // Preserve in-memory state and do NOT poison lastDiskStatKey on transient read/parse errors.
      return false;
    }

    const prevVersion = this.state?.version;
    const prevRunId = this.state?.runId;
    this.state = read.state;
    this.lastDiskStatKey = statKey;
    const changed = prevVersion !== read.state.version || prevRunId !== read.state.runId;
    if (changed && notifyOnChange) {
      this.notifyListeners(read.state);
    }
    return changed;
  }

  private async ensureLoaded(): Promise<PipelineState> {
    if (this.state) {
      await this.syncFromDiskLocked(false);
      return this.state;
    }
    const statKey = await this.getDiskStatKey();
    const read = await this.tryReadStateFromDisk();
    if (read.ok) {
      this.state = read.state;
      this.lastDiskStatKey = statKey;
      return this.state;
    }
    if (!read.enoent) {
      console.error(`[wukong-panel] Failed to read ${this.statePath}, resetting:`, read.error);
    }
    this.state = createEmptyState(1);
    return this.state;
  }

  private async persist(nextState: PipelineState): Promise<PipelineState> {
    await fs.mkdir(this.dataDir, { recursive: true });
    this.writeCounter += 1;
    const tmpPath = path.join(
      this.dataDir,
      `state.json.${process.pid}.${this.writeCounter}.tmp`,
    );
    const payload = JSON.stringify(nextState, null, 2) + '\n';
    try {
      await fs.writeFile(tmpPath, payload, 'utf-8');
      for (let attempt = 0; attempt < 3; attempt += 1) {
        try {
          await fs.rename(tmpPath, this.statePath);
          this.state = nextState;
          this.lastDiskStatKey = await this.getDiskStatKey();
          this.notifyListeners(nextState);
          return nextState;
        } catch (err) {
          const code = (err as NodeJS.ErrnoException)?.code;
          if ((code === 'EPERM' || code === 'EBUSY') && attempt < 2) {
            await delay(20);
            continue;
          }
          throw err;
        }
      }
    } catch (err) {
      await fs.unlink(tmpPath).catch(() => undefined);
      throw err;
    }
    this.state = nextState;
    return nextState;
  }

  async getState(): Promise<PipelineState> {
    return this.enqueue(async () => {
      const state = await this.ensureLoaded();
      return structuredClone(state);
    });
  }

  /**
   * Poll disk stat (mtime + size + ino) to pick up state.json writes made by another process
   * (e.g. stdio MCP server updating state while the Antigravity sidecar serves SSE).
   */
  async syncFromDiskIfChanged(): Promise<boolean> {
    return this.enqueue(() => this.syncFromDiskLocked(true));
  }

  async getStateIfChanged(
    sinceVersion?: number,
  ): Promise<{ unchanged: true; version: number } | { unchanged: false; state: PipelineState }> {
    return this.enqueue(async () => {
      const state = await this.ensureLoaded();
      if (typeof sinceVersion === 'number' && state.version === sinceVersion) {
        return { unchanged: true, version: state.version };
      }
      return { unchanged: false, state: structuredClone(state) };
    });
  }

  async updateStage(input: UpdateStageInput): Promise<PipelineState> {
    return this.enqueue(async () => {
      const current = await this.ensureLoaded();
      const base = input.resetBeforeUpdate
        ? createEmptyState(current.version + 1)
        : structuredClone(current);

      if (!input.resetBeforeUpdate) {
        base.version = current.version + 1;
      }
      if (input.title !== undefined) base.title = input.title;
      if (input.tier !== undefined) base.tier = input.tier;

      const ts = nowIso();
      base.updatedAt = ts;

      const stage = base.stages.find((s) => s.id === input.stageId);
      if (!stage) {
        throw new Error(`Unknown stageId: ${input.stageId}`);
      }
      stage.status = input.status;
      if (input.summary !== undefined) stage.summary = input.summary;
      stage.updatedAt = ts;

      const detail = input.note ?? input.summary ?? `${stage.label} -> ${input.status}`;
      appendEvent(base, input.stageId, 'stage', `[${input.stageId}] ${input.status}: ${detail}`);

      return structuredClone(await this.persist(base));
    });
  }

  async addScreenshot(
    input: AddScreenshotInput,
  ): Promise<{ entry: ScreenshotEntry; state: PipelineState }> {
    const resolved = path.resolve(input.filePath);
    const ext = path.extname(resolved).toLowerCase();
    const mimeType = ALLOWED_IMAGE_EXTS[ext];
    if (!mimeType) {
      throw new Error(
        `Unsupported image extension "${ext}". Allowed: ${Object.keys(ALLOWED_IMAGE_EXTS).join(', ')}`,
      );
    }

    let stat;
    try {
      stat = await fs.stat(resolved);
    } catch {
      throw new Error(`Screenshot file does not exist: ${resolved}`);
    }
    if (!stat.isFile()) {
      throw new Error(`Screenshot path is not a file: ${resolved}`);
    }
    if (stat.size <= 0) {
      throw new Error(`Screenshot file is empty: ${resolved}`);
    }
    if (stat.size > MAX_SCREENSHOT_BYTES) {
      throw new Error(
        `Screenshot exceeds ${MAX_SCREENSHOT_BYTES} bytes (${stat.size} bytes): ${resolved}`,
      );
    }

    return this.enqueue(async () => {
      const next = structuredClone(await this.ensureLoaded());
      const ts = nowIso();
      next.version += 1;
      next.updatedAt = ts;

      const id = input.id?.trim() || nextId('S', next.screenshots.map((s) => s.id));
      const existingIdx = next.screenshots.findIndex((s) => s.id === id);
      const entry: ScreenshotEntry = {
        id,
        stageId: input.stageId,
        title: input.title,
        caption: input.caption,
        filePath: resolved,
        mimeType,
        group: input.group,
        role: input.role ?? 'evidence',
        createdAt: existingIdx >= 0 ? next.screenshots[existingIdx].createdAt : ts,
      };
      if (existingIdx >= 0) {
        next.screenshots[existingIdx] = entry;
      } else {
        next.screenshots.push(entry);
      }

      const roleTag = entry.group ? `${entry.group}/${entry.role}` : entry.role;
      appendEvent(next, input.stageId, 'screenshot', `登记截图 ${entry.id} (${roleTag}): ${entry.title}`);

      const persisted = await this.persist(next);
      return { entry: structuredClone(entry), state: structuredClone(persisted) };
    });
  }

  async readScreenshotDataUrl(id: string): Promise<ScreenshotDataResult> {
    const entry = await this.enqueue(async () => {
      const state = await this.ensureLoaded();
      return state.screenshots.find((s) => s.id === id);
    });

    if (!entry) {
      return { id, ok: false, error: `Screenshot "${id}" is not registered.` };
    }

    const builtin = BUILTIN_DEMO_IMAGES[entry.filePath];
    if (builtin) {
      return {
        id,
        ok: true,
        mimeType: 'image/svg+xml',
        dataUrl: svgToDataUrl(builtin),
      };
    }

    try {
      const stat = await fs.stat(entry.filePath);
      if (!stat.isFile()) {
        return { id, ok: false, error: `File is no longer a regular file: ${entry.filePath}` };
      }
      if (stat.size <= 0) {
        return { id, ok: false, error: `Screenshot file is empty: ${entry.filePath}` };
      }
      if (stat.size > MAX_SCREENSHOT_BYTES) {
        return { id, ok: false, error: `File exceeds ${MAX_SCREENSHOT_BYTES} bytes limit.` };
      }
      const bytes = await fs.readFile(entry.filePath);
      return {
        id,
        ok: true,
        mimeType: entry.mimeType,
        dataUrl: `data:${entry.mimeType};base64,${bytes.toString('base64')}`,
      };
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      return { id, ok: false, error: `Unable to read screenshot file: ${message}` };
    }
  }

  async upsertFinding(
    input: UpsertFindingInput,
  ): Promise<{ finding: ReviewFinding; state: PipelineState }> {
    return this.enqueue(async () => {
      const next = structuredClone(await this.ensureLoaded());
      const ts = nowIso();
      next.version += 1;
      next.updatedAt = ts;

      const id = input.id?.trim() || nextId('F', next.findings.map((f) => f.id));
      const existingIdx = next.findings.findIndex((f) => f.id === id);
      const prev = existingIdx >= 0 ? next.findings[existingIdx] : undefined;

      const finding: ReviewFinding = {
        id,
        severity: input.severity,
        title: input.title,
        detail: input.detail,
        filePath: input.filePath ?? prev?.filePath,
        lineStart: input.lineStart ?? prev?.lineStart,
        lineEnd: input.lineEnd ?? prev?.lineEnd,
        status: input.status ?? prev?.status ?? 'open',
        createdAt: prev?.createdAt ?? ts,
        updatedAt: ts,
      };

      if (existingIdx >= 0) {
        next.findings[existingIdx] = finding;
      } else {
        next.findings.push(finding);
      }

      appendEvent(
        next,
        'review',
        'finding',
        `[${finding.severity}] ${finding.id} (${finding.status}): ${finding.title}`,
      );

      const persisted = await this.persist(next);
      return { finding: structuredClone(finding), state: structuredClone(persisted) };
    });
  }

  async setFindingStatus(id: string, status: FindingStatus): Promise<PipelineState> {
    return this.enqueue(async () => {
      const next = structuredClone(await this.ensureLoaded());
      const finding = next.findings.find((f) => f.id === id);
      if (!finding) {
        throw new Error(`Finding "${id}" not found.`);
      }
      const ts = nowIso();
      finding.status = status;
      finding.updatedAt = ts;
      next.version += 1;
      next.updatedAt = ts;

      appendEvent(next, 'review', 'finding', `评审项 ${id} 状态更新为 ${status}`);
      return structuredClone(await this.persist(next));
    });
  }

  async upsertAgent(
    input: UpsertAgentInput,
  ): Promise<{ agent?: AgentEntry; removed?: boolean; state: PipelineState }> {
    const id = input.id.trim();
    if (!id) {
      throw new Error('Agent id must be a non-empty string.');
    }

    return this.enqueue(async () => {
      const next = structuredClone(await this.ensureLoaded());
      const ts = nowIso();

      if (input.remove) {
        const beforeLen = next.agents.length;
        next.agents = next.agents.filter((a) => a.id !== id);
        if (next.agents.length === beforeLen) {
          throw new Error(`Agent "${id}" not found.`);
        }
        next.version += 1;
        next.updatedAt = ts;
        appendEvent(next, 'implement', 'agent', `收回分身 @${id}`);
        const persisted = await this.persist(next);
        return { removed: true, state: structuredClone(persisted) };
      }

      if (!input.status) {
        throw new Error('Agent status is required unless remove=true.');
      }

      const idx = next.agents.findIndex((a) => a.id === id);
      const prev = idx >= 0 ? next.agents[idx] : undefined;
      const agent: AgentEntry = {
        id,
        name: input.name?.trim() || prev?.name || id,
        role: input.role ?? prev?.role ?? 'author',
        group: input.group?.trim() || prev?.group || '并行工作区',
        status: input.status,
        task: input.task ?? prev?.task,
        lastMessage: input.message ?? prev?.lastMessage,
        updatedAt: ts,
      };

      if (idx >= 0) {
        next.agents[idx] = agent;
      } else {
        next.agents.push(agent);
      }

      next.version += 1;
      next.updatedAt = ts;
      const msgTail = agent.lastMessage ?? agent.task ?? agent.group;
      const roleStageMap: Record<AgentRole, StageId> = {
        coordinator: 'implement',
        research: 'spec',
        planner: 'plan',
        author: 'implement',
        docs: 'deliver',
        tester: 'verify',
        verifier: 'review',
      };
      appendEvent(
        next,
        roleStageMap[agent.role] ?? 'implement',
        'agent',
        `@${agent.id} [${agent.status}]: ${msgTail}`,
      );

      const persisted = await this.persist(next);
      return { agent: structuredClone(agent), state: structuredClone(persisted) };
    });
  }

  async loadDemo(): Promise<PipelineState> {
    return this.enqueue(async () => {
      const current = await this.ensureLoaded();
      const demo = buildFullSquadDemoState({
        version: current.version + 1,
        runId: `demo-${Date.now().toString(36)}`,
        findingFilePathA: path.resolve(process.cwd(), 'package.json'),
        findingFilePathB: path.resolve(process.cwd(), 'tsconfig.json'),
      });
      return structuredClone(await this.persist(demo));
    });
  }

  async reset(): Promise<PipelineState> {
    return this.enqueue(async () => {
      const current = await this.ensureLoaded();
      const empty = createEmptyState(current.version + 1);
      return structuredClone(await this.persist(empty));
    });
  }
}
