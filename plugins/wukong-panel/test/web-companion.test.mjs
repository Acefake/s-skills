import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { promises as fs } from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { after, before, test } from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';
import esbuild from 'esbuild';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const serverScript = path.join(rootDir, 'dist', 'server.mjs');
const appHtmlPath = path.join(rootDir, 'dist', 'app.html');

let tmpRoot = '';
let PanelStore;
let startWebCompanion;

before(async () => {
  tmpRoot = await fs.mkdtemp(path.join(os.tmpdir(), 'wukong-panel-web-'));
  const bundlePath = path.join(tmpRoot, 'web-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'web-companion.ts')],
    outfile: bundlePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const storePath = path.join(tmpRoot, 'store-bundle.mjs');
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'store.ts')],
    outfile: storePath,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
  });
  const webMod = await import(pathToFileURL(bundlePath).href);
  const storeMod = await import(pathToFileURL(storePath).href);
  startWebCompanion = webMod.startWebCompanion;
  PanelStore = storeMod.PanelStore;
});

after(async () => {
  if (tmpRoot) {
    await fs.rm(tmpRoot, { recursive: true, force: true });
  }
});

test('web companion serves app.html with CSP, handles state/SSE/screenshots, and enforces CSRF & Host checks', async () => {
  const dir = path.join(tmpRoot, 'direct');
  const store = new PanelStore(dir);
  const handle = await startWebCompanion({
    store,
    appHtmlPath,
    port: 0,
  });

  try {
    assert.match(handle.url, /^http:\/\/127\.0\.0\.1:\d+\/$/);

    // 1. Serves self-contained HTML with strict CSP & anti-clickjacking headers
    const htmlRes = await fetch(handle.url);
    assert.equal(htmlRes.status, 200);
    const csp = htmlRes.headers.get('content-security-policy') ?? '';
    assert.match(csp, /default-src 'none'/);
    assert.match(csp, /frame-ancestors 'none'/);
    assert.equal(htmlRes.headers.get('x-frame-options'), 'DENY');
    const htmlText = await htmlRes.text();
    assert.ok(htmlText.includes('<title>Wukong Panel</title>'));

    // 1b. Non-loopback Host header rejected with 403 (DNS rebinding guard)
    const badHostStatus = await new Promise((resolve, reject) => {
      const req = http.request(
        {
          hostname: '127.0.0.1',
          port: handle.port,
          path: '/api/state',
          method: 'GET',
          headers: { Host: 'evil.example:80' },
        },
        (res) => {
          res.resume();
          resolve(res.statusCode);
        },
      );
      req.on('error', reject);
      req.end();
    });
    assert.equal(badHostStatus, 403);

    // 1c. Oversized POST body (> 64 KiB) returns clean HTTP 413 instead of resetting socket
    const oversizedStatus = await new Promise((resolve, reject) => {
      const body = JSON.stringify({ action: 'load', pad: 'x'.repeat(70 * 1024) });
      const req = http.request(
        {
          hostname: '127.0.0.1',
          port: handle.port,
          path: '/api/demo',
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Wukong-Panel': '1',
            'Content-Length': Buffer.byteLength(body),
          },
        },
        (res) => {
          res.resume();
          resolve(res.statusCode);
        },
      );
      req.on('error', reject);
      req.write(body);
      req.end();
    });
    assert.equal(oversizedStatus, 413);

    // 2. CSRF protection on POST endpoints
    const noHeader = await fetch(`${handle.url}api/demo`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action: 'load' }),
    });
    assert.equal(noHeader.status, 403);

    const badOrigin = await fetch(`${handle.url}api/demo`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
        Origin: 'https://evil.example',
      },
      body: JSON.stringify({ action: 'load' }),
    });
    assert.equal(badOrigin.status, 403);

    // 3. Valid POST /api/demo loads full 7-role storyboard
    const demoRes = await fetch(`${handle.url}api/demo`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
      },
      body: JSON.stringify({ action: 'load' }),
    });
    assert.equal(demoRes.status, 200);
    const demoBody = await demoRes.json();
    assert.equal(demoBody.state.agents.length, 6);

    // 4. GET /api/state supports unchanged sinceVersion
    const sameRes = await fetch(`${handle.url}api/state?sinceVersion=${demoBody.state.version}`);
    const sameBody = await sameRes.json();
    assert.equal(sameBody.unchanged, true);

    // 5. GET /api/screenshot loads registered ID and rejects traversal
    const shotRes = await fetch(`${handle.url}api/screenshot?id=S-001`);
    assert.equal(shotRes.status, 200);
    const shotBody = await shotRes.json();
    assert.equal(shotBody.ok, true);
    assert.ok(shotBody.dataUrl.startsWith('data:image/svg+xml;base64,'));

    const badShot = await fetch(`${handle.url}api/screenshot?id=../secret.png`);
    assert.equal(badShot.status, 404);

    // 6. POST /api/finding-status persists status change
    const statusRes = await fetch(`${handle.url}api/finding-status`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
      },
      body: JSON.stringify({ id: 'F-002', status: 'fixed' }),
    });
    assert.equal(statusRes.status, 200);
    const statusBody = await statusRes.json();
    assert.equal(statusBody.verdict.code, 'mergeable');

    // 7. SSE /api/events pushes real-time update when store mutates
    const sseReceived = await new Promise((resolve, reject) => {
      const req = http.get(`${handle.url}api/events`, (res) => {
        assert.equal(res.statusCode, 200);
        let buf = '';
        let triggered = false;
        res.on('data', (chunk) => {
          buf += chunk.toString('utf-8');
          if (!triggered && buf.includes('event: state')) {
            triggered = true;
            void store.upsertAgent({
              id: 'codex-runner',
              role: 'planner',
              group: 'Codex 实测',
              status: 'working',
              message: '实时 SSE 推送验证',
            });
          }
          if (buf.includes('codex-runner')) {
            req.destroy();
            resolve(buf);
          }
        });
      });
      req.on('error', (err) => {
        if (err.code !== 'ECONNRESET') reject(err);
      });
      setTimeout(() => {
        req.destroy();
        reject(new Error('SSE timeout waiting for codex-runner update'));
      }, 4000);
    });
    assert.ok(String(sseReceived).includes('codex-runner'));
  } finally {
    await handle.close();
  }
});

