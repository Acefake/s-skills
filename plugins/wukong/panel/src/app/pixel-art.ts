import type { AgentRole } from '../types.js';
import { svgEl } from './icons.js';

export type PixelCloudTheme = 'done' | 'working' | 'blocked' | 'waiting' | 'coord';

export interface RolePalette {
  scarf: string;
  scarfDark: string;
  label: string;
}

export const PIXEL_ROLE_PALETTE: Record<AgentRole, RolePalette> = {
  coordinator: { scarf: '#2E8B74', scarfDark: '#1E6150', label: '协调者' },
  research: { scarf: '#8B5CB0', scarfDark: '#5E387D', label: '检索' },
  planner: { scarf: '#2D9CDB', scarfDark: '#1A6EA0', label: '规划' },
  author: { scarf: '#E05A47', scarfDark: '#A83526', label: '实现' },
  docs: { scarf: '#2E8B74', scarfDark: '#1E6150', label: '文档' },
  tester: { scarf: '#E09B24', scarfDark: '#A6690B', label: '测试' },
  verifier: { scarf: '#5865C7', scarfDark: '#364196', label: '评审' },
};

interface PixelSpriteBundle {
  header: string;
  research: string;
  planner: string;
  author: string;
  docs: string;
  tester: string;
  verifier: string;
  coordinatorCloud: string;
}

declare const __WUKONG_PIXEL_SPRITES__: PixelSpriteBundle | undefined;

const SPRITE_META: Record<
  Exclude<AgentRole, 'coordinator'>,
  { key: keyof PixelSpriteBundle; aspect: number }
> = {
  research: { key: 'research', aspect: 112 / 120 },
  planner: { key: 'planner', aspect: 112 / 120 },
  author: { key: 'author', aspect: 112 / 120 },
  docs: { key: 'docs', aspect: 112 / 120 },
  tester: { key: 'tester', aspect: 120 / 120 },
  verifier: { key: 'verifier', aspect: 120 / 120 },
};

const COORDINATOR_CLOUD_ASPECT = 205 / 186;
const HEADER_ASPECT = 59 / 64;

function getSpriteBundle(): PixelSpriteBundle | null {
  return typeof __WUKONG_PIXEL_SPRITES__ !== 'undefined' ? __WUKONG_PIXEL_SPRITES__ : null;
}

/**
 * Render an ASCII pixel grid as horizontally run-length-compressed SVG <rect>s with crispEdges.
 */
function renderPixelGrid(
  rows: readonly string[],
  palette: Record<string, string>,
  cellSize: number,
  offsetX = 0,
  offsetY = 0,
): SVGGElement {
  const g = svgEl('g', { 'shape-rendering': 'crispEdges' });
  for (let y = 0; y < rows.length; y += 1) {
    const row = rows[y];
    let x = 0;
    while (x < row.length) {
      const ch = row[x];
      const fill = palette[ch];
      if (!fill) {
        x += 1;
        continue;
      }
      let run = 1;
      while (x + run < row.length && row[x + run] === ch) {
        run += 1;
      }
      g.append(
        svgEl('rect', {
          x: offsetX + x * cellSize,
          y: offsetY + y * cellSize,
          width: run * cellSize,
          height: cellSize,
          fill,
        }),
      );
      x += run;
    }
  }
  return g;
}

/**
 * Crisp 16-bit pixel Wukong head avatar for the top header bar.
 */
export function createPixelHeaderAvatar(height = 34): HTMLElement {
  const sprites = getSpriteBundle();
  if (sprites?.header) {
    const img = document.createElement('img');
    img.src = sprites.header;
    img.alt = '';
    img.setAttribute('aria-hidden', 'true');
    img.className = 'wp-pixel-header-icon';
    img.width = Math.round(height * HEADER_ASPECT);
    img.height = height;
    return img;
  }
  const fallback = document.createElement('span');
  fallback.className = 'wp-pixel-header-icon';
  fallback.setAttribute('aria-hidden', 'true');
  return fallback;
}

/**
 * Mini 16-bit pixel Wukong avatar for stage timeline focus cards.
 */
export function createPixelRoleAvatar(role: AgentRole, height = 34): HTMLElement {
  const sprites = getSpriteBundle();
  if (sprites) {
    const meta =
      role === 'coordinator'
        ? null
        : (SPRITE_META[role as Exclude<AgentRole, 'coordinator'>] ?? SPRITE_META.author);
    const src = meta ? sprites[meta.key] : sprites.header;
    const aspect = meta ? meta.aspect : HEADER_ASPECT;
    if (src) {
      const img = document.createElement('img');
      img.src = src;
      img.alt = '';
      img.setAttribute('aria-hidden', 'true');
      img.className = 'wp-stage-avatar';
      img.width = Math.round(height * aspect);
      img.height = height;
      return img;
    }
  }
  const fallback = document.createElement('span');
  fallback.className = 'wp-stage-avatar';
  fallback.setAttribute('aria-hidden', 'true');
  return fallback;
}

/**
 * Full-body 16-bit pixel Wukong clone centered horizontally around x=0, bottom feet anchored at y=0.
 */
