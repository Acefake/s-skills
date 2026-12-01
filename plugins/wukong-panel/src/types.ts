export type Tier = 0 | 1 | 2 | 3;

export type StageId = 'spec' | 'plan' | 'implement' | 'verify' | 'review' | 'deliver';

export type StageStatus = 'pending' | 'running' | 'done' | 'failed' | 'skipped';

export type AgentRole =
  | 'coordinator'
  | 'research'
  | 'planner'
  | 'author'
  | 'docs'
  | 'tester'
  | 'verifier';

export type AgentStatus = 'working' | 'waiting' | 'done' | 'blocked';

export type Severity = 'P0' | 'P1' | 'P2';

export type FindingStatus = 'open' | 'fixed' | 'wontfix';

export type ScreenshotRole = 'before' | 'after' | 'evidence';

export type ScreenshotMime =
  | 'image/png'
  | 'image/jpeg'
  | 'image/webp'
  | 'image/svg+xml';

export interface StageNode {
  id: StageId;
  label: string;
  status: StageStatus;
  summary?: string;
  updatedAt?: string;
}

export interface AgentEntry {
  id: string;
  name: string;
  role: AgentRole;
  group: string;
  status: AgentStatus;
  task?: string;
  lastMessage?: string;
  updatedAt: string;
}

export interface TimelineEvent {
  seq: number;
  at: string;
  stageId: StageId;
  kind: 'stage' | 'agent' | 'screenshot' | 'finding' | 'note';
  message: string;
}

export interface ScreenshotEntry {
  id: string;
  stageId: StageId;
  title: string;
  caption?: string;
  filePath: string;
  mimeType: ScreenshotMime;
  group?: string;
  role?: ScreenshotRole;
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
  agents: AgentEntry[];
  events: TimelineEvent[];
  screenshots: ScreenshotEntry[];
  findings: ReviewFinding[];
}

export interface ReviewVerdict {
  code: 'block' | 'fix_before_merge' | 'mergeable';
  label: string;
  p0: number;
  p1: number;
  p2: number;
}

export const STAGE_ORDER: readonly StageId[] = [
  'spec',
  'plan',
  'implement',
  'verify',
  'review',
  'deliver',
];

export const STAGE_LABELS: Record<StageId, string> = {
  spec: '需求 spec',
  plan: '计划 plan',
  implement: '实现 implement',
  verify: '验证 verify',
  review: '评审 review',
  deliver: '交付 deliver',
};

export const MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024;
export const MAX_TIMELINE_EVENTS = 200;

/**
 * Compute merge verdict aligned with wukong's ask-review standard.
 */
export function computeReviewVerdict(findings: readonly ReviewFinding[]): ReviewVerdict {
  let p0 = 0;
  let p1 = 0;
  let p2 = 0;
  for (const item of findings) {
    if (item.status !== 'open') continue;
    if (item.severity === 'P0') p0 += 1;
    else if (item.severity === 'P1') p1 += 1;
    else if (item.severity === 'P2') p2 += 1;
  }
  if (p0 > 0) {
    return { code: 'block', label: '不建议合并', p0, p1, p2 };
  }
  if (p1 > 0) {
    return { code: 'fix_before_merge', label: '修后合并', p0, p1, p2 };
  }
  return { code: 'mergeable', label: '可合并', p0, p1, p2 };
}
