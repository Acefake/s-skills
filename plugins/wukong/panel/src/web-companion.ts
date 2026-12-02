import { spawn } from 'node:child_process';
import { promises as fs, statSync } from 'node:fs';
import http, { type IncomingMessage, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import path from 'node:path';
import { PanelStore } from './store.js';
import { computeReviewVerdict, type FindingStatus, type PipelineState } from './types.js';

const MAX_APP_HTML_BYTES = 10 * 1024 * 1024;
const MAX_POST_BODY_BYTES = 64 * 1024;
const MAX_SSE_CLIENTS = 16;

const COMPANION_CSP =
  "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";

export interface WebCompanionOptions {
  store: PanelStore;
  appHtmlPath: string;
  port?: number;
}

export interface WebCompanionHandle {
  url: string;
  port: number;
  close: () => Promise<void>;
}

function sendJson(
  res: ServerResponse,
  status: number,
  body: unknown,
  extraHeaders?: Record<string, string>,
  onFinished?: () => void,
): void {
  if (res.headersSent || res.destroyed || res.writableEnded) {
    onFinished?.();
    return;
  }
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    ...(extraHeaders ?? {}),
  });
  res.end(payload, onFinished);
}

function isAllowedHost(req: IncomingMessage, boundPort: number): boolean {
  const host = req.headers.host?.trim().toLowerCase();
  if (!host) return false;
  return host === `127.0.0.1:${boundPort}` || host === `localhost:${boundPort}`;
}

function isAllowedPost(req: IncomingMessage, boundPort: number): boolean {
  if (req.headers['x-wukong-panel'] !== '1') {
    return false;
  }
  const origin = req.headers.origin?.trim().toLowerCase();
  if (
    origin &&
    origin !== `http://127.0.0.1:${boundPort}` &&
    origin !== `http://localhost:${boundPort}`
  ) {
    return false;
  }
  return true;
}

function readJsonBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let total = 0;
    let settled = false;

    const fail = (err: Error) => {
      if (settled) return;
      settled = true;
      req.pause();
      reject(err);
    };

    req.on('data', (chunk: Buffer) => {
      if (settled) return;
      total += chunk.length;
      if (total > MAX_POST_BODY_BYTES) {
        fail(new Error('PAYLOAD_TOO_LARGE'));
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (settled) return;
      settled = true;
      try {
        const text = Buffer.concat(chunks).toString('utf-8').trim();
        const parsed = text ? (JSON.parse(text) as unknown) : {};
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          reject(new Error('INVALID_JSON'));
          return;
        }
        resolve(parsed as Record<string, unknown>);
      } catch {
        reject(new Error('INVALID_JSON'));
      }
    });
    req.on('error', (err) => fail(err));
  });
}

function isValidFindingStatus(value: unknown): value is FindingStatus {
  return value === 'open' || value === 'fixed' || value === 'wontfix';
}

/**
 * Start a strictly loopback-only (127.0.0.1) HTTP + SSE companion server serving the exact same
 * single-file dist/app.html so Codex CLI / Desktop / IDE and Claude Code users can view the live
 * pixel Wukong panel in any browser alongside stdio MCP tool calls.
 */
