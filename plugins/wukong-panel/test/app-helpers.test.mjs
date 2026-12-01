import assert from 'node:assert/strict';
import { promises as fs } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import esbuild from 'esbuild';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

let tmpRoot = '';
let toFileUri;
let shouldApplyStateVersion;
let ScreenshotCache;
let ConcurrencyLimiter;
let reconstructPipelineAtScrub;
let groupAgentsByIsland;
let deriveUnifiedAgents;
let computeCloudFormationLayout;
let parseTimelineEvent;
let buildStageTimelineGroups;
let buildFullSquadDemoState;

before(async () => {
  tmpRoot = await fs.mkdtemp(path.join(os.tmpdir(), 'wukong-panel-helpers-'));
  const bundlePath = path.join(tmpRoot, 'helpers-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'app', 'helpers.ts')],
    outfile: bundlePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const demoBundlePath = path.join(tmpRoot, 'demo-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'demo-storyboard.ts')],
    outfile: demoBundlePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const mod = await import(pathToFileURL(bundlePath).href);
  const demoMod = await import(pathToFileURL(demoBundlePath).href);
  toFileUri = mod.toFileUri;
  shouldApplyStateVersion = mod.shouldApplyStateVersion;
  ScreenshotCache = mod.ScreenshotCache;
  ConcurrencyLimiter = mod.ConcurrencyLimiter;
  reconstructPipelineAtScrub = mod.reconstructPipelineAtScrub;
  groupAgentsByIsland = mod.groupAgentsByIsland;
  deriveUnifiedAgents = mod.deriveUnifiedAgents;
  computeCloudFormationLayout = mod.computeCloudFormationLayout;
  parseTimelineEvent = mod.parseTimelineEvent;
  buildStageTimelineGroups = mod.buildStageTimelineGroups;
  buildFullSquadDemoState = demoMod.buildFullSquadDemoState;
});

after(async () => {
  if (tmpRoot) {
    await fs.rm(tmpRoot, { recursive: true, force: true });
  }
});

test('toFileUri handles Windows drives, Windows UNC, POSIX paths, and special chars (#, ?, spaces)', () => {
  assert.equal(
    toFileUri('C:\\repos\\C# App\\my file?v=1.ts'),
    'file:///C:/repos/C%23%20App/my%20file%3Fv%3D1.ts',
  );
  assert.equal(
    toFileUri('\\\\fileserver\\team share\\issue#42\\app.ts'),
    'file://fileserver/team%20share/issue%2342/app.ts',
  );
  assert.equal(
    toFileUri('/tmp/dir with space/bug#1?.ts'),
    'file:///tmp/dir%20with%20space/bug%231%3F.ts',
  );
  assert.equal(toFileUri('file:///C:/already/uri.ts'), 'file:///C:/already/uri.ts');
  assert.equal(toFileUri('relative/path.ts'), null);
  assert.equal(toFileUri('   '), null);
});

test('shouldApplyStateVersion rejects stale out-of-order versions', () => {
  assert.equal(shouldApplyStateVersion(undefined, 1), true);
  assert.equal(shouldApplyStateVersion(5, 5), true);
  assert.equal(shouldApplyStateVersion(5, 6), true);
  assert.equal(shouldApplyStateVersion(5, 4), false);
});

test('ScreenshotCache invalidates on runId change, entry replacement, deletion, and version-bumped errors', () => {
  const cache = new ScreenshotCache();
  const mkState = (runId, version, shots) => ({
    runId,
    version,
    title: 't',
    tier: 1,
    updatedAt: '',
    stages: [],
    events: [],
    screenshots: shots,
    findings: [],
  });
  const shotA = {
    id: 'S-001',
    stageId: 'verify',
    title: 'a',
    filePath: '/a.png',
    mimeType: 'image/png',
    createdAt: '',
  };
  const s1 = mkState('run-1', 1, [shotA]);
  cache.syncWithState(s1);
  assert.equal(cache.needsLoad(s1, shotA), true);
  const fp1 = cache.markLoading(s1, shotA);
  assert.equal(cache.markReady('S-001', fp1, 'data:image/png;base64,AAA'), true);
  assert.equal(cache.needsLoad(s1, shotA), false);

  // Same ID replaced with new filePath -> invalidates
  const shotB = { ...shotA, filePath: '/b.png' };
  const s2 = mkState('run-1', 2, [shotB]);
  cache.syncWithState(s2);
  assert.equal(cache.needsLoad(s2, shotB), true);

  // Error cached at version 2 -> still cached at version 2, retries at version 3
  const fp2 = cache.markLoading(s2, shotB);
  assert.equal(cache.markError('S-001', fp2, 'ENOENT', 2), true);
  assert.equal(cache.needsLoad(s2, shotB), false);
  const s3 = mkState('run-1', 3, [shotB]);
  cache.syncWithState(s3);
  assert.equal(cache.needsLoad(s3, shotB), true);

  // Switching runId clears all cached items even if filePath matches
  const fp3 = cache.markLoading(s3, shotB);
  cache.markReady('S-001', fp3, 'data:image/png;base64,BBB');
  const s4 = mkState('run-2', 4, [shotB]);
  cache.syncWithState(s4);
  assert.equal(cache.needsLoad(s4, shotB), true);
});

test('ConcurrencyLimiter never exceeds maxInFlight even when completions enqueue new tasks', async () => {
  const limiter = new ConcurrencyLimiter(2);
  let active = 0;
  let peak = 0;
  let completed = 0;
  let enqueued = 4;
  const tasks = [];

  const scheduleOne = () => {
    const p = limiter.run(async () => {
      active += 1;
      if (active > peak) peak = active;
      await new Promise((r) => setTimeout(r, 10));
      active -= 1;
      completed += 1;
    });
    // Synchronous microtask re-entrancy right as the slot frees
    const chained = p.then(() => {
      if (enqueued < 10) {
        enqueued += 1;
        return scheduleOne();
      }
      return undefined;
    });
    tasks.push(chained);
    return chained;
  };

  await Promise.all([scheduleOne(), scheduleOne(), scheduleOne(), scheduleOne()]);
  await Promise.all(tasks);
  assert.equal(completed, 10);
  assert.equal(peak, 2);
});

test('reconstructPipelineAtScrub restores historical stages and active Wukong station', () => {
  const state = {
    version: 5,
    runId: 'r1',
    title: 't',
    tier: 2,
    updatedAt: '',
    stages: [
      { id: 'spec', label: '需求 spec', status: 'done' },
      { id: 'plan', label: '计划 plan', status: 'done' },
      { id: 'implement', label: '实现 implement', status: 'running' },
      { id: 'verify', label: '验证 verify', status: 'pending' },
      { id: 'review', label: '评审 review', status: 'pending' },
      { id: 'deliver', label: '交付 deliver', status: 'pending' },
    ],
    agents: [],
    events: [
      { seq: 1, at: 't1', stageId: 'spec', kind: 'stage', message: '[spec] done: 规格定稿' },
      { seq: 2, at: 't2', stageId: 'plan', kind: 'stage', message: '[plan] done: 计划完成' },
      { seq: 3, at: 't3', stageId: 'implement', kind: 'stage', message: '[implement] running: 编写代码' },
    ],
    screenshots: [],
    findings: [],
  };

  const live = reconstructPipelineAtScrub(state, null);
  assert.equal(live.isReplay, false);
  assert.equal(live.activeStageId, 'implement');

  const mid = reconstructPipelineAtScrub(state, 1);
  assert.equal(mid.isReplay, true);
  assert.equal(mid.activeStageId, 'spec');
  assert.equal(mid.stages.find((s) => s.id === 'spec')?.status, 'done');
  assert.equal(mid.stages.find((s) => s.id === 'plan')?.status, 'pending');

  const start = reconstructPipelineAtScrub(state, 0);
  assert.equal(start.isReplay, true);
  assert.equal(start.activeStageId, 'spec');
  assert.equal(start.visibleEvents.length, 0);

  // Negative scrub clamps to 0; scrub >= total returns Live; multiline stage summary parses
  assert.equal(reconstructPipelineAtScrub(state, -3).visibleEvents.length, 0);
  assert.equal(reconstructPipelineAtScrub(state, 99).isReplay, false);

  const multilineState = {
    ...state,
    stages: state.stages.map((s) => (s.id === 'deliver' ? { ...s, status: 'done' } : { ...s, status: 'done' })),
    events: [
      { seq: 1, at: 't1', stageId: 'spec', kind: 'stage', message: '[spec] done: line1\nline2' },
      { seq: 2, at: 't2', stageId: 'review', kind: 'finding', message: '[P1] F-1' },
    ],
  };
  assert.equal(reconstructPipelineAtScrub(multilineState, null).activeStageId, 'deliver');
  const mlReplay = reconstructPipelineAtScrub(multilineState, 1);
  assert.equal(mlReplay.stages.find((s) => s.id === 'spec')?.status, 'done');
  assert.equal(mlReplay.stages.find((s) => s.id === 'spec')?.summary, 'line1\nline2');

  // Agent spawn, working -> blocked -> done -> remove timeline reconstruction
  const agentReplayState = {
    ...state,
    agents: [
      { id: 'code-scout', name: 'code-scout', role: 'research', group: '探索与规划', status: 'done', updatedAt: 't4' },
      { id: 'pro-verifier', name: 'pro-verifier', role: 'verifier', group: '测试与评审', status: 'done', updatedAt: 't5' },
    ],
    events: [
      { seq: 1, at: 't1', stageId: 'spec', kind: 'agent', message: '@code-scout [working]: 扫描仓库' },
      { seq: 2, at: 't2', stageId: 'spec', kind: 'agent', message: '@code-scout [done]: 完成检索' },
      { seq: 3, at: 't3', stageId: 'review', kind: 'agent', message: '@pro-verifier [blocked]: 发现 P0 阻塞' },
      { seq: 4, at: 't4', stageId: 'review', kind: 'agent', message: '收回分身 @code-scout' },
      { seq: 5, at: 't5', stageId: 'review', kind: 'agent', message: '@pro-verifier [done]: 复核通过' },
    ],
  };
  const step1 = reconstructPipelineAtScrub(agentReplayState, 1);
  assert.equal(step1.agents.length, 1);
  assert.equal(step1.agents[0].role, 'research');
  assert.equal(step1.agents[0].status, 'working');
  assert.equal(step1.recentAgentId, 'code-scout');

  const step3 = reconstructPipelineAtScrub(agentReplayState, 3);
  assert.equal(step3.agents.length, 2);
  assert.equal(step3.agents.find((a) => a.id === 'pro-verifier')?.status, 'blocked');
  assert.equal(step3.stages.find((s) => s.id === 'review')?.status, 'failed');

  const step4 = reconstructPipelineAtScrub(agentReplayState, 4);
  assert.equal(step4.agents.length, 1);
  assert.equal(step4.agents[0].id, 'pro-verifier');

  // Beat-by-beat verification of the full 7-role 28-beat choreographed demo storyboard
  const fullDemo = buildFullSquadDemoState({ version: 1, runId: 'demo-replay' });
  assert.equal(fullDemo.events.length, 28);
  const atBlocked = reconstructPipelineAtScrub(fullDemo, 19);
  assert.equal(atBlocked.agents.find((a) => a.id === 'pro-verifier')?.status, 'blocked');
  assert.equal(atBlocked.stages.find((s) => s.id === 'review')?.status, 'failed');
  assert.equal(atBlocked.stages.find((s) => s.id === 'verify')?.status, 'done');

  const atHotfix = reconstructPipelineAtScrub(fullDemo, 20);
  assert.equal(atHotfix.agents.find((a) => a.id === 'core-author')?.status, 'working');
  assert.equal(atHotfix.stages.find((s) => s.id === 'implement')?.status, 'running');

  const atReverifyDone = reconstructPipelineAtScrub(fullDemo, 24);
  assert.equal(atReverifyDone.stages.find((s) => s.id === 'verify')?.status, 'done');

  const atReviewDone = reconstructPipelineAtScrub(fullDemo, 27);
  assert.equal(atReviewDone.stages.find((s) => s.id === 'verify')?.status, 'done');
  assert.equal(atReviewDone.stages.find((s) => s.id === 'review')?.status, 'done');
  assert.equal(atReviewDone.agents.filter((a) => a.status === 'done').length, 6);
});

test('groupAgentsByIsland excludes coordinator, handles waiting/empty/fallback groups', () => {
  assert.deepEqual(groupAgentsByIsland([]), []);
  const islands = groupAgentsByIsland([
    { id: 'coord', name: 'coord', role: 'coordinator', group: 'root', status: 'working', updatedAt: '' },
    { id: 'a1', name: 'a1', role: 'author', group: '编码组', status: 'done', updatedAt: '' },
    { id: 'a2', name: 'a2', role: 'docs', group: '编码组', status: 'done', updatedAt: '' },
    { id: 'v1', name: 'v1', role: 'verifier', group: '验收组', status: 'working', updatedAt: '' },
    { id: 'b1', name: 'b1', role: 'tester', group: '阻塞组', status: 'blocked', updatedAt: '' },
    { id: 'b2', name: 'b2', role: 'author', group: '阻塞组', status: 'working', updatedAt: '' },
    { id: 'w1', name: 'w1', role: 'docs', group: '  ', status: 'done', updatedAt: '' },
    { id: 'w2', name: 'w2', role: 'author', group: '', status: 'waiting', updatedAt: '' },
  ]);
  assert.equal(islands.length, 4);
  assert.equal(islands[0].groupName, '编码组');
  assert.equal(islands[0].status, 'done');
  assert.equal(islands[0].doneCount, 2);
  assert.equal(islands[1].status, 'working');
  assert.equal(islands[2].status, 'blocked');
  assert.equal(islands[3].groupName, '并行工作区');
  assert.equal(islands[3].status, 'waiting');
});

test('deriveUnifiedAgents synthesizes single stage agent when no parallel workers exist', () => {
  const baseState = {
    version: 1,
    runId: 'r',
    title: 't',
    tier: 1,
    updatedAt: 'u',
    stages: [
      { id: 'spec', label: '需求 spec', status: 'done' },
      { id: 'review', label: '评审 review', status: 'running', summary: 'checking' },
    ],
    agents: [],
    events: [],
    screenshots: [],
    findings: [],
  };
  const snap = reconstructPipelineAtScrub(baseState, null);
  const single = deriveUnifiedAgents(baseState, snap);
  assert.equal(single.isSyntheticSingle, true);
  assert.equal(single.agents.length, 1);
  assert.equal(single.agents[0].role, 'verifier');
  assert.equal(single.agents[0].status, 'working');

  const multiState = {
    ...baseState,
    agents: [{ id: 'a1', name: 'a1', role: 'author', group: 'G1', status: 'done', updatedAt: '' }],
  };
  const multiSnap = reconstructPipelineAtScrub(multiState, null);
  const multi = deriveUnifiedAgents(multiState, multiSnap);
  assert.equal(multi.isSyntheticSingle, false);
  assert.equal(multi.agents.length, 1);
  assert.equal(multi.agents[0].id, 'a1');
});

test('computeCloudFormationLayout keeps 1..5 islands and multi-clone clouds non-overlapping and in-bounds', () => {
  for (const islandCount of [1, 2, 3, 4, 5]) {
    const islands = Array.from({ length: islandCount }, (_, idx) => ({
      groupName: `组-${idx + 1}`,
      agents: Array.from({ length: idx === 0 ? 4 : 2 }, (__, j) => ({
        id: `a-${idx}-${j}`,
        name: `worker-${idx}-${j}`,
        role: 'author',
        group: `组-${idx + 1}`,
        status: 'working',
        updatedAt: '',
      })),
      doneCount: 0,
      totalCount: idx === 0 ? 4 : 2,
      status: 'working',
    }));

    const layout = computeCloudFormationLayout(islands);
    for (let i = 0; i < layout.islands.length; i += 1) {
      const a = layout.islands[i];
      assert.ok(a.cx - a.width / 2 >= 0, `left bound clipped for island ${i} (count=${islandCount})`);
      assert.ok(a.cx + a.width / 2 <= layout.viewWidth, `right bound clipped for island ${i} (count=${islandCount})`);
      assert.ok(a.cy - a.height / 2 >= 0, `top bound clipped for island ${i}`);
      assert.ok(a.cy + a.height / 2 + 28 < layout.coordinator.y - 36, `island ${i} overlaps coordinator`);

      for (let k = i + 1; k < layout.islands.length; k += 1) {
        const b = layout.islands[k];
        const sepX = Math.abs(a.cx - b.cx) >= (a.width + b.width) / 2 + 4;
        const sepY = Math.abs(a.cy - b.cy) >= (a.height + b.height) / 2 + 28;
        assert.ok(sepX || sepY, `islands ${i} and ${k} overlap (count=${islandCount})`);
      }

      // Clones on distinct rows inside the same cloud must have >= 130px vertical clearance
      for (let c1 = 0; c1 < a.cloneOffsets.length; c1 += 1) {
        for (let c2 = c1 + 1; c2 < a.cloneOffsets.length; c2 += 1) {
          const p1 = a.cloneOffsets[c1];
          const p2 = a.cloneOffsets[c2];
          if (Math.abs(p1.dx - p2.dx) < 80) {
            assert.ok(
              Math.abs(p1.dy - p2.dy) >= 130,
              `clones ${c1} and ${c2} vertically overlap inside island ${i}`,
            );
          }
        }
      }
    }
  }
});

test('parseTimelineEvent and buildStageTimelineGroups group by stage, strip raw syntax, and deduplicate', () => {
  const agents = [
    {
      id: 'qa-tester',
      name: 'qa-tester',
      role: 'tester',
      group: '验证与评审',
      status: 'done',
      task: '复跑校验',
      updatedAt: 't2',
    },
    {
      id: 'pro-verifier',
      name: 'pro-verifier',
      role: 'verifier',
      group: '验证与评审',
      status: 'working',
      task: '独立只读审查',
      updatedAt: 't4',
    },
  ];
  const agentMap = new Map(agents.map((a) => [a.id, a]));

  const parsedAgent = parseTimelineEvent(
    {
      seq: 16,
      at: '2026-12-01T07:17:22.000Z',
      stageId: 'review',
      kind: 'agent',
      message: '@pro-verifier [working]: 正在核验 pitfalls.md 无损性',
    },
    agentMap,
  );
  assert.equal(parsedAgent.actor, 'pro-verifier');
  assert.equal(parsedAgent.actorRole, 'verifier');
  assert.equal(parsedAgent.text, '正在核验 pitfalls.md 无损性');

  const parsedStage = parseTimelineEvent(
    {
      seq: 14,
      at: '2026-12-01T07:17:19.000Z',
      stageId: 'verify',
      kind: 'stage',
      message: '[verify] done: SKILL.md 降至 20,992B，agy 截断警告已清零',
    },
    agentMap,
  );
  assert.equal(parsedStage.actor, undefined);
  assert.equal(parsedStage.text, 'SKILL.md 降至 20,992B，agy 截断警告已清零');

  const stages = [
    { id: 'spec', label: '需求 spec', status: 'done', summary: '定位超限 262B 根因', updatedAt: 't0' },
    { id: 'plan', label: '计划 plan', status: 'pending' },
    { id: 'implement', label: '实现 implement', status: 'done', summary: '抽离 pitfalls.md', updatedAt: 't1' },
    { id: 'verify', label: '验证 verify', status: 'done', summary: '校验全绿', updatedAt: 't3' },
    { id: 'review', label: '评审 review', status: 'running', summary: '只读核验中', updatedAt: 't4' },
    { id: 'deliver', label: '交付 deliver', status: 'pending' },
  ];
  const events = [
    { seq: 11, at: 't1', stageId: 'verify', kind: 'stage', message: '[verify] running: 派发测试分身' },
    { seq: 12, at: 't2', stageId: 'verify', kind: 'agent', message: '@qa-tester [done]: SKILL.md 降至 20,992B' },
    { seq: 13, at: 't3', stageId: 'verify', kind: 'stage', message: '[verify] done: SKILL.md 降至 20,992B' },
    { seq: 14, at: 't4', stageId: 'review', kind: 'agent', message: '@pro-verifier [working]: 核验 pitfalls.md 8 条无损' },
  ];

  const groups = buildStageTimelineGroups(stages, agents, events);
  // Pending stages with zero events (plan, deliver) are excluded
  assert.deepEqual(
    groups.map((g) => g.stageId),
    ['review', 'verify', 'implement', 'spec'],
  );
  // Running stage surfaces first
  assert.equal(groups[0].statusText, '进行中');
  assert.equal(groups[0].primaryAgent?.id, 'pro-verifier');
  assert.equal(groups[0].headline, '核验 pitfalls.md 8 条无损');

  // Verify stage deduplicated identical seq 12 and seq 13 messages -> 2 unique entries
  const verifyGroup = groups[1];
  assert.equal(verifyGroup.statusText, '已通过');
  assert.equal(verifyGroup.entries.length, 2);
  assert.equal(verifyGroup.headline, 'SKILL.md 降至 20,992B');
  assert.equal(verifyGroup.primaryAgent?.id, 'qa-tester');
  assert.equal(verifyGroup.entries[0].actorId, 'qa-tester');

  // id !== name resolution + multi-agent stage entries preserve distinct actorId
  const aliasedAgents = [
    { id: 'worker-a', name: '前端分身', role: 'author', group: '实现', status: 'done', updatedAt: 't1' },
    { id: 'worker-b', name: '文档分身', role: 'docs', group: '实现', status: 'done', updatedAt: 't2' },
  ];
  const aliasedGroups = buildStageTimelineGroups(
    [{ id: 'implement', label: '实现 implement', status: 'done', updatedAt: 't2' }],
    aliasedAgents,
    [
      { seq: 1, at: 't1', stageId: 'implement', kind: 'agent', message: '@worker-a [done]: 完成核心代码' },
      { seq: 2, at: 't2', stageId: 'implement', kind: 'agent', message: '@worker-b [done]: 同步 README 文档' },
    ],
  );
  assert.equal(aliasedGroups[0].primaryAgent?.id, 'worker-b');
  assert.equal(aliasedGroups[0].primaryAgent?.name, '文档分身');
  assert.ok(aliasedGroups[0].entries.some((e) => e.actorId === 'worker-a'));

  // Full 7-role demo at beat 20: failed review and running implement both surface at the top
  const fullDemo = buildFullSquadDemoState({ version: 1, runId: 'demo-st' });
  const snap20 = reconstructPipelineAtScrub(fullDemo, 20);
  const groups20 = buildStageTimelineGroups(snap20.stages, snap20.agents, snap20.visibleEvents);
  assert.ok(['implement', 'review'].includes(groups20[0].stageId));
  assert.ok(['implement', 'review'].includes(groups20[1].stageId));

  // Full completed demo: deliver surfaces first (idx 0)
  const snapLive = reconstructPipelineAtScrub(fullDemo, null);
  const groupsLive = buildStageTimelineGroups(snapLive.stages, snapLive.agents, snapLive.visibleEvents);
  assert.equal(groupsLive[0].stageId, 'deliver');
});
