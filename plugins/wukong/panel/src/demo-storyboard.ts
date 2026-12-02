import { STAGE_LABELS, type PipelineState } from './types.js';

export interface DemoStoryboardOptions {
  version: number;
  runId: string;
  nowMs?: number;
  findingFilePathA?: string;
  findingFilePathB?: string;
}

/**
 * Single source of truth for the full 7-role (Coordinator + 6 specialist clones)
 * 26-beat choreographed Wukong working animation storyboard.
 */
export function buildFullSquadDemoState(options: DemoStoryboardOptions): PipelineState {
  const nowMs = options.nowMs ?? Date.now();
  const baseTime = nowMs - 240_000;
  const isoAt = (offsetMs: number) => new Date(baseTime + offsetMs).toISOString();

  return {
    version: options.version,
    runId: options.runId,
    title: '全员演练：悟空 7 角色协同交付全流程',
    tier: 2,
    updatedAt: new Date(nowMs).toISOString(),
    stages: [
      { id: 'spec', label: STAGE_LABELS.spec, status: 'done', summary: 'code-scout 完成只读检索，明确 375px–1440px 页眉规格', updatedAt: isoAt(30_000) },
      { id: 'plan', label: STAGE_LABELS.plan, status: 'done', summary: 'plan-architect 拆解 4 步可验证计划与并行分组', updatedAt: isoAt(60_000) },
      { id: 'implement', label: STAGE_LABELS.implement, status: 'done', summary: 'core-author 与 docs-sync 完成重构、提交锁热修与文档同步', updatedAt: isoAt(185_000) },
      { id: 'verify', label: STAGE_LABELS.verify, status: 'done', summary: 'e2e-tester 复跑 18 项测试与前后截图对比全绿', updatedAt: isoAt(205_000) },
      { id: 'review', label: STAGE_LABELS.review, status: 'done', summary: 'pro-verifier 复核 P0 提交锁修复，给出可合并结论', updatedAt: isoAt(220_000) },
      { id: 'deliver', label: STAGE_LABELS.deliver, status: 'done', summary: '全员 6/6 分身收口完成，主悟空核验交付', updatedAt: isoAt(235_000) },
    ],
    agents: [
      {
        id: 'code-scout',
        name: 'code-scout',
        role: 'research',
        group: '探索与规划',
        status: 'done',
        task: '只读扫描页眉组件、样式断点与历史提交',
        lastMessage: '定位 3 处窄屏按钮溢出热点并输出上下文摘要',
        updatedAt: isoAt(28_000),
      },
      {
        id: 'plan-architect',
        name: 'plan-architect',
        role: 'planner',
        group: '探索与规划',
        status: 'done',
        task: '拆解并行分身计划与 T2 验证门禁',
        lastMessage: '4 步实施计划定稿，划定实现与测试无冲突边界',
        updatedAt: isoAt(58_000),
      },
      {
        id: 'core-author',
        name: 'core-author',
        role: 'author',
        group: '实现与文档',
        status: 'done',
        task: '修复页眉 flex-wrap 换行并补齐提交防连点锁',
        lastMessage: '热修 F-001 提交锁并补齐并发连点单测',
        updatedAt: isoAt(185_000),
      },
      {
        id: 'docs-sync',
        name: 'docs-sync',
        role: 'docs',
        group: '实现与文档',
        status: 'done',
        task: '同步架构文档、术语表与交互规格说明',
        lastMessage: '已更新 4 份项目记忆文档与验收清单',
        updatedAt: isoAt(105_000),
      },
      {
        id: 'e2e-tester',
        name: 'e2e-tester',
        role: 'tester',
        group: '测试与评审',
        status: 'done',
        task: '跑全视口 Playwright 回归并采集前后对比截图',
        lastMessage: '复验 18/18 测试全绿，前后对比截图对齐无溢出',
        updatedAt: isoAt(205_000),
      },
      {
        id: 'pro-verifier',
        name: 'pro-verifier',
        role: 'verifier',
        group: '测试与评审',
        status: 'done',
        task: '独立只读代码评审与风险门禁核验',
        lastMessage: 'F-001 修复核验通过，P0 清零，结论：可合并',
        updatedAt: isoAt(220_000),
      },
    ],
    events: [
      { seq: 1, at: isoAt(10_000), stageId: 'spec', kind: 'stage', message: '[spec] running: 主悟空启动任务，派发检索分身摸底代码' },
      { seq: 2, at: isoAt(15_000), stageId: 'spec', kind: 'agent', message: '@code-scout [working]: 扫描页眉布局组件、样式断点与历史提交' },
      { seq: 3, at: isoAt(28_000), stageId: 'spec', kind: 'agent', message: '@code-scout [done]: 定位 3 处窄屏按钮溢出热点并输出上下文摘要' },
      { seq: 4, at: isoAt(32_000), stageId: 'spec', kind: 'stage', message: '[spec] done: 需求规格定稿，转入规划分身拆步' },
      { seq: 5, at: isoAt(40_000), stageId: 'plan', kind: 'agent', message: '@plan-architect [working]: 拆解 4 步可验证计划与并行分身边界' },
      { seq: 6, at: isoAt(58_000), stageId: 'plan', kind: 'agent', message: '@plan-architect [done]: 4 步实施计划定稿，探索与规划云岛 2/2 完成' },
      { seq: 7, at: isoAt(62_000), stageId: 'plan', kind: 'stage', message: '[plan] done: 计划获批，主悟空并行派发实现与文档分身' },
      { seq: 8, at: isoAt(72_000), stageId: 'implement', kind: 'agent', message: '@core-author [working]: 重构页眉响应式布局与断点间距' },
      { seq: 9, at: isoAt(78_000), stageId: 'implement', kind: 'agent', message: '@docs-sync [working]: 并行同步设计规格、术语表与验收文档' },
      { seq: 10, at: isoAt(95_000), stageId: 'verify', kind: 'screenshot', message: '登记截图 S-001 (header-layout/before): 修复前 720px 按钮重叠' },
      { seq: 11, at: isoAt(105_000), stageId: 'implement', kind: 'agent', message: '@docs-sync [done]: 已同步 4 份项目记忆文档与验收清单' },
      { seq: 12, at: isoAt(115_000), stageId: 'implement', kind: 'agent', message: '@core-author [done]: 完成页眉 flex-wrap 修复并提交本地改动' },
      { seq: 13, at: isoAt(118_000), stageId: 'implement', kind: 'stage', message: '[implement] done: 实现与文档云岛 2/2 完成，转入测试与评审' },
      { seq: 14, at: isoAt(128_000), stageId: 'verify', kind: 'agent', message: '@e2e-tester [working]: 运行 375px–1440px 视口回归并采集修复后截图' },
      { seq: 15, at: isoAt(140_000), stageId: 'verify', kind: 'screenshot', message: '登记截图 S-002 (header-layout/after): 修复后对齐正常' },
      { seq: 16, at: isoAt(148_000), stageId: 'verify', kind: 'agent', message: '@e2e-tester [done]: 18 项单测与视口校验通过，补齐对比截图' },
      { seq: 17, at: isoAt(150_000), stageId: 'verify', kind: 'stage', message: '[verify] done: 初轮 18 项测试与前后截图对比通过' },
      { seq: 18, at: isoAt(154_000), stageId: 'review', kind: 'agent', message: '@pro-verifier [working]: 独立只读审查 diff、并发状态与边界条件' },
      { seq: 19, at: isoAt(165_000), stageId: 'review', kind: 'agent', message: '@pro-verifier [blocked]: 发现 P0 阻塞项 F-001：保存按钮并发连点缺提交锁！' },
      { seq: 20, at: isoAt(175_000), stageId: 'implement', kind: 'agent', message: '@core-author [working]: 主悟空派回热修 F-001，加异步提交锁与按钮禁用' },
      { seq: 21, at: isoAt(185_000), stageId: 'implement', kind: 'agent', message: '@core-author [done]: 热修 F-001 提交锁并补齐并发连点单测' },
      { seq: 22, at: isoAt(195_000), stageId: 'verify', kind: 'agent', message: '@e2e-tester [working]: 复跑并发连点回归测试与全量门禁' },
      { seq: 23, at: isoAt(205_000), stageId: 'verify', kind: 'agent', message: '@e2e-tester [done]: 复验 18/18 测试全绿，前后对比截图对齐无溢出' },
      { seq: 24, at: isoAt(207_000), stageId: 'verify', kind: 'stage', message: '[verify] done: 复验 18/18 全绿，回归门禁通过' },
      { seq: 25, at: isoAt(210_000), stageId: 'review', kind: 'agent', message: '@pro-verifier [working]: 复核 F-001 提交锁补丁与测试证据' },
      { seq: 26, at: isoAt(220_000), stageId: 'review', kind: 'agent', message: '@pro-verifier [done]: F-001 修复核验通过，P0 清零，结论：可合并' },
      { seq: 27, at: isoAt(225_000), stageId: 'review', kind: 'stage', message: '[review] done: 独立评审放行，全员 6/6 分身绿灯通过' },
      { seq: 28, at: isoAt(235_000), stageId: 'deliver', kind: 'stage', message: '[deliver] done: 全流程交付完成，主悟空 · 协调者 6/6 收口庆功' },
    ],
    screenshots: [
      {
        id: 'S-001',
        stageId: 'verify',
        title: '修复前：720px 下按钮重叠',
        caption: 'Save Changes 与相邻操作按钮出现视觉碰撞',
        filePath: 'builtin://demo/before',
        mimeType: 'image/svg+xml',
        group: 'header-layout',
        role: 'before',
        createdAt: isoAt(95_000),
      },
      {
        id: 'S-002',
        stageId: 'verify',
        title: '修复后：flex-wrap 对齐与 12px 间距',
        caption: '375px–1440px 全视口无重叠',
        filePath: 'builtin://demo/after',
        mimeType: 'image/svg+xml',
        group: 'header-layout',
        role: 'after',
        createdAt: isoAt(140_000),
      },
      {
        id: 'S-003',
        stageId: 'verify',
        title: 'T2 自动化校验汇总截图',
        caption: '18 passed / 0 failed，附带并发提交锁与视口检测',
        filePath: 'builtin://demo/evidence',
        mimeType: 'image/svg+xml',
        role: 'evidence',
        createdAt: isoAt(205_000),
      },
    ],
    findings: [
      {
        id: 'F-001',
        severity: 'P0',
        title: '保存按钮在异步提交期间未防重复点击',
        detail: '快速双击 Save Changes 会并发触发两次写请求，后返回的旧响应可能覆盖新状态。已由 core-author 加提交锁并由 pro-verifier 复核通过。',
        filePath: options.findingFilePathA,
        lineStart: 1,
        lineEnd: 12,
        status: 'fixed',
        createdAt: isoAt(165_000),
        updatedAt: isoAt(220_000),
      },
      {
        id: 'F-002',
        severity: 'P1',
        title: '窄屏弹窗关闭后未恢复原按钮焦点',
        detail: '键盘用户按 ESC 关闭图片灯箱后焦点回到 body，建议恢复至触发缩略图。',
        filePath: options.findingFilePathB,
        lineStart: 1,
        lineEnd: 10,
        status: 'open',
        createdAt: isoAt(168_000),
        updatedAt: isoAt(168_000),
      },
      {
        id: 'F-003',
        severity: 'P2',
        title: '状态徽章配色建议统一到语义变量',
        detail: '可将硬编码色值替换为宿主语义变量以适配高对比主题。',
        status: 'fixed',
        createdAt: isoAt(170_000),
        updatedAt: isoAt(215_000),
      },
    ],
  };
}