test('stdio MCP server with --web exposes live browser companion URL via wukong_panel_open', async () => {
  const dataDir = path.join(tmpRoot, 'mcp-web');
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [serverScript, `--data-dir=${dataDir}`, '--web'],
    stderr: 'pipe',
  });
  const client = new Client({ name: 'codex-sim-client', version: '0.1.0' });
  try {
    await client.connect(transport);
    const openRes = await client.callTool({
      name: 'wukong_panel_open',
      arguments: { loadDemo: true },
    });
    assert.equal(openRes.isError, undefined);
    const webUrl = openRes.structuredContent.webUrl;
    assert.match(webUrl, /^http:\/\/127\.0\.0\.1:\d+\/$/);

    const stateRes = await fetch(`${webUrl}api/state`);
    assert.equal(stateRes.status, 200);
    const body = await stateRes.json();
    assert.equal(body.state.agents.length, 6);
  } finally {
    await client.close();
    await transport.close();
  }
});

test('stdio MCP server falls back to an ephemeral port when --web-port hits EADDRINUSE', async () => {
  const blocker = net.createServer();
  await new Promise((resolve, reject) => {
    blocker.once('error', reject);
    blocker.listen(0, '127.0.0.1', () => resolve());
  });
  const occupiedPort = blocker.address().port;

  const dataDir = path.join(tmpRoot, 'mcp-web-eaddrinuse');
  const transport = new StdioClientTransport({
    command: process.execPath,
    args: [serverScript, `--data-dir=${dataDir}`, `--web-port=${occupiedPort}`],
    stderr: 'pipe',
  });
  const client = new Client({ name: 'eaddrinuse-client', version: '0.1.0' });
  try {
    await client.connect(transport);
    const openRes = await client.callTool({ name: 'wukong_panel_open', arguments: {} });
    assert.equal(openRes.isError, undefined);
    const webUrl = openRes.structuredContent.webUrl;
    assert.match(webUrl, /^http:\/\/127\.0\.0\.1:\d+\/$/);
    const fallbackPort = Number(new URL(webUrl).port);
    assert.notEqual(fallbackPort, occupiedPort);

    const stateRes = await fetch(`${webUrl}api/state`);
    assert.equal(stateRes.status, 200);
  } finally {
    await client.close();
    await transport.close();
    await new Promise((resolve) => blocker.close(() => resolve()));
  }
});

