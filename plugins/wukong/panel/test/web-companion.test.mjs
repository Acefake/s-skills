import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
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
let resolveBrowserLaunchCommand;
let launchLocalBrowser;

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
  resolveBrowserLaunchCommand = webMod.resolveBrowserLaunchCommand;
  launchLocalBrowser = webMod.launchLocalBrowser;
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
    assert.ok(htmlText.includes('data-wp-transport="http"'));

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

test('resolveBrowserLaunchCommand selects standalone --app window, honors WUKONG_PANEL_BROWSER, and falls back safely', async () => {
  assert.equal(resolveBrowserLaunchCommand('https://example.com/'), null);
  assert.equal(resolveBrowserLaunchCommand('http://127.0.0.1:8080/evil'), null);
  assert.deepEqual(await launchLocalBrowser('https://example.com/'), {
    launched: false,
    error: 'Refused to open non-loopback URL',
  });

  // Real filesystem directory (like a macOS .app folder) must NOT be treated as executable file
  assert.equal(
    resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
      platform: 'win32',
      env: { WUKONG_PANEL_BROWSER: tmpRoot },
    })?.cmd === tmpRoot,
    false,
  );

  const winEdge = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
  const customBrowser = 'D:\\Browsers\\custom-chrome.exe';

  const edgeCmd = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'win32',
    env: { 'ProgramFiles(x86)': 'C:\\Program Files (x86)' },
    exists: (p) => p === winEdge,
  });
  assert.deepEqual(edgeCmd, {
    cmd: winEdge,
    args: ['--app=http://127.0.0.1:4321/', '--window-size=560,920'],
    mode: 'app-window',
  });

  const overrideCmd = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'win32',
    env: {
      WUKONG_PANEL_BROWSER: customBrowser,
      'ProgramFiles(x86)': 'C:\\Program Files (x86)',
    },
    exists: (p) => p === customBrowser || p === winEdge,
  });
  assert.deepEqual(overrideCmd, {
    cmd: customBrowser,
    args: ['--app=http://127.0.0.1:4321/', '--window-size=560,920'],
    mode: 'app-window',
  });

  // Relative or missing WUKONG_PANEL_BROWSER falls back cleanly
  const relIgnored = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'win32',
    env: { WUKONG_PANEL_BROWSER: 'relative\\evil.exe' },
    exists: () => false,
  });
  assert.deepEqual(relIgnored, {
    cmd: 'rundll32.exe',
    args: ['url.dll,FileProtocolHandler', 'http://127.0.0.1:4321/'],
    mode: 'browser',
  });

  const macChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  const macCmd = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'darwin',
    env: { WUKONG_PANEL_BROWSER: '/nonexistent/browser' },
    exists: (p) => p === macChrome,
  });
  assert.deepEqual(macCmd, {
    cmd: macChrome,
    args: ['--app=http://127.0.0.1:4321/', '--window-size=560,920'],
    mode: 'app-window',
  });

  const linuxEdge = '/usr/bin/microsoft-edge';
  const linuxApp = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'linux',
    env: {},
    exists: (p) => p === linuxEdge,
  });
  assert.deepEqual(linuxApp, {
    cmd: linuxEdge,
    args: ['--app=http://127.0.0.1:4321/', '--window-size=560,920'],
    mode: 'app-window',
  });

  const linuxFallback = resolveBrowserLaunchCommand('http://127.0.0.1:4321/', {
    platform: 'linux',
    env: {},
    exists: () => false,
  });
  assert.deepEqual(linuxFallback, {
    cmd: 'xdg-open',
    args: ['http://127.0.0.1:4321/'],
    mode: 'browser',
  });
});
