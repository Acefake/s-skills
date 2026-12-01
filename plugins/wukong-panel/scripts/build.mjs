import { promises as fs } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const distDir = path.join(rootDir, 'dist');
const MAX_BUILT_HTML_BYTES = 2 * 1024 * 1024;

async function build() {
  await fs.mkdir(distDir, { recursive: true });

  // 1. Bundle standalone MCP server (zero runtime node_modules required)
  await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'server.ts')],
    outfile: path.join(distDir, 'server.mjs'),
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
    sourcemap: false,
    banner: {
      js: 'import { createRequire as __wukongCreateRequire } from "node:module"; const require = __wukongCreateRequire(import.meta.url);',
    },
  });

  // 2. Inline crisp 16-bit pixel Wukong sprite assets as data URIs for strict CSP compliance
  const spritesDir = path.join(rootDir, 'assets', 'sprites');
  const loadPngDataUri = async (filePath) => {
    const bytes = await fs.readFile(filePath);
    return `data:image/png;base64,${bytes.toString('base64')}`;
  };
  const iconDataUri = await loadPngDataUri(path.join(rootDir, 'assets', 'wukong-icon.png'));
  const pixelSprites = {
    header: await loadPngDataUri(path.join(spritesDir, 'header-wukong.png')),
    research: await loadPngDataUri(path.join(spritesDir, 'clone-research.png')),
    planner: await loadPngDataUri(path.join(spritesDir, 'clone-planner.png')),
    author: await loadPngDataUri(path.join(spritesDir, 'clone-author.png')),
    docs: await loadPngDataUri(path.join(spritesDir, 'clone-docs.png')),
    tester: await loadPngDataUri(path.join(spritesDir, 'clone-tester.png')),
    verifier: await loadPngDataUri(path.join(spritesDir, 'clone-verifier.png')),
    coordinatorCloud: await loadPngDataUri(path.join(spritesDir, 'coordinator-cloud.png')),
  };

  // 3. Bundle browser UI into a single self-contained HTML file
  const uiResult = await esbuild.build({
    entryPoints: [path.join(rootDir, 'src', 'app', 'index.ts')],
    bundle: true,
    platform: 'browser',
    format: 'iife',
    target: 'es2022',
    minify: true,
    write: false,
    define: {
      __WUKONG_ICON_DATA_URI__: JSON.stringify(iconDataUri),
      __WUKONG_PIXEL_SPRITES__: JSON.stringify(pixelSprites),
    },
  });

  const jsCode = uiResult.outputFiles[0]?.text;
  if (!jsCode) {
    throw new Error('Failed to generate UI bundle.');
  }

  const template = await fs.readFile(path.join(rootDir, 'src', 'app', 'template.html'), 'utf-8');
  const cssCode = await fs.readFile(path.join(rootDir, 'src', 'app', 'styles.css'), 'utf-8');

  const safeCss = cssCode.replace(/<\/style/gi, '<\\/style');
  const safeJs = jsCode.replace(/<\/script/gi, '<\\/script');

  const html = template
    .replace('/*__INLINE_CSS__*/', () => safeCss)
    .replace('/*__INLINE_JS__*/', () => safeJs);

  if (/<(?:script|link|img)[^>]+(?:src|href)\s*=\s*["']https?:\/\//i.test(html)) {
    throw new Error('CSP violation: built app.html contains external http(s) references.');
  }

  const htmlBytes = Buffer.byteLength(html, 'utf-8');
  if (htmlBytes === 0 || htmlBytes > MAX_BUILT_HTML_BYTES) {
    throw new Error(`Built app.html size (${htmlBytes} bytes) is out of allowed range (1..${MAX_BUILT_HTML_BYTES}).`);
  }

  const outHtmlPath = path.join(distDir, 'app.html');
  await fs.writeFile(outHtmlPath, html, 'utf-8');

  const serverStat = await fs.stat(path.join(distDir, 'server.mjs'));
  console.log(
    `[build] dist/server.mjs=${(serverStat.size / 1024).toFixed(1)} KiB, dist/app.html=${(htmlBytes / 1024).toFixed(1)} KiB`,
  );
}

build().catch((err) => {
  console.error('[build] failed:', err);
  process.exit(1);
});