test(
  'setup_codex.ps1 is idempotent on empty config.toml and paths containing $',
  { skip: process.platform !== 'win32' },
  async () => {
    const codexHome = path.join(tmpRoot, 'codex-$1-home');
    await fs.mkdir(codexHome, { recursive: true });
    const configPath = path.join(codexHome, 'config.toml');
    await fs.writeFile(configPath, '', 'utf-8');

    const setupScript = path.join(rootDir, 'scripts', 'setup_codex.ps1');
    execFileSync(
      'powershell',
      ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', setupScript, '-CodexHome', codexHome],
      { stdio: 'pipe' },
    );
    const first = await fs.readFile(configPath, 'utf-8');
    assert.ok(first.includes('[mcp_servers.wukong_panel]'));
    assert.ok(first.includes('$1'));

    // Re-running must be idempotent and never corrupt $1 backreferences
    execFileSync(
      'powershell',
      ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', setupScript, '-CodexHome', codexHome],
      { stdio: 'pipe' },
    );
    const second = await fs.readFile(configPath, 'utf-8');
    assert.equal(second, first);
    assert.equal((second.match(/\[mcp_servers\.wukong_panel\]/g) ?? []).length, 1);
  },
);

test('sidecarMode serves embeddable app.html, enforces X-Sidecar-Token, pushes SSE on disk poll, and syncs external writes', async () => {
  const dataDir = path.join(tmpRoot, 'sidecar-sync');
  const writerStore = new PanelStore(dataDir);
  await writerStore.updateStage({
    stageId: 'spec',
    status: 'running',
    title: 'Sidecar 跨进程同步测试',
    tier: 2,
    summary: '初始阶段',
  });

  const readerStore = new PanelStore(dataDir);
  const handle = await startWebCompanion({
    store: readerStore,
    appHtmlPath,
    port: 0,
    sidecarMode: true,
    sidecarToken: 'secret-tok',
  });

  const controller = new AbortController();
  try {
    const healthRes = await fetch(`${handle.url}health`);
    assert.equal(healthRes.status, 200);
    const health = await healthRes.json();
    assert.equal(health.ok, true);
    assert.equal(health.mode, 'sidecar');

    const htmlRes = await fetch(handle.url);
    assert.equal(htmlRes.status, 200);
    assert.equal(htmlRes.headers.get('x-frame-options'), null);
    assert.ok(!htmlRes.headers.get('content-security-policy')?.includes("frame-ancestors 'none'"));
    const htmlBody = await htmlRes.text();
    assert.ok(htmlBody.includes('data-wp-transport="http"'));

    // Token enforcement on mutating POST routes
    const unauthDemo = await fetch(`${handle.url}api/demo`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Wukong-Panel': '1' },
      body: JSON.stringify({ action: 'load' }),
    });
    assert.equal(unauthDemo.status, 403);

    const wrongTokFinding = await fetch(`${handle.url}api/finding-status`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
        'X-Sidecar-Token': 'wrong-tok',
      },
      body: JSON.stringify({ id: 'F-001', status: 'fixed' }),
    });
    assert.equal(wrongTokFinding.status, 403);

    const validDemo = await fetch(`${handle.url}api/demo`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
        'X-Sidecar-Token': 'secret-tok',
      },
      body: JSON.stringify({ action: 'load' }),
    });
    assert.equal(validDemo.status, 200);
    const demoJson = await validDemo.json();
    const openFinding = demoJson.state.findings[0];
    assert.ok(openFinding);

    const validFinding = await fetch(`${handle.url}api/finding-status`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Wukong-Panel': '1',
        'X-Sidecar-Token': 'secret-tok',
      },
      body: JSON.stringify({ id: openFinding.id, status: 'fixed' }),
    });
    assert.equal(validFinding.status, 200);

    // Verify writerStore (external writer) transparently sees sidecar's write before mutating (no lost update)
    // Open SSE stream BEFORE updating via writerStore, without calling /api/state
    const sseRes = await fetch(`${handle.url}api/events`, { signal: controller.signal });
    assert.equal(sseRes.status, 200);
    const reader = sseRes.body.getReader();
    const decoder = new TextDecoder();
    let sseBuffer = '';

    const waitForEventMatching = async (predicate, timeoutMs = 2500) => {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        const remaining = Math.max(50, deadline - Date.now());
        const readResult = await Promise.race([
          reader.read(),
          new Promise((_, reject) =>
            setTimeout(() => reject(new Error('SSE read timeout')), remaining),
          ),
        ]);
        if (readResult.done) break;
        sseBuffer += decoder.decode(readResult.value, { stream: true });
        if (predicate(sseBuffer)) return sseBuffer;
      }
      throw new Error(`Did not receive matching SSE payload. Buffer tail: ${sseBuffer.slice(-300)}`);
    };

    // Wait for initial SSE snapshot
    await waitForEventMatching((buf) => buf.includes('event: state'));

    // External writer updates stage; 500ms diskPollTimer must broadcast SSE without GET /api/state
    await writerStore.updateStage({
      stageId: 'implement',
      status: 'running',
      summary: 'SSE磁盘轮询推送测试',
    });

    await waitForEventMatching((buf) => buf.includes('SSE磁盘轮询推送测试'));

    // Writer must also still have preserved the finding status set by sidecar
    const latestFromWriter = await writerStore.getState();
    assert.equal(
      latestFromWriter.findings.find((f) => f.id === openFinding.id)?.status,
      'fixed',
    );
  } finally {
    controller.abort();
    await handle.close();
  }
});

