import type { AgentEntry } from '../types.js';
import {
  computeCloudFormationLayout,
  groupAgentsByIsland,
  type IslandPlacement,
} from './helpers.js';
import { svgEl } from './icons.js';
import {
  PIXEL_ROLE_PALETTE,
  renderPixelAlertBadge,
  renderPixelCheckBadge,
  renderPixelCloudIsland,
  renderPixelCoordinatorCloud,
  renderPixelSparkle,
  renderPixelWorkBubble,
  renderPixelWukongClone,
  type PixelCloudTheme,
} from './pixel-art.js';

export interface PixelFormationOptions {
  agents: readonly AgentEntry[];
  isSyntheticSingle: boolean;
  selectedAgentId: string | null;
  recentAgentId?: string;
  onSelectAgent: (agentId: string) => void;
}

function appendArrowMarkers(defs: SVGDefsElement): void {
  for (const [id, color] of [
    ['wp-arrow-sage', '#5A9477'],
    ['wp-arrow-gold', '#E5A92E'],
    ['wp-arrow-coral', '#D94B3D'],
    ['wp-arrow-wait', '#A68D6A'],
  ] as const) {
    const marker = svgEl('marker', {
      id,
      viewBox: '0 0 10 10',
      refX: 8,
      refY: 5,
      markerWidth: 6.5,
      markerHeight: 6.5,
      orient: 'auto-start-reverse',
    });
    marker.append(svgEl('path', { d: 'M 1 1.5 L 8.5 5 L 1 8.5 Z', fill: color }));
    defs.append(marker);
  }
}

/**
 * Append a glowing 16-bit pixel packet that travels smoothly along an SVG path via <animateMotion>.
 */
function appendTravelingPacket(
  group: SVGGElement,
  pathD: string,
  color: string,
  coreColor: string,
  durSec: string,
): void {
  const packet = svgEl('g', { class: 'wp-motion-packet' });
  packet.append(
    svgEl('rect', {
      x: -4,
      y: -4,
      width: 8,
      height: 8,
      fill: color,
      'shape-rendering': 'crispEdges',
    }),
  );
  packet.append(
    svgEl('rect', {
      x: -2,
      y: -2,
      width: 4,
      height: 4,
      fill: coreColor,
      'shape-rendering': 'crispEdges',
    }),
  );
  const anim = svgEl('animateMotion', {
    path: pathD,
    dur: durSec,
    repeatCount: 'indefinite',
    rotate: '0',
  });
  packet.append(anim);
  group.append(packet);
}

