# 变更记录

每个版本只列对使用者有影响的变化。细节见对应的 [GitHub Release](https://github.com/Acefake/s-skills/releases) 和提交历史。

## 1.0.48

- 移除 `wukong-init` 的子代理角色模型配置，以及技能和评审提醒中的角色模型分配。
- 派发子代理时沿用父会话或宿主及自定义代理的默认模型和推理档位，仅在本次明确指定时传递宿主支持的参数。
- 更新技能全景图与子代理编排图，展示当前派发流程，并新增校验以防止旧角色模型引用重新进入技能。

## 1.0.47

- `prompt-sharpen` 与提示词评估钩子新增固定可见输出规则：无论是否向用户提问，澄清或补全完成后、动手或交棒前都先在回复开头展示精简的「优化后提示词」引用块（目标 / 范围 / 约束与假设 / 验收）。

## 1.0.46

- 移除内置可视化伴侣面板 `wukong-panel`（含 `plugins/wukong/panel/`、三份 MCP 挂载清单与历史设计/计划文档），同步清理 `spec`、`debug`、`run-plan`、`ask-review`、`HOSTS.md` 及宿主参考中的面板联动说明；`wukong-panel` 记入 `RETIRED_SKILLS` 与 `RENAMES.md`。
- 将 `git-worktree` 调整为点名调用（`disable-model-invocation: true`，减少常驻上下文开销），技能总数回归 39（20 自动、19 点名）；清理 `docs/wukong/` 下已落地的历史设计/计划文档，移除冗余的技能编排海报（`wukong-skills-poster` / `render_skills_poster.py`）与过期组件关系图（`wukong.html` / `wukong.architecture.json`）。

## 1.0.42

- 放宽交付前独立评审门槛：第2档起（其他修 bug、加功能、改行为）的代码改动自审后自动派只读 subagent 按 `ask-review` 评审，不再仅限第3档；第0、1档仍只自审。同步更新 `AGENTS.md`、`rules/AGENTS.md`、`code-style`、`wukong-router`、`ask-review` 与 `write-plan` 任务模板，并冻结上一版全局指令为 `full-instructions-v12.txt` 以支持旧配置平滑迁移。
- 会话开始钩子新增学习提醒：本地日志里自上次 `/reflect --me` 查看以来新增的纠正和偏好满 5 条时，在新会话启动时提示一句可运行 `/reflect --me`；看过但没写规则也会重新计数；提醒过后 7 天内不再重复。不派子代理、不自动写规则，关闭日志或个人规则时不提醒。覆盖 Claude Code 与 Codex。
- `/reflect --me` 写入规则后，下次归纳从本次查看时算起，审阅草稿期间新增的纠正不再被跳过。
- 子代理模型分三层，各只写一处：角色定义在 `run-plan/references/subagents.md`，各宿主的「角色默认模型」表在平台参考里，`wukong-init` 的模型块按需覆盖。没配模型块也会分档（Claude Code：检索 `haiku`、规划与审查 `opus`、测试 `sonnet`），技能里不再写死模型名，消除 `wukong-swarm` 与群体作战派发、`why`/`reflect` 默认值之间的矛盾。
- 新增可选角色「实施」（实现者、修复者、写代码的群体工作者），默认继承当前会话模型，旧模型块不会被判为缺失。检索、测试、实施用较弱模型时，同一件事失败或被打回 2 次，第 3 次换回父会话模型。
- `check_marketplace.py` 新增检查：技能正文出现模型名、角色表与 `models.py` 不一致、宿主默认表缺角色时报错。
- 新增 `docs/architecture/wukong-agent-team.html` 子代理编排架构图。
- `check_marketplace.py` 新增漏冻结检查：全局规则相对上一版有变化时，上一版正文必须已冻结为 `full-instructions-vN.txt`。
- 新增 `docs/architecture/wukong-skills-poster.html` 技能编排海报（`scripts/render_skills_poster.py` 生成），刷新全景图与编排图。
- 全局规则精简：合并重复的分档说明，路由表只留技能描述覆盖不到的调用顺序与点名政策，正文约 994 → 783 token。精简前后带规则的路由实测 51/58 与 50/58，唯一差异是单次波动，涉及的路由行没有改。
- 提示词钩子的评估说明加两句：要改代码先加载对口技能再读文件，收拢、精简、重构已有代码走 `code-style`。真实样例项目上 58 条带规则路由 50/58 → 55/58，无新增失败。
- 评审标准统一：新增 `ask-review/references/review-standard.md`，`wukong-review`、`ask-review` 评审模板与 `run-plan` 任务评审共用同一套角度和 P0/P1/P2 分级（原 Critical/Important/Minor 对应 P0/P1/P2）。
- `prompt-sharpen` 钩子同一会话只在第一条消息注入完整评估说明，之后改为一句短提醒。实测 10 轮对话每条从约 223 token 降到约 59 token（省 74%），模糊需求的澄清率与旧版相同（各 4/10）。Claude Code 压缩或 `/clear` 后重新给一次完整说明；Antigravity 暂不缩短。
- 会话自检也认 Codex 的全局规则，以及项目里的 `CLAUDE.md`、`.claude/CLAUDE.md`、`CLAUDE.local.md`、`AGENTS.md`、`AGENTS.override.md`（从当前目录向上找）：规则放在项目约定文件时不再误报「全局技能提示词缺失」。
- 理清 `deslop`（只管本次 diff）与 `code-style`（清已有死代码、多余校验）的触发边界；触发评测 58/58。
- 档位按改动性质定，不按文件数：单文件里加功能、新增导出或改行为也是第2档，要派评审。实跑发现模型曾以「只改了一个文件」为由跳过评审。
- 新增 Claude Code `Stop` 钩子 `review_gate.py`：本轮改了代码（10 行以上或新增导出、函数定义）却没派评审子代理时，拦一次让模型派 `ask-review` 或写明第0/1档理由，第二次直接放行。`WUKONG_REVIEW_GATE=0` 关闭。`ask-review` 在 Claude Code 上改用 `general-purpose` 并按审查角色传模型，不用 `Explore`。

## 1.0.41

- 简化 11 个较长技能名称（总数仍为 38，5 个 `wukong-*` 与 `prompt-sharpen` 保持不变）：`brainstorming` → `spec`、`writing-plans` → `write-plan`、`executing-plans` → `run-plan`、`systematic-debugging` → `debug`、`e2e-testing` → `e2e`、`requesting-code-review` → `ask-review`、`receiving-code-review` → `fix-review`、`refactor-architecture` → `refactor`、`show-me-your-work` → `worklog`、`technical-writing` → `tech-doc`、`remotion-create` → `remotion`。旧名记入 `RETIRED_SKILLS` 与 `RENAMES.md`，并冻结上一版全局指令为 `full-instructions-v11.txt` 以支持旧配置平滑迁移。
- 精简重写 `README.md`，并在顶部介绍区直接嵌入最新渲染的 `docs/architecture/wukong-panorama.png` 技能全景图。

## 1.0.40

- 新增点名技能 `project-skills`（技能总数 37 → 38，自动 20、点名 18，零常驻开销）：支持 `init`（从当前代码库 5 类高信号源提炼项目专属高频工作流，经 3 条硬门槛过滤与候选表勾选后按 `author-skill` 规范落盘为项目级 `SKILL.md`）与 `sync`（核对过期路径/命令/流程，确认后最小改动更新或淘汰）。

## 1.0.39

- 新增独立点名技能 `wukong-swarm`（技能总数 36 → 37，自动 20、点名 17，零常驻开销）：把原 `executing-plans/references/swarm.md` 升级为独立入口，避开与 Antigravity 内置 `/swarm` 同名冲突；Antigravity 下显式授权调用原生群体留言板，Claude Code / Codex 自动回退至子代理与 worktree 并行，`executing-plans` 改为链接指向 `wukong-swarm`。

## 1.0.38

- 吸收 16 篇 Vibe Coding 工程实践精华（零新增技能、零常驻上下文增量）：
  - `control-ui`：新增「视觉验收极端条件」清单（超长文本、暗色对比度、窄屏溢出、空表单与弹层遮挡）。
  - `author-skill`：新增「写作准则（省、准、稳）」，明确 500 行上限、三目录加载分工、具体自问/禁令/硬关卡写法与 description 防反吸经验。
  - `deslop`：增加过度抽象与多余包装层的“跑通后减法自问”。
  - `brainstorming`：在规格自检增加反向压力自问（失败条件、10 倍规模/多实例状态与隐性假设）。
  - `requesting-code-review`、`handoff`、`reflect`：补齐独立评审上下文隔离（不传推理辩护）、`/compact`/`/clear` 前临时 `HANDOFF.md` 落盘即删用法、以及沉淀规则前的生效边界防误伤核对。

## 1.0.37

- 新增点名技能 `db-migration`（技能总数 35 → 36，自动 20、点名 16，零常驻开销）：排查大表锁表、非空列默认值与并发索引风险，按 expand-contract 零停机拆步并核对回滚。
- 增强 `wukong-review`：新增 `--security` 安全专项模式，覆盖鉴权越权（IDOR）、注入、XSS/SSRF、密钥泄露与高危配置依赖清单。
- 对齐 Antigravity 钩子防呆：`git_guard.py` 兼容 Antigravity `PreToolUse(run_command)` 协议（命中危险 git 命令、敏感文件、密钥或 5MB 大文件时返回 `force_ask`），并挂入 `plugins/wukong/hooks.json`。
- 收紧 `prompt-sharpen`、`systematic-debugging`、`wukong-review`、`requesting-code-review`、`project-memory`、`code-style` 的触发边界，消除明确任务与闲聊误触发；Haiku 58 条触发评测全部 `project-memory`/`wukong-proposal`/`wukong-review`/`brainstorming` 及闲聊用例均通过（48/58）。

## 1.0.36

- 触发评测与全景图闭环校验：`check_marketplace.py` 新增 `trigger_cases.json` 覆盖率检查与 `wukong-panorama.html` 卡片/策略/计数同步校验；`bump_plugin_version.py` 自动同步更新全景图版本号，并补齐 `handoff` 与 `reflect` 最新卡片。
- 记忆三件套轻闭环：在 `commit-pr`、`handoff`、`project-memory` 之间补上职责分工与收尾软提醒，零常驻上下文增量。
- 增强 `git_guard.py` 确定性防呆：`git add` 拦截疑似敏感文件（放行 `.env.example` 等模板），`git commit` 扫描暂存区的敏感文件名、高置信度密钥模式（私钥/AWS/GitHub/API Key）与超过 5MB 的大文件并弹窗确认。

## 1.0.35

- 新增点名技能 `handoff`（技能总数 34 → 35，自动 20、点名 15，常驻上下文预算不变）：把当前会话的目标、分支与精确提交状态、已验证证据、踩坑与下一步接续提示词压缩成紧凑交接文档。
- 优化 `reflect`：补齐单条明确教训的轻量快路（≤10 行修改跳过 3+1 子代理），前台暴露 `--add` 直接记个人规则，并修复 Antigravity 与 Windows 下的会话日志定位。
- 增强 `brainstorming`（先查代码再沿决策树前沿逐问澄清）与 `project-memory`（按需支持 `glossary.md` 领域术语表同步）。
- 修复 Antigravity 插件列表未识别 `wukong` 图标：在 `plugins/wukong/plugin.json` 补上顶层 `"logo": "icon.png"`，并在 `check_marketplace.py` 校验相对路径与文件存在性。

## 1.0.34

- 文档只描述当前版本：重写 README、架构说明和全景图，精简 CHANGELOG 与 RENAMES，删除 `docs/wukong/` 下的历史计划和规格。

## 1.0.33

- `executing-plans` 的并行群体作战改为 Antigravity 原生群体协调者说明的中文译本；其他宿主改用可用的子代理派发。

## 1.0.32

- 修复 Antigravity 对笼统提示词静默丢弃评估提醒：钩子不再附带 `metadata.user_markdown`。

## 1.0.31

- 技能从 43 个精简到 34 个（自动 20、点名 14）：删除 `interrogate`、`apple-glass`、`theme-factory`、`html-mockup`、`automate-me`；`no-comments` 并入 `deslop`，`unslop` 并入 `technical-writing`，`finishing-a-development-branch` 并入 `commit-pr`，`swarm` 并入 `executing-plans`。
- 支持的宿主改为 Codex、Claude Code、Antigravity，移除 Cursor、WorkBuddy、CodeBuddy。
- `wukong-init` 按宿主给检索、规划、审查、测试四个子代理角色配模型和推理档位。
- `prompt-sharpen` 钩子在提示词笼统时显示一行提示，并记录最近 50 次触发结果；后台运行提醒不再匹配引号和 heredoc 里的命令。

## 1.0.30

- 初始化统一为 `wukong-init`，删除 `setup-s-instructions`、`setup-s-models` 和六角色模型配置；子代理默认继承当前会话模型。
- Antigravity 接入 `prompt-sharpen` 钩子。
- 修复 T3 Code 包装消息导致短回复误触发、使用日志误记。

## 1.0.29

- 删除 `orca-bots`。

## 1.0.28

- 五个 `orca-bot-*` 合并为 `orca-bots`。

## 1.0.27

- 新增五个 Orca bot 技能。

## 1.0.26

- 插件图标从 1.11 MB 压缩到 25.5 KB。

## 1.0.25

- `wukong-mode`、`wukong-agent`、`figure-it-out`、`timed-loop`、`using-git-worktrees`、`subagent-driven-development` 并入 `executing-plans`；删除 `pptx`、`pdf`、`xlsx`。
- 全景图改为单独维护，不再参与 `check_marketplace.py` 检查。

## 1.0.23

- 24 个 `principle-*` 并入所属技能的 `references/principles/`，常驻上下文约减少三分之一。

## 1.0.19

- 新增点名技能 `mcp-builder`、`remotion-create`、`theme-factory`。
- 本地使用日志先脱敏再截断，避免密钥前缀落盘。
- 会话开始钩子同进程检查全局规则，启动耗时约减半。

## 1.0.18

- Codex 钩子路径检查与迁移（`codex_hooks.py`）。

## 1.0.17

- 新增本地使用日志 `~/.wukong/journal.db` 和 `reflect --me` 个人规则。
- 常驻上下文设上限，`check_marketplace.py` 超限即失败。
- 低频技能改为点名调用；小改动归第 1 档，独立评审只在第 3 档或高风险改动时派。

## 1.0.16

- 写入确认统一用宿主的提问工具。

## 1.0.15

- 子代理模型推荐按本机可用模型计算，支持次选模型。

## 1.0.14

- 全局规则新增只读检索派发授权；提示词评估说明压缩到约 310 token。

## 1.0.13

- 适配 CodeBuddy。

## 1.0.12

- 插件名从 `s-wukong` 改为 `wukong`，六个 `s-` 技能改为 `wukong-` 前缀。

## 1.0.10

- 插件名从 `s-atlas` 改为 `s-wukong`。