test('syncFromDiskIfChanged preserves live state and does not poison cache on transient corrupt JSON', async () => {
  const dataDir = path.join(tmpRoot, 'transient-corrupt');
  const writerStore = new PanelStore(dataDir);
  await writerStore.updateStage({
    stageId: 'spec',
    status: 'running',
    title: '抗损坏状态测试',
    tier: 1,
    summary: '原始有效状态',
  });

  const readerStore = new PanelStore(dataDir);
  const initial = await readerStore.getState();
  assert.equal(initial.title, '抗损坏状态测试');

  // Simulate partial write / corrupt JSON on disk
  await fs.writeFile(readerStore.statePath, '{bad json', 'utf-8');
  const changedOnCorrupt = await readerStore.syncFromDiskIfChanged();
  assert.equal(changedOnCorrupt, false);
  const preserved = await readerStore.getState();
  assert.equal(preserved.title, '抗损坏状态测试');
  assert.equal(preserved.stages.find((s) => s.id === 'spec')?.summary, '原始有效状态');

  // Recover with a valid newer write -> must detect and apply without poisoned stat cache
  await new Promise((r) => setTimeout(r, 25));
  await writerStore.updateStage({
    stageId: 'implement',
    status: 'running',
    summary: '恢复后新写入',
  });
  const changedAfterRecovery = await readerStore.syncFromDiskIfChanged();
  assert.equal(changedAfterRecovery, true);
  const recovered = await readerStore.getState();
  assert.equal(recovered.stages.find((s) => s.id === 'implement')?.summary, '恢复后新写入');
});