export async function startWebCompanion(
  options: WebCompanionOptions,
): Promise<WebCompanionHandle> {
  const { store, appHtmlPath, port = 0 } = options;
  const sseClients = new Set<ServerResponse>();
  let boundPort = port;
  let heartbeat: ReturnType<typeof setInterval> | null = null;

  const safeWriteSse = (client: ServerResponse, chunk: string): void => {
    if (client.destroyed || client.writableEnded) {
      sseClients.delete(client);
      return;
    }
    try {
      client.write(chunk);
    } catch {
      sseClients.delete(client);
    }
  };

  const broadcastState = (state: PipelineState) => {
    if (sseClients.size === 0) return;
    const data = JSON.stringify({
      version: state.version,
      state,
      verdict: computeReviewVerdict(state.findings),
    });
    const frame = `event: state\ndata: ${data}\n\n`;
    for (const client of [...sseClients]) {
      safeWriteSse(client, frame);
    }
  };

  const unsubscribe = store.subscribe(broadcastState);

  const server = http.createServer(async (req, res) => {
    try {
      if (!isAllowedHost(req, boundPort)) {
        sendJson(res, 403, { error: 'Forbidden host header' });
        return;
      }

      const method = (req.method ?? 'GET').toUpperCase();
      const urlObj = new URL(req.url ?? '/', `http://127.0.0.1:${boundPort}`);
      const pathname = urlObj.pathname;

      if (method === 'GET' && (pathname === '/' || pathname === '/index.html')) {
        const stat = await fs.stat(appHtmlPath);
        if (!stat.isFile() || stat.size === 0 || stat.size > MAX_APP_HTML_BYTES) {
          sendJson(res, 500, { error: 'Wukong Panel HTML bundle is missing or invalid' });
          return;
        }
        const rawHtml = await fs.readFile(appHtmlPath, 'utf-8');
        const html = rawHtml.replace(/<html\b/i, '<html data-wp-transport="http"');
        res.writeHead(200, {
          'Content-Type': 'text/html; charset=utf-8',
          'Cache-Control': 'no-store',
          'Content-Security-Policy': COMPANION_CSP,
          'X-Content-Type-Options': 'nosniff',
          'X-Frame-Options': 'DENY',
        });
        res.end(html);
        return;
      }

      if (method === 'GET' && pathname === '/api/state') {
        const sinceRaw = urlObj.searchParams.get('sinceVersion');
        const sinceVersion =
          sinceRaw !== null && /^\d+$/.test(sinceRaw)
            ? Number.parseInt(sinceRaw, 10)
            : undefined;
        const result = await store.getStateIfChanged(sinceVersion);
        if (result.unchanged) {
          sendJson(res, 200, { unchanged: true, version: result.version });
          return;
        }
        sendJson(res, 200, {
          unchanged: false,
          version: result.state.version,
          state: result.state,
          verdict: computeReviewVerdict(result.state.findings),
        });
        return;
      }

      if (method === 'GET' && pathname === '/api/events') {
        if (sseClients.size >= MAX_SSE_CLIENTS) {
          sendJson(res, 503, { error: 'Too many SSE clients' });
          return;
        }
        // Fetch initial snapshot BEFORE writing headers so errors still return clean HTTP 500
        // and initial frame ordering never races with broadcasts.
        const initial = await store.getState();
        if (req.destroyed || res.destroyed) {
          return;
        }
        const cleanup = () => {
          sseClients.delete(res);
        };
        req.on('close', cleanup);
        res.on('close', cleanup);
        res.on('error', cleanup);

        res.writeHead(200, {
          'Content-Type': 'text/event-stream; charset=utf-8',
          'Cache-Control': 'no-cache, no-transform',
          Connection: 'keep-alive',
          'X-Content-Type-Options': 'nosniff',
        });
        res.flushHeaders?.();
        safeWriteSse(
          res,
          `event: state\ndata: ${JSON.stringify({
            version: initial.version,
            state: initial,
            verdict: computeReviewVerdict(initial.findings),
          })}\n\n`,
        );
        if (!req.destroyed && !res.destroyed && !res.writableEnded) {
          sseClients.add(res);
        }
        return;
      }

      if (method === 'GET' && pathname === '/api/screenshot') {
        const id = urlObj.searchParams.get('id')?.trim() ?? '';
        if (!id) {
          sendJson(res, 400, { ok: false, error: 'Missing screenshot id' });
          return;
        }
        const shot = await store.readScreenshotDataUrl(id);
        sendJson(res, shot.ok ? 200 : 404, shot);
        return;
      }

      if (method === 'POST' && pathname === '/api/finding-status') {
        if (!isAllowedPost(req, boundPort)) {
          sendJson(res, 403, { error: 'Missing or invalid CSRF header / origin' });
          return;
        }
        const body = await readJsonBody(req);
        const id = typeof body.id === 'string' ? body.id.trim() : '';
        if (!id || !isValidFindingStatus(body.status)) {
          sendJson(res, 400, { error: 'Invalid finding id or status' });
          return;
        }
        try {
          const state = await store.setFindingStatus(id, body.status);
          sendJson(res, 200, {
            state,
            verdict: computeReviewVerdict(state.findings),
          });
        } catch (err) {
          sendJson(res, 404, { error: err instanceof Error ? err.message : String(err) });
        }
        return;
      }

      if (method === 'POST' && pathname === '/api/demo') {
        if (!isAllowedPost(req, boundPort)) {
          sendJson(res, 403, { error: 'Missing or invalid CSRF header / origin' });
          return;
        }
        const body = await readJsonBody(req);
        if (body.action !== 'load' && body.action !== 'reset') {
          sendJson(res, 400, { error: 'Invalid demo action' });
          return;
        }
        const state = body.action === 'load' ? await store.loadDemo() : await store.reset();
        sendJson(res, 200, {
          state,
          verdict: computeReviewVerdict(state.findings),
        });
        return;
      }

      sendJson(res, 404, { error: 'Not found' });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (res.headersSent) {
        res.destroy();
        return;
      }
      if (msg === 'PAYLOAD_TOO_LARGE') {
        sendJson(res, 413, { error: 'Request body too large' }, { Connection: 'close' }, () => {
          req.destroy();
        });
        return;
      }
      if (msg === 'INVALID_JSON') {
        sendJson(res, 400, { error: 'Invalid JSON body' });
        return;
      }
      sendJson(res, 500, { error: msg });
    }
  });

  await new Promise<void>((resolve, reject) => {
    const onError = (err: Error) => {
      unsubscribe();
      reject(err);
    };
    server.once('error', onError);
    server.listen(port, '127.0.0.1', () => {
      server.off('error', onError);
      resolve();
    });
  });

  heartbeat = setInterval(() => {
    for (const client of [...sseClients]) {
      safeWriteSse(client, ': ping\n\n');
    }
  }, 25_000);
  heartbeat.unref();

  const addr = server.address() as AddressInfo | null;
  boundPort = addr?.port ?? port;
  const url = `http://127.0.0.1:${boundPort}/`;

  return {
    url,
    port: boundPort,
    close: async () => {
      unsubscribe();
      if (heartbeat) clearInterval(heartbeat);
      for (const client of [...sseClients]) {
        try {
          client.end();
        } catch {
          // ignore
        }
      }
      sseClients.clear();
      await new Promise<void>((resolve) => server.close(() => resolve()));
    },
  };
}

