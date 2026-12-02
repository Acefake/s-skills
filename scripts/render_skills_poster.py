#!/usr/bin/env python3
"""Render docs/architecture/wukong-skills-poster.html: every skill grouped, with auto/named policy read from SKILL.md.

Fails when a skill is missing from the groups or the purpose table, so the poster cannot silently go stale.
    python3 scripts/render_skills_poster.py
"""
import re, pathlib, html
ROOT = pathlib.Path(__file__).resolve().parents[1]
SK = ROOT / 'plugins/wukong/skills'
def named(n):
    return bool(re.search(r'^disable-model-invocation:\s*true', (SK/n/'SKILL.md').read_text(encoding='utf-8'), re.M))
PURPOSE = {
 'wukong-router':'拿不准时选技能','wukong-init':'初始化规则与模型','architect':'写码前定模块边界','worklog':'长任务逐条记决定',
 'handoff':'交接给下个会话','wukong-swarm':'群体并行协作','prompt-sharpen':'需求模糊先澄清','project-memory':'维护项目档案',
 'spec':'新功能先定方案','write-plan':'拆成可验证步骤','run-plan':'按计划派子代理','git-worktree':'规范建删工作区','debug':'先查根因再修','tdd':'先写失败测试',
 'test-strategy':'定每层测什么','code-style':'规范与交付自审','deslop':'清本次 diff 代码腔','ask-review':'做完派评审核验',
 'fix-review':'核实后再改','wukong-review':'审 PR、分支、安全','commit-pr':'提交、开 PR、收尾','release':'打 tag 写发版说明',
 'how':'讲代码怎么运行','why':'查设计理由与取舍','refactor':'找浅模块出重构报告','archify':'画架构图、流程图','db-migration':'零停机数据库迁移',
 'impeccable':'界面设计与性能','control-ui':'驱动浏览器点一遍','control-cli':'驱动命令行与 TUI','wukong-panel':'像素分身与进度面板','mcp-builder':'写 MCP Server',
 'remotion':'用 React 做视频','e2e':'端到端与偶发失败','docx':'Word 文档','tech-doc':'README、RFC 写作','wukong-proposal':'写方案、策划',
 'author-skill':'新建或大改技能','project-skills':'提取项目专属技能','reflect':'把教训写进技能',
}
CARDS = [
 ('入口与协作','编排、长任务与群体','#4f6bed','入',[('入口与配置',['wukong-router','wukong-init']),('工作模式',['architect','worklog','handoff','wukong-swarm'])]),
 ('开发主流程','需求 → 执行 → 收尾','#1f9d55','</>',[('需求到执行',['prompt-sharpen','project-memory','spec','write-plan','run-plan','git-worktree']),
   ('调试、测试与质量',['debug','tdd','test-strategy','code-style','deslop']),('审查与收尾',['ask-review','fix-review','wukong-review','commit-pr','release'])]),
 ('理解与界面','读懂系统、动手操作','#e8710a','◎',[('理解与架构',['how','why','refactor','archify','db-migration']),('界面与真实操作',['impeccable','control-ui','control-cli','wukong-panel','mcp-builder','remotion'])]),
 ('测试、文档与维护','专项测试、写作、技能自身','#d93a6a','✎',[('专项测试',['e2e']),('文档与写作',['docx','tech-doc','wukong-proposal']),('技能维护',['author-skill','project-skills','reflect'])]),
]
allsk = [s for c in CARDS for _,g in c[4] for s in g]
actual = sorted(p.name for p in SK.iterdir() if (p/'SKILL.md').is_file())
assert sorted(allsk) == actual, set(actual) ^ set(allsk)
assert set(PURPOSE) == set(actual)
auto = sum(not named(s) for s in actual)
def chip(s):
    mark = '<i class="dot named" title="点名调用"></i>' if named(s) else '<i class="dot" title="自动选用"></i>'
    return f'<li>{mark}<b>{s}</b><span>{PURPOSE[s]}</span></li>'