function appendIslandConnection(
  group: SVGGElement,
  placement: IslandPlacement,
  coord: { x: number; y: number },
  viewWidth: number,
  lowerRowMode: 'none' | 'center' | 'wide',
): void {
  const { island, cx, cy, height } = placement;
  const labelBottomY = cy + height / 2 + 28;
  const isLeft = cx < coord.x - 20;
  const isRight = cx > coord.x + 20;
  const isCenter = !isLeft && !isRight;

  // Route upper-row connectors cleanly outside any lower-row clouds:
  // - 'center' (3 islands): sweep comfortably outside the centered Row-2 cloud (~[153..407])
  // - 'wide' (4+ islands): sweep along the outer sky channel (x=8 / x=viewWidth-8) outside [14..546]
  const useOuterFlank = lowerRowMode !== 'none' && !isCenter;
  const routeX =
    lowerRowMode === 'wide'
      ? isLeft
        ? 8
        : isRight
          ? viewWidth - 8
          : cx
      : lowerRowMode === 'center'
        ? isLeft
          ? Math.max(24, cx - 52)
          : isRight
            ? Math.min(viewWidth - 24, cx + 52)
            : cx
        : cx;

  if (island.status === 'done') {
    const endX = isLeft ? coord.x - 86 : isRight ? coord.x + 86 : coord.x;
    const endY = isCenter ? coord.y - 84 : coord.y + 30;
    const d = isCenter
      ? `M ${cx} ${labelBottomY + 4} L ${endX} ${endY}`
      : useOuterFlank
        ? `M ${cx} ${labelBottomY + 4} L ${routeX} ${labelBottomY + 14} L ${routeX} ${endY - 18} Q ${routeX} ${endY}, ${routeX + (isLeft ? 18 : -18)} ${endY} L ${endX} ${endY}`
        : `M ${cx} ${labelBottomY + 4} L ${cx} ${endY - 18} Q ${cx} ${endY}, ${cx + (isLeft ? 18 : -18)} ${endY} L ${endX} ${endY}`;
    group.append(svgEl('path', { d, class: 'wp-px-link-done' }));
    return;
  }

  if (island.status === 'working') {
    const startX = isRight ? coord.x + 48 : isLeft ? coord.x - 48 : coord.x - 26;
    const startY = isCenter ? coord.y - 78 : coord.y - 24;
    const targetX = isRight
      ? useOuterFlank
        ? routeX
        : cx - 64
      : isLeft
        ? useOuterFlank
          ? routeX
          : cx + 64
        : cx - 26;
    const targetY = isCenter
      ? labelBottomY + 4
      : useOuterFlank
        ? labelBottomY + 4
        : cy + height / 2 - 4;
    const midX = isCenter
      ? startX - 18
      : useOuterFlank
        ? isRight
          ? Math.min(viewWidth - 6, routeX + 10)
          : Math.max(6, routeX - 10)
        : (startX + targetX) / 2 + (isRight ? -12 : 12);
    const midY = (startY + targetY) / 2 - 6;

    const sparkD = useOuterFlank
      ? `M ${startX} ${startY} L ${routeX} ${startY - 12} L ${routeX} ${labelBottomY + 12} L ${cx} ${labelBottomY + 4}`
      : `M ${startX} ${startY} Q ${midX} ${midY}, ${targetX} ${targetY}`;
    group.append(
      svgEl('path', {
        d: sparkD,
        class: 'wp-px-link-spark',
        'marker-end': 'url(#wp-arrow-gold)',
      }),
    );
    appendTravelingPacket(group, sparkD, '#E5A92E', '#FFFDF4', '1.8s');

    const sparkX = useOuterFlank ? routeX + (isRight ? -10 : 10) : midX;
    group.append(renderPixelSparkle(sparkX - 6, midY - 6, 2.5, 'wp-spark-1'));
    group.append(renderPixelSparkle(sparkX + 8, midY + 12, 2.0, 'wp-spark-2'));

    // Subtle return dashed waiting arc on outer flank back to Coordinator
    const retStartX = isRight ? cx + 6 : isLeft ? cx - 6 : cx + 26;
    const retStartY = labelBottomY + 6;
    const retEndX = isRight ? coord.x + 88 : isLeft ? coord.x - 88 : coord.x + 26;
    const retEndY = isCenter ? coord.y - 78 : coord.y + 30;
    const retCtrlX = isCenter
      ? retStartX + 20
      : useOuterFlank
        ? isRight
          ? viewWidth - 4
          : 4
        : retStartX + (isRight ? 4 : -4);
    const retCtrlY = (retStartY + retEndY) / 2 + 12;

    const retD = useOuterFlank
      ? `M ${cx} ${labelBottomY + 4} L ${routeX} ${labelBottomY + 18} L ${routeX} ${retEndY} L ${retEndX} ${retEndY}`
      : `M ${retStartX} ${retStartY} Q ${retCtrlX} ${retCtrlY}, ${retEndX} ${retEndY}`;
    group.append(
      svgEl('path', {
        d: retD,
        class: 'wp-px-link-wait',
        'marker-end': 'url(#wp-arrow-wait)',
      }),
    );
    return;
  }

  if (island.status === 'blocked') {
    const startX = isCenter ? cx : routeX;
    const startY = labelBottomY + 4;
    const endX = isRight ? coord.x + 76 : isLeft ? coord.x - 76 : coord.x;
    const endY = isCenter ? coord.y - 80 : coord.y + 18;
    const blockedD = useOuterFlank
      ? `M ${cx} ${labelBottomY + 4} L ${routeX} ${labelBottomY + 14} L ${routeX} ${endY} L ${endX} ${endY}`
      : `M ${startX} ${startY} Q ${isCenter ? cx + 16 : (startX + endX) / 2} ${(startY + endY) / 2}, ${endX} ${endY}`;
    group.append(
      svgEl('path', {
        d: blockedD,
        class: 'wp-px-link-blocked',
        'marker-end': 'url(#wp-arrow-coral)',
      }),
    );
    appendTravelingPacket(group, blockedD, '#D94B3D', '#FFF5F4', '1.25s');
    return;
  }

  // Waiting
  const startX = isRight ? coord.x + 48 : isLeft ? coord.x - 48 : coord.x;
  const startY = isCenter ? coord.y - 78 : coord.y - 24;
  const waitD = useOuterFlank
    ? `M ${startX} ${startY} L ${routeX} ${startY} L ${routeX} ${labelBottomY + 14} L ${cx} ${labelBottomY + 4}`
    : `M ${startX} ${startY} Q ${(startX + routeX) / 2} ${(startY + labelBottomY) / 2}, ${routeX} ${labelBottomY + 4}`;
  group.append(
    svgEl('path', {
      d: waitD,
      class: 'wp-px-link-wait',
      'marker-end': 'url(#wp-arrow-wait)',
    }),
  );
}