export function renderPixelWukongClone(role: AgentRole, height = 98): SVGGElement {
  const group = svgEl('g');
  const sprites = getSpriteBundle();
  const normalizedRole: Exclude<AgentRole, 'coordinator'> =
    role === 'coordinator' ? 'author' : role;
  const meta = SPRITE_META[normalizedRole] ?? SPRITE_META.author;
  const href = sprites?.[meta.key];
  const width = Math.round(height * meta.aspect);

  if (href) {
    group.append(
      svgEl('image', {
        href,
        x: -width / 2,
        y: -height,
        width,
        height,
        preserveAspectRatio: 'xMidYMax meet',
        class: 'wp-pixel-sprite',
      }),
    );
  }
  return group;
}

/**
 * 16-bit pixel Coordinator Wukong nestled waist-deep inside his golden somersault cloud,
 * centered at (0, 0).
 */
export function renderPixelCoordinatorCloud(height = 170): SVGGElement {
  const group = svgEl('g');
  const sprites = getSpriteBundle();
  const width = Math.round(height * COORDINATOR_CLOUD_ASPECT);

  if (sprites?.coordinatorCloud) {
    group.append(
      svgEl('image', {
        href: sprites.coordinatorCloud,
        x: -width / 2,
        y: -height / 2,
        width,
        height,
        preserveAspectRatio: 'xMidYMid meet',
        class: 'wp-pixel-sprite',
      }),
    );
  } else {
    group.append(renderPixelCloudIsland(186, 86, 'coord', 3));
  }
  return group;
}

interface CloudColors {
  outline: string;
  highlight: string;
  body: string;
  shade: string;
  deepShade: string;
}

const CLOUD_THEMES: Record<PixelCloudTheme, CloudColors> = {
  done: {
    outline: '#6B9982',
    highlight: '#F3FAF6',
    body: '#D9ECE2',
    shade: '#BCD8C9',
    deepShade: '#9BC1AE',
  },
  working: {
    outline: '#B5781E',
    highlight: '#FFFBE8',
    body: '#FCE4A0',
    shade: '#F4C96A',
    deepShade: '#E3A73D',
  },
  blocked: {
    outline: '#B84336',
    highlight: '#FFF5F4',
    body: '#FDDCD7',
    shade: '#F5B8AF',
    deepShade: '#E89285',
  },
  waiting: {
    outline: '#7F8D9B',
    highlight: '#FAFCFF',
    body: '#E8EEF4',
    shade: '#D3DCE6',
    deepShade: '#B9C6D4',
  },
  coord: {
    outline: '#A86E18',
    highlight: '#FFFDF4',
    body: '#FDE8B0',
    shade: '#F5CE7A',
    deepShade: '#E6B24E',
  },
};

/**
 * Procedural 16-bit pixelated cloud island centered at (0, 0), tuned at 3px step scale
 * with soft top highlights and double-band underside shading.
 */
export function renderPixelCloudIsland(
  width: number,
  height: number,
  theme: PixelCloudTheme,
  cellSize = 3,
): SVGGElement {
  const cols = Math.max(36, Math.round(width / cellSize));
  const rows = Math.max(18, Math.round(height / cellSize));
  const cx = (cols - 1) / 2;
  const cy = (rows - 1) / 2;

  const lobes: Array<{ x: number; y: number; rx: number; ry: number }> = [
    { x: cx, y: cy + rows * 0.04, rx: cols * 0.36, ry: rows * 0.33 },
    { x: cx - cols * 0.29, y: cy + rows * 0.08, rx: cols * 0.19, ry: rows * 0.31 },
    { x: cx + cols * 0.29, y: cy + rows * 0.08, rx: cols * 0.19, ry: rows * 0.31 },
    { x: cx - cols * 0.15, y: cy - rows * 0.11, rx: cols * 0.19, ry: rows * 0.33 },
    { x: cx + cols * 0.15, y: cy - rows * 0.11, rx: cols * 0.19, ry: rows * 0.33 },
    { x: cx, y: cy - rows * 0.16, rx: cols * 0.16, ry: rows * 0.28 },
    { x: cx - cols * 0.19, y: cy + rows * 0.20, rx: cols * 0.15, ry: rows * 0.23 },
    { x: cx + cols * 0.19, y: cy + rows * 0.20, rx: cols * 0.15, ry: rows * 0.23 },
    { x: cx, y: cy + rows * 0.23, rx: cols * 0.16, ry: rows * 0.22 },
  ];

  const mask: boolean[][] = Array.from({ length: rows }, () => Array<boolean>(cols).fill(false));
  for (let y = 1; y < rows - 1; y += 1) {
    for (let x = 1; x < cols - 1; x += 1) {
      for (const lobe of lobes) {
        const dx = (x - lobe.x) / lobe.rx;
        const dy = (y - lobe.y) / lobe.ry;
        if (dx * dx + dy * dy <= 1) {
          mask[y][x] = true;
          break;
        }
      }
    }
  }

  const colors = CLOUD_THEMES[theme];
  const palette: Record<string, string> = {
    o: colors.outline,
    h: colors.highlight,
    b: colors.body,
    s: colors.shade,
    d: colors.deepShade,
  };

  const grid: string[] = [];
  for (let y = 0; y < rows; y += 1) {
    let line = '';
    for (let x = 0; x < cols; x += 1) {
      if (!mask[y][x]) {
        const touchesFilled =
          (y > 0 && mask[y - 1][x]) ||
          (y < rows - 1 && mask[y + 1][x]) ||
          (x > 0 && mask[y][x - 1]) ||
          (x < cols - 1 && mask[y][x + 1]);
        line += touchesFilled ? 'o' : '.';
      } else {
        const emptyAbove1 = y === 0 || !mask[y - 1][x];
        const emptyAbove2 = y <= 1 || !mask[y - 2][x];
        const emptyBelow1 = y === rows - 1 || !mask[y + 1][x];
        const emptyBelow2 = y >= rows - 2 || !mask[y + 2][x];
        const emptyBelow3 = y >= rows - 3 || !mask[y + 3][x];

        if (emptyBelow1 || emptyBelow2) line += 'd';
        else if (emptyBelow3) line += 's';
        else if (emptyAbove1 || emptyAbove2) line += 'h';
        else line += 'b';
      }
    }
    grid.push(line);
  }

  return renderPixelGrid(
    grid,
    palette,
    cellSize,
    -(cols * cellSize) / 2,
    -(rows * cellSize) / 2,
  );
}

