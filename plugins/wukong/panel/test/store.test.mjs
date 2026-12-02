import assert from 'node:assert/strict';
import { promises as fs } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import esbuild from 'esbuild';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ONE_PIXEL_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
);

let tmpRoot = '';
let PanelStore;
let computeReviewVerdict;
let MAX_SCREENSHOT_BYTES;
let MAX_TIMELINE_EVENTS;

before(async () => {
  tmpRoot = await fs.mkdtemp(path.join(os.tmpdir(), 'wukong-panel-store-'));
  const bundlePath = path.join(tmpRoot, 'store-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'store.ts')],
    outfile: bundlePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const typesBundlePath = path.join(tmpRoot, 'types-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'types.ts')],
    outfile: typesBundlePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const storeMod = await import(pathToFileURL(bundlePath).href);
  const typesMod = await import(pathToFileURL(typesBundlePath).href);
  PanelStore = storeMod.PanelStore;
  computeReviewVerdict = typesMod.computeReviewVerdict;
  MAX_SCREENSHOT_BYTES = typesMod.MAX_SCREENSHOT_BYTES;
  MAX_TIMELINE_EVENTS = typesMod.MAX_TIMELINE_EVENTS;
});

after(async () => {
  if (tmpRoot) {
    await fs.rm(tmpRoot, { recursive: true, force: true });
  }
});

test('atomic persistence and reload across store instances', async () => {
  const dir = path.join(tmpRoot, 'persist');
  const s1 = new PanelStore(dir);
  await s1.updateStage({
    title: '测试流水线',
    tier: 2,
    stageId: 'spec',
    status: 'done',
    summary: '完成规格',
  });
  const s2 = new PanelStore(dir);
  const loaded = await s2.getState();
  assert.equal(loaded.title, '测试流水线');
  assert.equal(loaded.tier, 2);
  assert.equal(loaded.stages.find((s) => s.id === 'spec')?.status, 'done');
  assert.equal(loaded.events.length, 1);

  const same = await s2.getStateIfChanged(loaded.version);
  assert.equal(same.unchanged, true);
  assert.equal(same.version, loaded.version);
});

test('concurrent mutations preserve all events and monotonically increment version', async () => {
  const dir = path.join(tmpRoot, 'concurrent');
  const store = new PanelStore(dir);

  const ops = [];
  for (let i = 0; i < 10; i += 1) {
    ops.push(
      store.updateStage({
        stageId: 'implement',
        status: 'running',
        note: `step-${i}`,
      }),
    );
    ops.push(
      store.upsertFinding({
        severity: 'P2',
        title: `finding-${i}`,
        detail: `detail-${i}`,
      }),
    );
  }
  const results = await Promise.all(ops);
  const finalState = await store.getState();

  assert.equal(finalState.events.length, 20);
  assert.equal(finalState.findings.length, 10);
  assert.equal(finalState.version, 21);
  const versions = results
    .map((r) => ('state' in r ? r.state.version : r.version))
    .sort((a, b) => a - b);
  assert.deepEqual(
    versions,
    Array.from({ length: 20 }, (_, i) => i + 2),
  );
});

test('timeline trims oldest events beyond MAX_TIMELINE_EVENTS', async () => {
  const dir = path.join(tmpRoot, 'trim');
  const store = new PanelStore(dir);
  for (let i = 0; i < MAX_TIMELINE_EVENTS + 15; i += 1) {
    await store.updateStage({
      stageId: 'verify',
      status: 'running',
      note: `ev-${i}`,
    });
  }
  const state = await store.getState();
  assert.equal(state.events.length, MAX_TIMELINE_EVENTS);
  assert.equal(state.events[0].seq, 16);
  assert.equal(state.events[state.events.length - 1].seq, MAX_TIMELINE_EVENTS + 15);
});

test('screenshot validation, ID whitelist protection, missing file fallback, and demo SVGs', async () => {
  const dir = path.join(tmpRoot, 'shots');
  await fs.mkdir(dir, { recursive: true });
  const store = new PanelStore(dir);

  const pngPath = path.join(dir, 'ok.png');
  await fs.writeFile(pngPath, ONE_PIXEL_PNG);

  const txtPath = path.join(dir, 'bad.txt');
  await fs.writeFile(txtPath, 'not an image');

  const bigPath = path.join(dir, 'too-big.png');
  await fs.writeFile(bigPath, Buffer.alloc(MAX_SCREENSHOT_BYTES + 1, 1));

  await assert.rejects(() =>
    store.addScreenshot({ stageId: 'verify', title: 'missing', filePath: path.join(dir, 'nope.png') }),
  );
  await assert.rejects(() =>
    store.addScreenshot({ stageId: 'verify', title: 'bad ext', filePath: txtPath }),
  );
  await assert.rejects(() =>
    store.addScreenshot({ stageId: 'verify', title: 'huge', filePath: bigPath }),
  );

  const { entry } = await store.addScreenshot({
    stageId: 'verify',
    title: 'valid png',
    filePath: pngPath,
    group: 'ui',
    role: 'after',
  });
  assert.equal(entry.id, 'S-001');

  const loaded = await store.readScreenshotDataUrl(entry.id);
  assert.equal(loaded.ok, true);
  assert.ok(loaded.dataUrl?.startsWith('data:image/png;base64,'));

  // Unknown ID or path traversal attempt must fail
  const traversal = await store.readScreenshotDataUrl('../ok.png');
  assert.equal(traversal.ok, false);

  // Removing file after registration returns ok: false without throwing
  await fs.unlink(pngPath);
  const missingAfter = await store.readScreenshotDataUrl(entry.id);
  assert.equal(missingAfter.ok, false);

  // Demo built-in SVG data URLs
  const demoState = await store.loadDemo();
  assert.equal(demoState.screenshots.length, 3);
  for (const shot of demoState.screenshots) {
    const svgRes = await store.readScreenshotDataUrl(shot.id);
    assert.equal(svgRes.ok, true);
    assert.ok(svgRes.dataUrl?.startsWith('data:image/svg+xml;base64,'));
  }
});

test('computeReviewVerdict follows ask-review P0/P1/P2 rules', () => {
  const mk = (id, severity, status) => ({
    id,
    severity,
    title: id,
    detail: id,
    status,
    createdAt: '',
    updatedAt: '',
  });

  assert.equal(computeReviewVerdict([mk('F-1', 'P0', 'open'), mk('F-2', 'P1', 'open')]).code, 'block');
  assert.equal(computeReviewVerdict([mk('F-1', 'P0', 'fixed'), mk('F-2', 'P1', 'open')]).code, 'fix_before_merge');
  assert.equal(computeReviewVerdict([mk('F-1', 'P0', 'wontfix'), mk('F-2', 'P2', 'open')]).code, 'mergeable');
  assert.equal(computeReviewVerdict([]).code, 'mergeable');
});

test('corrupted state.json, missing stages normalization, 0-byte/dir checks, ID overwrite, resetBeforeUpdate, and finding preservation', async () => {
  const dir = path.join(tmpRoot, 'edge-cases');
  await fs.mkdir(dir, { recursive: true });

  // 1. Corrupted JSON falls back cleanly
  await fs.writeFile(path.join(dir, 'state.json'), '{broken json', 'utf-8');
  const store1 = new PanelStore(dir);
  const recovered = await store1.getState();
  assert.equal(recovered.stages.length, 6);
  assert.equal(recovered.version, 1);

  // 2. Partial stages array in state.json gets normalized to all 6 standard stages
  await fs.writeFile(
    path.join(dir, 'state.json'),
    JSON.stringify({
      version: 5,
      runId: 'partial-1',
      title: 'partial',
      tier: 2,
      updatedAt: '',
      stages: [{ id: 'spec', label: '需求 spec', status: 'done' }],
      events: [],
      screenshots: [],
      findings: [],
    }),
    'utf-8',
  );
  const store2 = new PanelStore(dir);
  const normalized = await store2.getState();
  assert.equal(normalized.stages.length, 6);
  assert.deepEqual(normalized.agents, []);
  assert.equal(normalized.stages[0].status, 'done');
  assert.equal(normalized.stages[1].id, 'plan');

  // Legacy state without agents supports adding an agent directly
  const { agent: legacyAgent } = await store2.upsertAgent({
    id: 'legacy-worker',
    status: 'working',
  });
  assert.equal(legacyAgent?.id, 'legacy-worker');
  await assert.rejects(() => store2.upsertAgent({ id: '   ', status: 'working' }));

  // 3. 0-byte screenshot and directory path rejected on addScreenshot; truncated to 0-byte detected on read
  const emptyPng = path.join(dir, 'empty.png');
  await fs.writeFile(emptyPng, Buffer.alloc(0));
  await assert.rejects(() =>
    store2.addScreenshot({ stageId: 'verify', title: 'zero', filePath: emptyPng }),
  );
  await assert.rejects(() =>
    store2.addScreenshot({ stageId: 'verify', title: 'dir', filePath: dir }),
  );

  const shotA = path.join(dir, 'a.png');
  const shotB = path.join(dir, 'b.png');
  await fs.writeFile(shotA, ONE_PIXEL_PNG);
  await fs.writeFile(shotB, ONE_PIXEL_PNG);

  await store2.addScreenshot({ id: 'S-001', stageId: 'verify', title: 'first', filePath: shotA });
  await store2.addScreenshot({ id: 'S-001', stageId: 'verify', title: 'replaced', filePath: shotB });
  const afterReplace = await store2.getState();
  assert.equal(afterReplace.screenshots.length, 1);
  assert.equal(afterReplace.screenshots[0].title, 'replaced');

  await fs.writeFile(shotB, Buffer.alloc(0));
  const truncatedRead = await store2.readScreenshotDataUrl('S-001');
  assert.equal(truncatedRead.ok, false);

  // 4. upsertFinding preserves filePath/lineStart/lineEnd when updating status by id
  const { finding } = await store2.upsertFinding({
    severity: 'P1',
    title: 'Missing guard',
    detail: 'Detail',
    filePath: shotA,
    lineStart: 12,
    lineEnd: 24,
  });
  const { finding: updated } = await store2.upsertFinding({
    id: finding.id,
    severity: 'P1',
    title: 'Missing guard',
    detail: 'Fixed detail',
    status: 'fixed',
  });
  assert.equal(updated.filePath, shotA);
  assert.equal(updated.lineStart, 12);
  assert.equal(updated.lineEnd, 24);
  assert.equal(updated.status, 'fixed');

  // 5. Unknown finding ID throws
  await assert.rejects(() => store2.setFindingStatus('F-999', 'fixed'));

  // 6. resetBeforeUpdate clears previous screenshots/findings/events while incrementing version
  const resetState = await store2.updateStage({
    resetBeforeUpdate: true,
    title: 'fresh run',
    tier: 1,
    stageId: 'spec',
    status: 'running',
  });
  assert.equal(resetState.screenshots.length, 0);
  assert.equal(resetState.findings.length, 0);
  assert.equal(resetState.agents.length, 0);
  assert.equal(resetState.events.length, 1);
  assert.ok(resetState.version > afterReplace.version);

  // 7. Agent upsert, partial preservation, remove, and demo agents
  const { agent: createdAgent } = await store2.upsertAgent({
    id: 'protocol-author',
    role: 'author',
    group: '协议修复与文档',
    status: 'working',
    task: 'Fix bugs',
    message: 'Started',
  });
  assert.equal(createdAgent?.group, '协议修复与文档');

  const { agent: doneAgent } = await store2.upsertAgent({
    id: 'protocol-author',
    status: 'done',
    message: '[done] all fixed',
  });
  assert.equal(doneAgent?.role, 'author');
  assert.equal(doneAgent?.group, '协议修复与文档');
  assert.equal(doneAgent?.task, 'Fix bugs');
  assert.equal(doneAgent?.status, 'done');

  const { removed, state: afterRemove } = await store2.upsertAgent({
    id: 'protocol-author',
    remove: true,
  });
  assert.equal(removed, true);
  assert.equal(afterRemove.agents.length, 0);

  await assert.rejects(() => store2.upsertAgent({ id: 'missing-agent', remove: true }));

  const demo = await store2.loadDemo();
  assert.equal(demo.agents.length, 6);
  const demoRoles = new Set(demo.agents.map((a) => a.role));
  for (const role of ['research', 'planner', 'author', 'docs', 'tester', 'verifier']) {
    assert.ok(demoRoles.has(role), `demo should include role ${role}`);
  }

  // 8. F-002: worker whose mapped stage is still pending attaches to current active stage (not phantom deliver row)
  await store2.updateStage({
    resetBeforeUpdate: true,
    title: 'docs stage mapping',
    tier: 1,
    stageId: 'implement',
    status: 'running',
    summary: '实现中',
  });
  const { state: docsEarlyState } = await store2.upsertAgent({
    id: 'docs-auditor',
    role: 'docs',
    status: 'working',
    message: '实现期间顺手核对文档',
  });
  assert.equal(docsEarlyState.events[docsEarlyState.events.length - 1].stageId, 'implement');

  // When explicit stageId is provided, it overrides automatic stage resolution
  const { state: explicitStageState } = await store2.upsertAgent({
    id: 'docs-auditor',
    role: 'docs',
    stageId: 'spec',
    status: 'done',
    message: '显式归属 spec',
  });
  assert.equal(explicitStageState.events[explicitStageState.events.length - 1].stageId, 'spec');

  // Once deliver is running, docs defaults back to deliver
  await store2.updateStage({ stageId: 'implement', status: 'done' });
  await store2.updateStage({ stageId: 'deliver', status: 'running' });
  const { state: docsDeliverState } = await store2.upsertAgent({
    id: 'docs-auditor',
    role: 'docs',
    status: 'done',
    message: '交付归档完成',
  });
  assert.equal(docsDeliverState.events[docsDeliverState.events.length - 1].stageId, 'deliver');
});
