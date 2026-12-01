import assert from 'node:assert/strict';
import { promises as fs } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const serverScript = path.join(rootDir, 'dist', 'server.mjs');
const ONE_PIXEL_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
);

let tmpDir = '';
let client;
let transport;

before(async () => {
  tmpDir = await fs.mkdtemp(path.join(os.tmpdir(), 'wukong-panel-mcp-'));
  transport = new StdioClientTransport({
    command: process.execPath,
    args: [serverScript, `--data-dir=${tmpDir}`],
    stderr: 'pipe',
  });
  client = new Client({ name: 'wukong-panel-test-client', version: '0.1.0' });
  await client.connect(transport);
});

after(async () => {
  await client?.close();
  await transport?.close();
  if (tmpDir) {
    await fs.rm(tmpDir, { recursive: true, force: true });
  }
});

test('resources/list and resources/read serve self-contained MCP App HTML', async () => {
  const listed = await client.listResources();
  const res = listed.resources.find((r) => r.uri === 'ui://wukong-panel/app.html');
  assert.ok(res, 'ui://wukong-panel/app.html must be listed');
  assert.equal(res.mimeType, 'text/html;profile=mcp-app');

  const read = await client.readResource({ uri: 'ui://wukong-panel/app.html' });
  const item = read.contents[0];
  assert.ok(item && 'text' in item);
  assert.equal(item.mimeType, 'text/html;profile=mcp-app');
  assert.ok(item.text.length > 1000 && item.text.length < 2 * 1024 * 1024);
  assert.equal(
    /<(?:script|link)[^>]+(?:src|href)\s*=\s*["']https?:\/\//i.test(item.text),
    false,
    'built HTML must have zero external script/stylesheet URLs',
  );
});

test('tools/list exposes all 9 tools with exact Antigravity _meta', async () => {
  const { tools } = await client.listTools();
  const byName = new Map(tools.map((t) => [t.name, t]));
  assert.equal(byName.size, 9);

  const openTool = byName.get('wukong_panel_open');
  assert.ok(openTool);
  assert.equal(openTool._meta?.ui?.resourceUri, 'ui://wukong-panel/app.html');
  assert.deepEqual(openTool._meta?.['com.google.antigravity/ui']?.entrypoints, [
    { type: 'aux_pane', title: 'Wukong Panel' },
    { type: 'global', title: 'Wukong Panel' },
  ]);

  // Data sync tools must NOT declare _meta.ui.resourceUri (otherwise chat stream spams inline iframes)
  for (const syncToolName of [
    'wukong_panel_stage',
    'wukong_panel_agent',
    'wukong_panel_screenshot',
    'wukong_panel_finding',
  ]) {
    const tool = byName.get(syncToolName);
    assert.ok(tool, `${syncToolName} missing`);
    assert.equal(tool._meta?.ui?.resourceUri, undefined);
    assert.equal(tool._meta?.['ui/resourceUri'], undefined);
  }

  for (const appToolName of [
    'panel_get_state',
    'panel_get_screenshot',
    'panel_set_finding_status',
    'panel_demo_action',
  ]) {
    const tool = byName.get(appToolName);
    assert.ok(tool, `${appToolName} missing`);
    assert.deepEqual(tool._meta?.ui?.visibility, ['app']);
  }
});

test('end-to-end pipeline, screenshot lazy-load, finding lifecycle, error paths, and demo actions', async () => {
  // 1. Entrypoint open with omitted arguments (as Antigravity entrypoint launches send {})
  const openRes = await client.callTool({ name: 'wukong_panel_open' });
  assert.equal(openRes.isError, undefined);
  const v0 = openRes.structuredContent.state.version;

  // 2. Stage update
  const stageRes = await client.callTool({
    name: 'wukong_panel_stage',
    arguments: {
      title: '集成测试流水线',
      tier: 2,
      stageId: 'verify',
      status: 'running',
      summary: '执行端到端与截图采集',
    },
  });
  assert.equal(stageRes.structuredContent.state.title, '集成测试流水线');
  assert.equal(stageRes.structuredContent.state.version, v0 + 1);

  // 3. Screenshot attachment (must NOT inline base64 in model result)
  const shotPath = path.join(tmpDir, 'evidence.png');
  await fs.writeFile(shotPath, ONE_PIXEL_PNG);
  const shotRes = await client.callTool({
    name: 'wukong_panel_screenshot',
    arguments: {
      stageId: 'verify',
      title: '测试像素图',
      filePath: shotPath,
      role: 'evidence',
    },
  });
  assert.equal(JSON.stringify(shotRes).includes('data:image/png;base64'), false);
  const shotId = shotRes.structuredContent.screenshot.id;

  // 4. App-only screenshot lazy load
  const loadedShot = await client.callTool({
    name: 'panel_get_screenshot',
    arguments: { id: shotId },
  });
  assert.equal(loadedShot.structuredContent.ok, true);
  assert.ok(loadedShot.structuredContent.dataUrl.startsWith('data:image/png;base64,'));

  // 5. Error paths: missing screenshot & unknown finding ID return isError: true
  const badShot = await client.callTool({
    name: 'wukong_panel_screenshot',
    arguments: {
      stageId: 'verify',
      title: '不存在',
      filePath: path.join(tmpDir, 'missing.png'),
    },
  });
  assert.equal(badShot.isError, true);

  const badFindingStatus = await client.callTool({
    name: 'panel_set_finding_status',
    arguments: { id: 'F-999', status: 'fixed' },
  });
  assert.equal(badFindingStatus.isError, true);

  // 6. Finding upsert + status persistence
  const findingRes = await client.callTool({
    name: 'wukong_panel_finding',
    arguments: {
      severity: 'P0',
      title: '缺少并发保护',
      detail: '触发条件与后果',
      filePath: path.join(rootDir, 'src', 'store.ts'),
      lineStart: 10,
      lineEnd: 20,
    },
  });
  assert.equal(findingRes.structuredContent.verdict.code, 'block');
  const findingId = findingRes.structuredContent.finding.id;

  const fixedRes = await client.callTool({
    name: 'panel_set_finding_status',
    arguments: { id: findingId, status: 'fixed' },
  });
  assert.equal(fixedRes.structuredContent.verdict.code, 'mergeable');

  // 7. Polling unchanged vs changed
  const curVer = fixedRes.structuredContent.state.version;
  const pollSame = await client.callTool({
    name: 'panel_get_state',
    arguments: { sinceVersion: curVer },
  });
  assert.equal(pollSame.structuredContent.unchanged, true);

  const pollDiff = await client.callTool({
    name: 'panel_get_state',
    arguments: { sinceVersion: curVer - 1 },
  });
  assert.equal(pollDiff.structuredContent.unchanged, false);
  assert.equal(pollDiff.structuredContent.state.version, curVer);

  // 8. Multi-agent sync + error paths + remove
  const agentBad = await client.callTool({
    name: 'wukong_panel_agent',
    arguments: { id: 'verifier' },
  });
  assert.equal(agentBad.isError, true);

  const agentBlankId = await client.callTool({
    name: 'wukong_panel_agent',
    arguments: { id: '   ', status: 'working' },
  });
  assert.equal(agentBlankId.isError, true);

  const agentMissingRemove = await client.callTool({
    name: 'wukong_panel_agent',
    arguments: { id: 'nonexistent-worker', remove: true },
  });
  assert.equal(agentMissingRemove.isError, true);

  const agentRes = await client.callTool({
    name: 'wukong_panel_agent',
    arguments: {
      id: 'verifier',
      role: 'verifier',
      group: '独立评审与验证',
      status: 'working',
      message: '正在跑全量门禁',
    },
  });
  assert.equal(agentRes.isError, undefined);
  assert.equal(agentRes.structuredContent.state.agents.length, 1);

  const agentDel = await client.callTool({
    name: 'wukong_panel_agent',
    arguments: { id: 'verifier', remove: true },
  });
  assert.equal(agentDel.structuredContent.removed, true);
  assert.equal(agentDel.structuredContent.state.agents.length, 0);

  // 9. Demo load & reset (full 6-worker-role choreography)
  const demoRes = await client.callTool({
    name: 'panel_demo_action',
    arguments: { action: 'load' },
  });
  assert.equal(demoRes.structuredContent.state.screenshots.length, 3);
  assert.equal(demoRes.structuredContent.state.findings.length, 3);
  assert.equal(demoRes.structuredContent.state.agents.length, 6);

  const resetRes = await client.callTool({
    name: 'panel_demo_action',
    arguments: { action: 'reset' },
  });
  assert.equal(resetRes.structuredContent.state.screenshots.length, 0);
  assert.equal(resetRes.structuredContent.state.findings.length, 0);
  assert.equal(resetRes.structuredContent.state.agents.length, 0);
});

test('corrupted state.json recovers cleanly over stdio without polluting stdout', async () => {
  const badDir = await fs.mkdtemp(path.join(os.tmpdir(), 'wukong-panel-corrupt-'));
  await fs.writeFile(path.join(badDir, 'state.json'), '{broken', 'utf-8');
  const t2 = new StdioClientTransport({
    command: process.execPath,
    args: [serverScript, '--data-dir=', `--data-dir=${badDir}`],
    stderr: 'pipe',
  });
  const c2 = new Client({ name: 'wukong-panel-corrupt-client', version: '0.1.0' });
  try {
    await c2.connect(t2);
    const res = await c2.callTool({ name: 'wukong_panel_open', arguments: {} });
    assert.equal(res.isError, undefined);
    assert.equal(res.structuredContent.state.stages.length, 6);
  } finally {
    await c2.close();
    await t2.close();
    await fs.rm(badDir, { recursive: true, force: true });
  }
});
