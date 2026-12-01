declare const __WUKONG_ICON_DATA_URI__: string;

export const WUKONG_ICON_URI: string =
  typeof __WUKONG_ICON_DATA_URI__ === 'string' ? __WUKONG_ICON_DATA_URI__ : '';

const SVG_NS = 'http://www.w3.org/2000/svg';

export type IconName =
  | 'pipeline'
  | 'agents'
  | 'screenshots'
  | 'findings'
  | 'sparkle'
  | 'trash'
  | 'skip-back'
  | 'chevron-left'
  | 'chevron-right'
  | 'play'
  | 'pause'
  | 'split'
  | 'columns'
  | 'external-file'
  | 'send'
  | 'check'
  | 'x'
  | 'alert'
  | 'wrench'
  | 'scroll'
  | 'magnifier'
  | 'shield'
  | 'compass'
  | 'flag'
  | 'code'
  | 'eye'
  | 'grip';

export function svgEl<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs?: Record<string, string | number>,
): SVGElementTagNameMap[K] {
  const node = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      node.setAttribute(key, String(value));
    }
  }
  return node;
}

const ICON_PATHS: Record<IconName, Array<[string, Record<string, string | number>]>> = {
  pipeline: [
    ['circle', { cx: 5, cy: 6, r: 2.2 }],
    ['circle', { cx: 19, cy: 6, r: 2.2 }],
    ['circle', { cx: 12, cy: 18, r: 2.2 }],
    ['path', { d: 'M7.2 6h9.6M17.5 7.7 13.5 16.2M6.5 7.7l4 8.5' }],
  ],
  agents: [
    ['circle', { cx: 12, cy: 7.5, r: 2.8 }],
    ['path', { d: 'M6.5 19.5c0-3 2.5-5 5.5-5s5.5 2 5.5 5' }],
    ['circle', { cx: 5.5, cy: 9.5, r: 2 }],
    ['circle', { cx: 18.5, cy: 9.5, r: 2 }],
    ['path', { d: 'M2.5 18.5c0-2 1.3-3.5 3-4M21.5 18.5c0-2-1.3-3.5-3-4' }],
  ],
  screenshots: [
    ['rect', { x: 3.5, y: 5, width: 17, height: 14, rx: 2.5 }],
    ['circle', { cx: 8.5, cy: 10, r: 1.5 }],
    ['path', { d: 'm20.5 15-4.5-4.5-6.5 6.5-2.5-2.5L4 17.5' }],
  ],
  findings: [
    ['path', { d: 'M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2' }],
    ['rect', { x: 9, y: 3, width: 6, height: 3.5, rx: 1 }],
    ['path', { d: 'm9.5 12.5 1.8 1.8 3.5-3.6M9.5 17h5' }],
  ],
  sparkle: [
    ['path', { d: 'm12 3 1.7 4.8L18.5 9.5l-4.8 1.7L12 16l-1.7-4.8L5.5 9.5l4.8-1.7Z' }],
    ['path', { d: 'M18.5 16.5v3M17 18h3' }],
  ],
  trash: [
    ['path', { d: 'M4.5 7h15M9.5 4h5M7.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.4h4.4a1.5 1.5 0 0 0 1.5-1.4L16.5 7' }],
  ],
  'skip-back': [
    ['path', { d: 'M6 6v12' }],
    ['path', { d: 'm18 6-8 6 8 6V6Z' }],
  ],
  'chevron-left': [
    ['path', { d: 'm14.5 6.5-5.5 5.5 5.5 5.5' }],
  ],
  'chevron-right': [
    ['path', { d: 'm9.5 6.5 5.5 5.5-5.5 5.5' }],
  ],
  play: [
    ['path', { d: 'm7.5 5.5 10.5 6.5-10.5 6.5Z' }],
  ],
  pause: [
    ['path', { d: 'M8 5.5v13M16 5.5v13' }],
  ],
  split: [
    ['rect', { x: 3.5, y: 5, width: 17, height: 14, rx: 2 }],
    ['path', { d: 'M12 3.5v17M8.5 12H6m12 0h-2.5' }],
  ],
  columns: [
    ['rect', { x: 3.5, y: 5, width: 7, height: 14, rx: 1.5 }],
    ['rect', { x: 13.5, y: 5, width: 7, height: 14, rx: 1.5 }],
  ],
  'external-file': [
    ['path', { d: 'M14 4H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9Z' }],
    ['path', { d: 'M14 4v5h5M9.5 14.5l4-4M11 10.5h2.5V13' }],
  ],
  send: [
    ['path', { d: 'M20 4 10 14M20 4l-6 16-4-6-6-4Z' }],
  ],
  check: [
    ['path', { d: 'm5.5 12.5 4.2 4.2 8.8-9.2' }],
  ],
  x: [
    ['path', { d: 'm6.5 6.5 11 11M17.5 6.5l-11 11' }],
  ],
  alert: [
    ['path', { d: 'M12 4 3.5 19h17Z' }],
    ['path', { d: 'M12 10v4M12 16.8v.4' }],
  ],
  wrench: [
    ['path', { d: 'M14.7 6.3a4 4 0 0 0-5.2 5.2L4.8 16.2a1.6 1.6 0 1 0 2.3 2.3l4.7-4.7a4 4 0 0 0 5.2-5.2l-2.3 2.3-1.8-1.8Z' }],
  ],
  scroll: [
    ['path', { d: 'M7.5 4.5h9a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-11a2 2 0 0 1 2-2Z' }],
    ['path', { d: 'M9 9h6M9 12.5h6M9 16h3.5' }],
  ],
  magnifier: [
    ['circle', { cx: 10.5, cy: 10.5, r: 5.5 }],
    ['path', { d: 'm14.8 14.8 4.7 4.7' }],
  ],
  shield: [
    ['path', { d: 'M12 3.5 5 6.5v5.5c0 4.5 3 7.8 7 9 4-1.2 7-4.5 7-9V6.5Z' }],
    ['path', { d: 'm9.2 12.2 2 2 3.8-4' }],
  ],
  compass: [
    ['circle', { cx: 12, cy: 12, r: 8.5 }],
    ['path', { d: 'm15.2 8.8-2.2 5.4-4.2 1.2 2.2-5.4Z' }],
  ],
  flag: [
    ['path', { d: 'M6 4v16M6 5h10.5l-2 3.5 2 3.5H6' }],
  ],
  code: [
    ['path', { d: 'm8.5 8-4 4 4 4M15.5 8l4 4-4 4M13 6.5l-2 11' }],
  ],
  eye: [
    ['path', { d: 'M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z' }],
    ['circle', { cx: 12, cy: 12, r: 2.5 }],
  ],
  grip: [
    ['path', { d: 'm9 8-3 4 3 4M15 8l3 4-3 4' }],
  ],
};

export function createIcon(name: IconName, size = 14, className?: string): SVGSVGElement {
  const svg = svgEl('svg', {
    viewBox: '0 0 24 24',
    width: size,
    height: size,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': 1.85,
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
  });
  if (className) svg.setAttribute('class', className);
  for (const [tag, attrs] of ICON_PATHS[name]) {
    svg.append(svgEl(tag as keyof SVGElementTagNameMap, attrs));
  }
  return svg;
}