export interface BrowserLaunchCommand {
  cmd: string;
  args: string[];
  mode: 'app-window' | 'browser';
}

function isRegularExecutableFile(filePath: string): boolean {
  try {
    return statSync(filePath).isFile();
  } catch {
    return false;
  }
}

function listChromiumAppCandidates(
  platform: NodeJS.Platform,
  env: NodeJS.ProcessEnv,
  p: path.PlatformPath,
): string[] {
  const candidates: string[] = [];
  const custom = env.WUKONG_PANEL_BROWSER?.trim();
  if (custom && p.isAbsolute(custom)) {
    candidates.push(custom);
  }

  if (platform === 'win32') {
    const pf86 = env['ProgramFiles(x86)']?.trim();
    const pf = env.ProgramFiles?.trim();
    const localAppData = env.LOCALAPPDATA?.trim();
    if (pf86) candidates.push(p.join(pf86, 'Microsoft', 'Edge', 'Application', 'msedge.exe'));
    if (pf) candidates.push(p.join(pf, 'Microsoft', 'Edge', 'Application', 'msedge.exe'));
    if (localAppData) candidates.push(p.join(localAppData, 'Microsoft', 'Edge', 'Application', 'msedge.exe'));
    if (pf) candidates.push(p.join(pf, 'Google', 'Chrome', 'Application', 'chrome.exe'));
    if (pf86) candidates.push(p.join(pf86, 'Google', 'Chrome', 'Application', 'chrome.exe'));
    if (localAppData) {
      candidates.push(p.join(localAppData, 'Google', 'Chrome', 'Application', 'chrome.exe'));
      candidates.push(p.join(localAppData, 'BraveSoftware', 'Brave-Browser', 'Application', 'brave.exe'));
    }
    return candidates;
  }

  if (platform === 'darwin') {
    candidates.push(
      '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
      '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
    );
    return candidates;
  }

  candidates.push(
    '/usr/bin/microsoft-edge',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/brave-browser',
  );
  return candidates;
}

/**
 * Resolve a safe standalone `--app=` browser window command on 127.0.0.1 URLs,
 * falling back to the OS default browser when no Chromium-family binary is installed.
 */
export function resolveBrowserLaunchCommand(
  url: string,
  opts?: {
    platform?: NodeJS.Platform;
    env?: NodeJS.ProcessEnv;
    exists?: (p: string) => boolean;
  },
): BrowserLaunchCommand | null {
  if (!/^http:\/\/127\.0\.0\.1:\d+\/$/.test(url)) {
    return null;
  }

  const platform = opts?.platform ?? process.platform;
  const env = opts?.env ?? process.env;
  const exists = opts?.exists ?? isRegularExecutableFile;
  const pathOps = platform === 'win32' ? path.win32 : path.posix;

  for (const candidate of listChromiumAppCandidates(platform, env, pathOps)) {
    if (exists(candidate)) {
      return {
        cmd: candidate,
        args: [`--app=${url}`, '--window-size=560,920'],
        mode: 'app-window',
      };
    }
  }

  if (platform === 'win32') {
    return { cmd: 'rundll32.exe', args: ['url.dll,FileProtocolHandler', url], mode: 'browser' };
  }
  if (platform === 'darwin') {
    return { cmd: 'open', args: [url], mode: 'browser' };
  }
  return { cmd: 'xdg-open', args: [url], mode: 'browser' };
}

/**
 * Safely launch a standalone borderless app window (or OS default browser fallback) pointing
 * exclusively at a local 127.0.0.1 URL using detached spawn without shell interpolation.
 */
export function launchLocalBrowser(
  url: string,
): Promise<{ launched: boolean; mode?: 'app-window' | 'browser'; error?: string }> {
  const launch = resolveBrowserLaunchCommand(url);
  if (!launch) {
    return Promise.resolve({ launched: false, error: 'Refused to open non-loopback URL' });
  }

  return new Promise((resolve) => {
    try {
      const child = spawn(launch.cmd, launch.args, {
        detached: true,
        stdio: 'ignore',
        windowsHide: launch.mode !== 'app-window',
      });
      child.once('error', (err) => {
        resolve({ launched: false, error: err.message });
      });
      child.once('spawn', () => {
        child.unref();
        resolve({ launched: true, mode: launch.mode });
      });
    } catch (err) {
      resolve({ launched: false, error: err instanceof Error ? err.message : String(err) });
    }
  });
}