cards = ''
for title, sub, color, icon, groups in CARDS:
    n = sum(len(g) for _, g in groups)
    body = ''.join(f'<h4>{h}</h4><ul>{"".join(chip(s) for s in g)}</ul>' for h, g in groups)
    cards += f'''<section class="card worker" style="--c:{color}"><header><span class="ic">{html.escape(icon)}</span><div><h3>{title}<em>{n}</em></h3><p>{sub}</p></div></header>{body}</section>'''
version = __import__('json').loads((ROOT/'plugins/wukong/plugin.json').read_text())['version']
page = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>wukong 技能编排</title><style>
:root{{--bg:#f4f6fb;--ink:#1d2129;--muted:#5b6170;--card:#ffffffd9;--line:#dfe3ee;--blue:#3d5afe;--green:#1f9d55;--chipbg:#f6f7fb}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#14161c;--ink:#e8eaf0;--muted:#9aa1b2;--card:#1d2029e6;--line:#2c313d;--chipbg:#232733}}}}
:root[data-theme="dark"]{{--bg:#14161c;--ink:#e8eaf0;--muted:#9aa1b2;--card:#1d2029e6;--line:#2c313d;--chipbg:#232733}}
*{{box-sizing:border-box}} html,body{{margin:0;background:var(--bg);color:var(--ink)}}
body{{font-family:"PingFang SC","Microsoft YaHei","Noto Sans CJK SC","WenQuanYi Zen Hei",sans-serif}}
.page{{position:relative;max-width:1280px;margin:0 auto;padding:44px 40px 40px;overflow:hidden}}
.arc{{position:absolute;border-radius:50%;border:42px solid;opacity:.55;pointer-events:none}}
.a1{{width:420px;height:420px;top:-250px;right:-120px;border-color:#ffc94d transparent transparent transparent;transform:rotate(-20deg)}}
.a2{{width:520px;height:520px;top:420px;left:-430px;border-color:transparent #5b7cff transparent transparent}}
.a3{{width:380px;height:380px;bottom:120px;right:-300px;border-color:transparent transparent transparent #ff7a59}}
.top{{display:grid;grid-template-columns:1fr 560px;gap:36px;align-items:center;position:relative}}
.brand{{font-weight:800;font-size:30px;letter-spacing:.5px}} .brand span:nth-child(1){{color:#3d5afe}} .brand span:nth-child(2){{color:#e8710a}} .brand span:nth-child(3){{color:#1f9d55}} .brand small{{font-size:14px;color:var(--muted);font-weight:500;margin-left:8px}}
h1{{font-size:52px;line-height:1.18;margin:18px 0 16px;font-weight:800;letter-spacing:-1px}} h1 .p{{color:#3d5afe}} h1 .e{{color:#1f9d55}}
.lead{{font-size:19px;line-height:1.6;color:var(--muted);margin:0}}
.win{{background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:0 20px 50px #2a3a8a1f;overflow:hidden}}
.win .bar{{height:38px;display:flex;gap:8px;align-items:center;padding:0 16px;border-bottom:1px solid var(--line)}} .win .bar i{{width:12px;height:12px;border-radius:50%;display:block}}
.win .body{{display:grid;grid-template-columns:150px 1fr}}
.win nav{{padding:14px 10px;border-right:1px solid var(--line);font-size:14px;color:var(--muted)}} .win nav div{{padding:9px 10px;border-radius:8px}} .win nav .on{{background:#3d5afe1a;color:var(--ink);font-weight:700}}
.win .set{{padding:14px 18px}} .crumb{{font-size:14px;color:var(--muted);margin-bottom:6px}} .crumb b{{color:var(--ink)}}
.row{{display:flex;justify-content:space-between;align-items:center;padding:9px 0;border-bottom:1px solid var(--line);font-size:14px}} .row:last-child{{border:0}}
.row small{{display:block;color:var(--muted);font-size:12px}} .sel{{border:1px solid var(--line);border-radius:8px;padding:6px 12px;min-width:150px;font-family:ui-monospace,Menlo,monospace;font-size:13px;background:var(--chipbg)}} .sel:after{{content:" ▾";color:var(--muted)}}
.flow{{display:grid;grid-template-columns:1fr 60px 1fr;align-items:center;margin:40px 0 6px;position:relative}}
.big{{background:var(--card);border:1.5px solid #3d5afe55;border-radius:18px;padding:20px 24px;display:flex;align-items:center;gap:16px;box-shadow:0 10px 30px #3d5afe14}}
.big.ex{{border-color:#1f9d5566;box-shadow:0 10px 30px #1f9d5514}}
.big .logo{{width:46px;height:46px;border-radius:12px;display:grid;place-items:center;color:#fff;font-weight:800;font-size:20px;background:conic-gradient(#3d5afe,#1f9d55,#e8710a,#d93a6a,#3d5afe)}}
.big h2{{margin:0;font-size:26px}} .tag{{margin-left:auto;font-size:15px;padding:5px 14px;border-radius:20px;background:#3d5afe1f;color:#3d5afe;font-weight:600}} .ex .tag{{background:#1f9d551f;color:#1f9d55}}
.arrow{{text-align:center;font-size:30px;color:#3d5afe}}
.under{{display:grid;grid-template-columns:1fr 60px 1fr;text-align:center;color:var(--muted);font-size:16px}}
.hub{{display:flex;justify-content:center;margin:26px 0 22px;position:relative}}
.hub .pill{{background:var(--card);border:1.5px solid #3d5afe55;border-radius:40px;padding:14px 34px;display:flex;gap:14px;align-items:center;font-size:24px;font-weight:800;box-shadow:0 10px 30px #3d5afe1a}}
.hub .pill small{{font-size:14px;font-weight:500;color:var(--muted)}} .stack{{font-size:28px}}
.workers{{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;position:relative}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;box-shadow:0 8px 26px #1d212914;backdrop-filter:blur(6px)}}
.worker header{{display:flex;gap:12px;align-items:center;margin-bottom:6px}} .ic{{width:44px;height:44px;border-radius:50%;background:var(--c);color:#fff;display:grid;place-items:center;font-weight:800;font-size:17px;flex:none}}
.worker h3{{margin:0;font-size:19px}} .worker h3 em{{font-style:normal;font-size:13px;color:var(--c);margin-left:8px;border:1px solid var(--c);border-radius:10px;padding:0 7px}} .worker header p{{margin:2px 0 0;color:var(--muted);font-size:13px}}
.worker h4{{margin:12px 0 6px;font-size:12.5px;color:var(--c);letter-spacing:.5px}}
.worker ul{{list-style:none;margin:0;padding:0;display:grid;gap:5px}}
.worker li{{display:grid;grid-template-columns:10px auto 1fr;gap:7px;align-items:baseline;background:var(--chipbg);border-radius:8px;padding:5px 8px;font-size:12.5px}}
.worker li b{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}} .worker li span{{color:var(--muted);text-align:right;font-size:12px}}
.dot{{width:8px;height:8px;border-radius:50%;background:var(--c);display:block;transform:translateY(1px)}} .dot.named{{background:transparent;border:1.5px solid var(--c)}}
.bottom{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:18px;margin-top:22px;position:relative}}
.ic.sm{{width:32px;height:32px;font-size:14px}} .bottom h3{{margin:0 0 10px;font-size:20px;display:flex;gap:10px;align-items:center}} .bottom h3 small{{font-size:14px;color:var(--muted);font-weight:500}}
.bottom p,.bottom li{{font-size:14.5px;line-height:1.55;margin:0}} .bottom ul{{margin:0;padding:0;list-style:none;display:grid;gap:6px}}
.bottom li{{padding:6px 10px;border-radius:8px}} .bottom li.on{{background:#3d5afe14}} .bottom li b{{margin-right:6px}}
code{{font-family:ui-monospace,Menlo,Consolas,monospace;background:var(--chipbg);border:1px solid var(--line);border-radius:6px;padding:1px 6px;font-size:13px}}
.hl{{border-radius:12px;padding:1px 10px;font-weight:700}} .hl.b{{background:#3d5afe1f;color:#3d5afe}} .hl.g{{background:#1f9d551f;color:#1f9d55}}
.legend{{margin-top:16px;display:flex;justify-content:space-between;color:var(--muted);font-size:13px;position:relative}} .legend .dot{{display:inline-block;--c:#5b6170;margin:0 6px 0 14px}}
@media (max-width:900px){{.page{{padding:24px 16px}} .top,.flow,.under,.bottom{{grid-template-columns:1fr}} .workers{{grid-template-columns:1fr}} .arrow{{transform:rotate(90deg)}} h1{{font-size:36px}}}}
</style></head><body><div class="page">
<i class="arc a1"></i><i class="arc a2"></i><i class="arc a3"></i>
<div class="top"><div>
 <div class="brand"><span>wu</span><span>ko</span><span>ng</span><small>{version} · {len(actual)} 个技能</small></div>
 <h1>主模型<span class="p">规划</span>，<br>角色子代理<span class="e">执行</span></h1>
 <p class="lead">主模型选技能、定档、规划和裁决；检索、实施、测试、审查交给角色子代理，按角色取模型。Claude Code、Codex、Antigravity 共用同一套规则。</p>
</div>
<div class="win"><div class="bar"><i style="background:#ff5f57"></i><i style="background:#febc2e"></i><i style="background:#28c840"></i></div>
 <div class="body"><nav><div>⚙ 设置</div><div class="on">◈ 子代理模型</div><div>☰ 全局规则</div><div>⚑ 钩子</div><div>✦ 个人规则</div></nav>
 <div class="set"><div class="crumb">wukong-init › <b>角色模型</b></div>
  <div class="row"><div>规划<small>讲解、综合、判断</small></div><div class="sel">opus · high</div></div>
  <div class="row"><div>审查<small>评审、任务评审、终审</small></div><div class="sel">opus · high</div></div>
  <div class="row"><div>检索<small>探索、调查、只读检索</small></div><div class="sel">haiku · medium</div></div>
  <div class="row"><div>测试<small>复现、回归、验证</small></div><div class="sel">sonnet · medium</div></div>
  <div class="row"><div>实施<small>实现者、修复者（可选）</small></div><div class="sel">继承</div></div>
 </div></div></div>
</div>
<div class="flow"><div class="big"><div class="logo">主</div><h2>主模型</h2><span class="tag">规划</span></div><div class="arrow">→</div>
 <div class="big ex"><div class="logo">子</div><h2>角色子代理</h2><span class="tag">执行</span></div></div>
<div class="under"><div>选技能 · 定档 · 规划 · 自审 · 裁决</div><div></div><div>检索 · 实施 · 测试 · 审查</div></div>
<div class="hub"><div class="pill"><span class="stack">☰</span>wukong 技能编排<small>{auto} 个自动选用 · {len(actual)-auto} 个点名调用</small></div></div>
<div class="workers">{cards}</div>
<div class="bottom">
 <section class="card"><h3><span class="ic sm" style="--c:#3d5afe">档</span>定档 <small>按改动性质，不按文件数</small></h3><ul>
  <li><b>第0档</b>文案、注释、配置值：看 diff 就交付</li>
  <li><b>第1档</b>一两个文件的小改动、小范围修 bug：只自审</li>
  <li class="on"><b>第2档起</b>加功能、新增导出、改行为：自审后派 <code>ask-review</code> 评审</li></ul></section>
 <section class="card"><h3><span class="ic sm" style="--c:#e8710a">钩</span>本地钩子 <small>不占上下文</small></h3>
  <p>会话自检 · 提示词优化（首条完整、之后一句）· 使用日志 · git 守卫。</p>
  <p style="margin-top:8px">改了代码却没派评审，<span class="hl b">Stop 钩子</span>在结束前提醒一次。</p></section>
 <section class="card"><h3><span class="ic sm" style="--c:#1f9d55">宿</span>三个宿主</h3>
  <p><span class="hl b">Claude Code</span> <span class="hl g">Codex</span> <span class="hl b">Antigravity</span></p>
  <p style="margin-top:8px">用 <code>/wukong-init</code> 写入全局规则、覆盖角色模型；<code>/reflect --me</code> 把纠正归纳成个人规则。</p></section>
</div>
<div class="legend"><div><i class="dot"></i>自动选用<i class="dot named"></i>点名调用</div><div>未配置模型块时显示 Claude Code 的宿主默认值</div></div>
</div></body></html>'''
out = ROOT / 'docs/architecture/wukong-skills-poster.html'
out.write_text(page, encoding='utf-8', newline='\n'); print(out, auto)