test('dist/server.mjs --sidecar prioritizes ANTIGRAVITY_SIDECAR_WEB_PORT, derives plugin_data, and fails fast on EADDRINUSE', async () => {
  const appDataRoot = path.join(tmpRoot, 'agy-appdata');
  const pluginDataDir = path.join(appDataRoot, 'plugin_data', 'wukong-panel');
  const sidecarExecDir = path.join(appDataRoot, 'sidecar_data', 'wukong-panel', 'panel', 'data');
  await fs.mkdir(sidecarExecDir, { recursive: true });

  const seedStore = new PanelStore(pluginDataDir);
  await seedStore.updateStage({
    stageId: 'verify',
    status: 'running',
    title: 'Split-Brain 修复验证',
    tier: 2,
    summary: '来自 plugin_data 的共享状态',
  });

  const allocateFreePort = () =>
    new Promise((resolve, reject) => {
      const srv = net.createServer();
      srv.once('error', reject);
      srv.listen(0, '127.0.0.1', () => {
        const port = srv.address().port;
        srv.close((err) => (err ? reject(err) : resolve(port)));
      });
    });

  const sidecarPort = await allocateFreePort();
  const decoyPort = await allocateFreePort();

  const cleanEnv = { ...process.env };
  delete cleanEnv.WUKONG_PANEL_DATA_DIR;

  const child = spawn(process.execPath, [serverScript, '--sidecar'], {
    env: {
      ...cleanEnv,
      ANTIGRAVITY_SIDECAR_WEB_PORT: String(sidecarPort),
      WUKONG_PANEL_WEB_PORT: String(decoyPort),
      ANTIGRAVITY_EXECUTABLE_DATA_DIR: sidecarExecDir,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  try {
    // Poll /health until ready
    const baseUrl = `http://127.0.0.1:${sidecarPort}`;
    let ready = false;
    for (let i = 0; i < 40; i += 1) {
      if (child.exitCode !== null) break;
      try {
        const res = await fetch(`${baseUrl}/health`);
        if (res.status === 200) {
          ready = true;
          break;
        }
      } catch {
        // retry
      }
      await new Promise((r) => setTimeout(r, 100));
    }
    assert.equal(ready, true, 'Sidecar subprocess did not become healthy on ANTIGRAVITY_SIDECAR_WEB_PORT');

    const stateRes = await fetch(`${baseUrl}/api/state`);
    assert.equal(stateRes.status, 200);
    const stateBody = await stateRes.json();
    assert.equal(stateBody.state.title, 'Split-Brain 修复验证');
    assert.equal(
      stateBody.state.stages.find((s) => s.id === 'verify')?.summary,
      '来自 plugin_data 的共享状态',
    );
  } finally {
    child.kill();
    await new Promise((r) => child.once('exit', r));
  }

  // Occupied ANTIGRAVITY_SIDECAR_WEB_PORT -> fail-fast non-zero exit (no ephemeral fallback)
  const blocker = net.createServer();
  await new Promise((resolve, reject) => {
    blocker.once('error', reject);
    blocker.listen(0, '127.0.0.1', () => resolve());
  });
  const occupiedPort = blocker.address().port;

  const failChild = spawn(process.execPath, [serverScript, '--sidecar'], {
    env: {
      ...cleanEnv,
      ANTIGRAVITY_SIDECAR_WEB_PORT: String(occupiedPort),
      ANTIGRAVITY_EXECUTABLE_DATA_DIR: sidecarExecDir,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  try {
    const exitCode = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Expected fail-fast exit')), 5000);
      failChild.once('exit', (code) => {
        clearTimeout(timer);
        resolve(code);
      });
    });
    assert.notEqual(exitCode, 0);
  } finally {
    failChild.kill();
    await new Promise((resolve) => blocker.close(() => resolve()));
  }
});