/**
 * Unified 16-bit Pixel Cloud-Squad Formation Canvas (zero hexagons, zero mode toggle).
 */
export function buildPixelCloudFormationCanvas(
  options: PixelFormationOptions,
): HTMLElement {
  const wrap = document.createElement('div');
  wrap.className = 'wp-canvas-frame';

  const islands = groupAgentsByIsland(options.agents);
  const layout = computeCloudFormationLayout(islands);

  const svg = svgEl('svg', {
    viewBox: `0 0 ${layout.viewWidth} ${layout.viewHeight}`,
    class: 'wp-canvas-svg',
    role: 'img',
    'aria-label': 'Wukong 像素筋斗云小队协同图',
  });

  const defs = svgEl('defs');
  appendArrowMarkers(defs);
  svg.append(defs);

  // 1. Connecting paths & animated pixel packets between islands and Coordinator cloud
  const linksLayer = svgEl('g');
  for (const placement of layout.islands) {
    const lowerIslands = layout.islands.filter((other) => other.cy > placement.cy + 40);
    let lowerRowMode: 'none' | 'center' | 'wide' = 'none';
    if (lowerIslands.length > 0) {
      const hasWideLower = lowerIslands.some(
        (other) => Math.abs(other.cx - layout.coordinator.x) >= 20,
      );
      lowerRowMode = hasWideLower ? 'wide' : 'center';
    }
    appendIslandConnection(
      linksLayer,
      placement,
      layout.coordinator,
      layout.viewWidth,
      lowerRowMode,
    );
  }
  svg.append(linksLayer);

  // 2. Pixel Cloud Islands + Large Crisp 16-bit Wukong Clones standing proudly on top
  for (const placement of layout.islands) {
    const { island, cx, cy, width, height, cloneOffsets } = placement;
    const theme: PixelCloudTheme = island.status;

    const islandG = svgEl('g', {
      class: `wp-px-island status-${island.status}`,
      transform: `translate(${cx}, ${cy})`,
    });

    // Multi-shade 16-bit pixel cloud platform (gentle hover breathe when working)
    const cloudWrap = svgEl(
      'g',
      island.status === 'working' ? { class: 'wp-cloud-breathe' } : {},
    );
    cloudWrap.append(renderPixelCloudIsland(width, height, theme, 3));
    islandG.append(cloudWrap);

    // Crisp green pixel checkmark badge on completed cloud's left shoulder
    if (island.status === 'done') {
      islandG.append(renderPixelCheckBadge(-width / 2 + 18, -14, 2.3));
    }

    // Clones standing proudly ON TOP of the pixel cloud so their heads rise above the cloud edge
    for (const { agent, dx, dy } of cloneOffsets) {
      const roleMeta = PIXEL_ROLE_PALETTE[agent.role] ?? PIXEL_ROLE_PALETTE.author;
      const isSelected = options.selectedAgentId === agent.id;
      const isRecent = options.recentAgentId === agent.id;

      const cloneG = svgEl('g', {
        class: `wp-clone-node status-${agent.status}${isSelected ? ' is-selected' : ''}${isRecent ? ' is-recent' : ''}`,
        transform: `translate(${dx}, ${dy})`,
        role: 'button',
        tabindex: '0',
        'aria-label': `${agent.name} (${roleMeta.label} · ${agent.status})`,
      });
      const tip = svgEl('title');
      tip.textContent = `${agent.name} · ${roleMeta.label}${agent.task ? ` — ${agent.task}` : ''}`;
      cloneG.append(tip);

      cloneG.addEventListener('click', () => options.onSelectAgent(agent.id));
      cloneG.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          options.onSelectAgent(agent.id);
        }
      });

      // Subtle pill highlight under the selected clone's name tag
      if (isSelected) {
        cloneG.append(
          svgEl('rect', {
            x: -50,
            y: 15,
            width: 100,
            height: 20,
            rx: 10,
            class: 'wp-px-select-pill',
          }),
        );
      }

      // Large crisp 16-bit full-body pixel Wukong sprite (feet at y = +12, head rises to y = -86)
      const motionClass =
        agent.status === 'working'
          ? 'wp-wukong-work'
          : agent.status === 'blocked'
            ? 'wp-wukong-alert'
            : undefined;
      const spritePos = svgEl('g', { transform: 'translate(0, 12)' });
      const spriteAnim = svgEl('g', motionClass ? { class: motionClass } : {});
      spriteAnim.append(renderPixelWukongClone(agent.role, 98));
      spritePos.append(spriteAnim);
      cloneG.append(spritePos);

      // Live 16-bit work FX floating above the clone's headband
      if (agent.status === 'working') {
        cloneG.append(renderPixelWorkBubble(24, -76, roleMeta.scarf, 2.0));
      } else if (agent.status === 'blocked') {
        cloneG.append(renderPixelAlertBadge(28, -74, 2.4));
      }

      // Crisp name tag right beneath feet inside the cloud belly
      const nameText = svgEl('text', {
        x: 0,
        y: 29,
        'text-anchor': 'middle',
        class: isSelected ? 'wp-px-clone-name is-selected' : 'wp-px-clone-name',
      });
      nameText.textContent =
        agent.name.length > 15 ? `${agent.name.slice(0, 14)}…` : agent.name;
      cloneG.append(nameText);

      islandG.append(cloneG);
    }

    // Group label cleanly below the pixel cloud
    const groupText = svgEl('text', {
      x: 0,
      y: height / 2 + 22,
      'text-anchor': 'middle',
      class: 'wp-px-island-label',
    });
    const suffix = options.isSyntheticSingle
      ? ''
      : ` · ${island.doneCount}/${island.totalCount}`;
    const cleanGroup =
      island.groupName.length > 16
        ? `${island.groupName.slice(0, 15)}…`
        : island.groupName;
    groupText.textContent = `${cleanGroup}${suffix}`;
    islandG.append(groupText);

    svg.append(islandG);
  }

  // 3. Bottom-center Main Wukong Coordinator nestled waist-deep in his golden pixel cloud
  const workerAgents = options.agents.filter((a) => a.role !== 'coordinator');
  const doneWorkers = workerAgents.filter((a) => a.status === 'done').length;
  const allWorkersDone =
    !options.isSyntheticSingle &&
    workerAgents.length > 0 &&
    doneWorkers === workerAgents.length;

  const coordG = svgEl('g', {
    class: 'wp-coord-group',
    transform: `translate(${layout.coordinator.x}, ${layout.coordinator.y})`,
  });

  const kingWrap = svgEl('g', { class: 'wp-wukong-float' });
  kingWrap.append(renderPixelCoordinatorCloud(170));
  coordG.append(kingWrap);

  // Celebratory twinkling 16-bit golden stars when the whole squad finishes!
  if (allWorkersDone) {
    coordG.append(renderPixelSparkle(-92, -46, 2.8, 'wp-spark-1'));
    coordG.append(renderPixelSparkle(92, -42, 2.6, 'wp-spark-2'));
    coordG.append(renderPixelSparkle(-74, -76, 2.0, 'wp-spark-3'));
    coordG.append(renderPixelSparkle(74, -72, 2.2, 'wp-spark-1'));
  }

  const coordLabel = svgEl('text', {
    x: 0,
    y: 102,
    'text-anchor': 'middle',
    class: 'wp-px-coord-label',
  });
  coordLabel.textContent = options.isSyntheticSingle
    ? '主悟空 · 执行中'
    : `主悟空 · 协调者 · ${doneWorkers}/${workerAgents.length}`;
  coordG.append(coordLabel);

  svg.append(coordG);

  // 4. Clean bottom legend integrated into the sky canvas
  const legend = document.createElement('div');
  legend.className = 'wp-canvas-legend';
  const hasBlocked = islands.some((i) => i.status === 'blocked');
  const items: Array<{ kind: 'done' | 'spark' | 'wait' | 'blocked'; label: string }> = [
    { kind: 'done', label: '任务完成' },
    { kind: 'spark', label: '派工/作业中' },
    { kind: 'wait', label: '等待响应' },
  ];
  if (hasBlocked) {
    items.push({ kind: 'blocked', label: '阻塞告警' });
  }

  for (const item of items) {
    const span = document.createElement('span');
    span.className = 'wp-legend-item';
    if (item.kind === 'spark') {
      const miniSvg = svgEl('svg', {
        viewBox: '0 0 18 14',
        width: 18,
        height: 14,
        'shape-rendering': 'crispEdges',
        'aria-hidden': 'true',
      });
      miniSvg.append(renderPixelSparkle(9, 7, 2.2));
      span.append(miniSvg, document.createTextNode(item.label));
    } else {
      const line = document.createElement('span');
      line.className = `wp-legend-line is-${item.kind}`;
      span.append(line, document.createTextNode(item.label));
    }
    legend.append(span);
  }

  wrap.append(svg, legend);
  return wrap;
}