/**
 * Crisp 5x5 golden 16-bit pixel sparkle star centered at (cx, cy).
 */
export function renderPixelSparkle(
  cx: number,
  cy: number,
  cellSize = 2.6,
  extraClass?: string,
): SVGGElement {
  const grid = [
    '..g..',
    '..w..',
    'gwWwg',
    '..w..',
    '..g..',
  ];
  const palette = {
    g: '#E5A92E',
    w: '#FCD977',
    W: '#FFFDF4',
  };
  const g = renderPixelGrid(grid, palette, cellSize, cx - 2.5 * cellSize, cy - 2.5 * cellSize);
  if (extraClass) {
    g.setAttribute('class', extraClass);
  }
  return g;
}

/**
 * Crisp 9x9 green pixel checkmark badge centered at (cx, cy).
 */
export function renderPixelCheckBadge(cx: number, cy: number, cellSize = 2.4): SVGGElement {
  const grid = [
    '..ooooo..',
    '.ogggggo.',
    'ogggggggo',
    'ogggggwgo',
    'ogwggwggo',
    'oggwwgggo',
    'ogggggggo',
    '.ogggggo.',
    '..ooooo..',
  ];
  const palette = {
    o: '#FFFFFF',
    g: '#41966C',
    w: '#FFFFFF',
  };
  return renderPixelGrid(grid, palette, cellSize, cx - 4.5 * cellSize, cy - 4.5 * cellSize);
}

/**
 * Animated 16-bit pixel activity speech bubble hovering above an actively working clone.
 */
export function renderPixelWorkBubble(
  cx: number,
  cy: number,
  dotColor = '#C98316',
  cellSize = 2.1,
): SVGGElement {
  const shellGrid = [
    '.ooooooooooo.',
    'owwwwwwwwwwwO',
    'owwwwwwwwwwwO',
    'owwwwwwwwwwwO',
    'owwwwwwwwwwwO',
    '.ooooowooooo.',
    '.....owo.....',
    '......o......',
  ];
  const shellPalette = {
    o: '#4A311F',
    O: '#4A311F',
    w: '#FFFDF7',
  };
  const wrap = svgEl('g', {
    class: 'wp-bubble-float',
    transform: `translate(${cx}, ${cy})`,
    'shape-rendering': 'crispEdges',
  });
  wrap.append(renderPixelGrid(shellGrid, shellPalette, cellSize, -6.5 * cellSize, -8 * cellSize));

  // Three staggered animated pixel activity dots inside the bubble
  const dotOffsets = [-3, 0, 3];
  dotOffsets.forEach((dx, idx) => {
    wrap.append(
      svgEl('rect', {
        x: (dx - 0.7) * cellSize,
        y: -5.8 * cellSize,
        width: 1.4 * cellSize,
        height: 1.4 * cellSize,
        fill: dotColor,
        class: `wp-px-dot wp-px-dot-${idx + 1}`,
      }),
    );
  });
  return wrap;
}

/**
 * Crisp 16-bit coral pixel exclamation alert badge hovering above a blocked clone.
 */
export function renderPixelAlertBadge(cx: number, cy: number, cellSize = 2.3): SVGGElement {
  const grid = [
    '..ooooo..',
    '.orrrrro.',
    'orrrwrrro',
    'orrrwrrro',
    'orrrwrrro',
    'orrrrrrro',
    'orrrwrrro',
    '.orrrrro.',
    '..ooooo..',
  ];
  const palette = {
    o: '#FFFFFF',
    r: '#D94B3D',
    w: '#FFFFFF',
  };
  const g = renderPixelGrid(grid, palette, cellSize, cx - 4.5 * cellSize, cy - 4.5 * cellSize);
  g.setAttribute('class', 'wp-alert-pulse');
  return g;
}
