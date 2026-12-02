# Codex 宿主参考

仅在当前宿主需要工具、模型、子代理或安装配置时阅读。任务流程与角色职责仍由对应技能定义；本文件集中维护平台差异。按技能名分节的内容中，阶段和步骤编号指对应技能正文；不是要求每次读取全部章节。模型和工具以当前会话实际可用能力为准，保留已有用户配置。

文中 `agents/`、`skills/` 路径相对于插件根目录；派发或读取前解析成当前安装位置的绝对路径。按技能命名的章节对应原技能正文，角色职责不在这里重新定义。

## 使用边界

- 只执行当前任务已授权的动作；工具存在不扩大任务范围。
- 读取配置不等于配置已实际生效；真实派发、读取与运行结果分别记录。
- 缺少子代理、浏览器或持久调度能力时说明限制，能顺序完成的部分继续；不编造工具或假装已并行。

## 基本操作

- 本地开发用仓库安装脚本将技能链接到项目 `.agents/skills/`，新会话确认发现的路径。
- 使用当前会话提供的子代理工具；未提供时不改配置强行启用，按顺序执行或报告能力缺失。
- 工作区、浏览器与定时能力先使用当前宿主提供的工具。原生创建的工作区由原生工具归档，不能凭目录名推断所有权。
- 定时请求只有在持久调度工具保存成功后才算建立；会话内等待不是持久任务。

## 通用工具对照

以下为通用工具表中当前宿主的一列；技能正文中的通用动作按此映射。

| 通用动作 | 当前宿主对应能力 |
|---|---|
| 派一个子智能体 | 用话派。当前版本默认开启。直接说 “spawn two agents”、“delegate this work in parallel” 或 “use one agent per point”，并写明等齐再汇总。CLI 用 `/subagents` 看线程。IDE 有后台面板时，面板在输入框上方。也听从 `AGENTS.md` 和 skill 里要求分派的句子。[Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) |
| 能写文件的通用类型 | 内置 `worker`（实现和修复）。要固定模型就写 `~/.codex/agents/<name>.toml`（设过 `CODEX_HOME` 就用那个目录）。必填 `name`、`description`、`developer_instructions`。同名盖过内置。自定义智能体继承父级的权限、provider 和 MCP，不能改沙箱 |
| 只读探索 | 内置 `explorer`。提示词里可以要求不改文件。文档写明这不会变成单独的只读沙箱，子智能体继承父级这一轮的沙箱和审批 |
| 向用户提问的工具 | `request_user_input`（只有主对话能用，子智能体不能问） |
| 后台运行和取结果 | 提示词里写 “Wait for all, then summarize”。并发上限是 `~/.codex/config.toml` 里 `[agents].max_concurrent_threads_per_session`（旧名 `max_threads`），不写时由 Codex 自己选默认。没有文档化的单独取结果工具名 |
| 指定模型 | 见下面「Codex 怎么指定模型」。不要把其他宿主的模型名写进来 |
| 子智能体在哪里跑 | 子智能体文档没有云端运行或基础分支参数。本地 Codex 跟父级同一套沙箱，在本机跑。ChatGPT Work 是另一套托管环境，不要套过来。从别的分支开始：把 SHA 写进提示词 |
| 让主对话定时醒来 | 使用 `run-plan` 的「反复检查直到通过」。先检查当前宿主的持久调度能力；没有时使用会话内检查并明确限制。 |
| 写 SKILL.md | 跑 `/author-skill`。目录按本文件对应技能的章节 |

## 角色默认模型

账号里有哪些模型名无法预先确定，默认全部继承；想分档就用 `wukong-init` 写模型块。

| 角色 | 默认模型 |
|---|---|
| 检索 | 继承 |
| 规划 | 继承 |
| 审查 | 继承 |
| 测试 | 继承 |
| 实施 | 继承 |

## author-skill

按上面的步骤写。文档化的项目位置包括 `.agents/skills/<技能名>/SKILL.md`。个人目录没有在这次核对的 Codex 文档里写成唯一路径时，先放仓库里的 `skills/<技能名>/SKILL.md`，并告诉用户。

## comment-sicko

用话派一个只读的子智能体，点名内置 `explorer`，或一个自定义智能体。提示词写明先完整读对应技能的 SKILL.md，不要改应用代码。这句话不会变成单独的只读沙箱。

## how

探索用内置 `explorer`（检索角色），讲解用通用智能体（规划角色），模型按[公共派发规则](../../run-plan/references/subagents.md#模型)取到才点名。复杂情况写成：Spawn one explorer subagent per angle. Wait for all, then spawn one explainer. 点不出两个不同模型时，说一句这次没有换模型。提示词里的「不要改文件」不会变成单独的只读沙箱。

## reflect

提示词写成：Spawn three subagents. Judgment and divergent use model \<规划角色模型\>. Tooling uses model \<审查角色模型\>. Wait for all three. Then spawn one synthesizer on the planning model. 取到 `继承` 的角色不写 uses model 这一句。自定义智能体继承父级 MCP。提示词可以要求审查者不要改 skill 文件；这不会变成单独的只读沙箱。模型名用这次账号里真有的。

## Codex 怎么指定模型

这里说的是本地 Codex（CLI、IDE、桌面应用）。ChatGPT Work 是另一套托管环境，不要把它的界面套过来。官方文档：[Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)、[配置进阶](https://learn.chatgpt.com/docs/config-file/config-advanced)。没有带 `model` 参数的独立 `Task` 工具。

默认不点名模型，子智能体继承父级。检索、规划、审查、测试、实施五个角色按[公共派发规则](../../run-plan/references/subagents.md#模型)取模型和档位，在提示词里点名（“uses model \<模型\> with model_reasoning_effort \<档位\>”）；模型是 `继承` 时只点名档位。用户本次指定模型时以用户为准。模型名必须是这次账号里真有的，档位只写该模型支持的。

用户自己写的自定义智能体放 `~/.codex/agents/<name>.toml`（设过 `CODEX_HOME` 就用那个目录），必填 `name`、`description`、`developer_instructions`，可写 `model` 和 `model_reasoning_effort`；文件里的值优先于口头点名。自定义智能体继承父级的权限、provider 和 MCP，文件里不能改这些。内置 `worker` 做实现，`explorer` 做读得多的探索，`default` 是通用兜底。

`[agents].default_subagent_model` 是全体一个默认值，拉不开多个审查者。profile 是整次进程的覆盖，不是某个子智能体的模型开关。并发上限是 `~/.codex/config.toml` 里 `[agents].max_concurrent_threads_per_session`（旧名 `max_threads`）。

## run-plan：并行群体作战

提示词写成：Spawn N subagents in parallel. Wait for all of them, then summarize. 写代码的工作者是实施角色，验证工作者是测试角色，按公共派发规则取到模型时写 “each uses model \<模型\> with model_reasoning_effort \<档位\>”。模型名必须是这次账号里真有的。

从非默认分支开始时，把 SHA 写在提示词里。未核实：有没有把子智能体放到另一台机器的参数。子智能体文档只写了跟父级同一套沙箱。并发很多时，看 `[agents].max_concurrent_threads_per_session`，不写则由 Codex 自己选默认。

## run-plan：反复检查

先检查当前宿主是否提供持久调度或唤醒工具；有则按用户授权保存完成条件，没有时才使用下面的会话内检查。在提示词里写明完成条件和“做完这一轮就停，由父对话再决定要不要再派”。需要守着时，用一个子智能体反复跑检查，父对话等它返回再决定。CLI 的 `/subagents` 用来看线程，不是计时器。

## why

自定义智能体继承父级的 MCP，文件里不能改 MCP。调查（检索角色）可以点名内置 `explorer`，综合是规划角色。提示词写成：Spawn one subagent per evidence source. Wait for all, then spawn one synthesizer. Do not edit files. 按公共派发规则取到模型才点名。提示词禁止改文件，不会变成单独的只读沙箱。

## worklog

审查角色，必须和父会话不同：取到 `继承` 或与父会话同名时，点名另一个这次账号里真有的模型，或点名一个已经写好、模型不同的自定义智能体。`default_subagent_model` 拉不开系列。

## deslop：注释审查子代理

用话派一个子智能体，点名内置 `explorer`。提示词只写：先读 `skills/deslop/references/comment-sicko.md`，再审这个范围。文档写明这不会变成单独的只读沙箱。

## 内置联动：Wukong Panel 独立小窗伴侣（自动开启）

Codex CLI / Desktop / IDE 可通过 `wukong` 内置的 Wukong Panel 挂载本地 stdio MCP + `127.0.0.1` 浏览器伴侣（运行 `powershell -NoProfile -File plugins/wukong/panel/scripts/setup_codex.ps1` 或在 `~/.codex/config.toml` 配 `[mcp_servers.wukong_panel]` 并加 `--web`）。当前会话检测到 `wukong_panel_open` 工具且进入第 2 档及以上任务或并行分身时，**开工先调 `wukong_panel_stage(resetBeforeUpdate: true)` + `wukong_panel_open({ openBrowser: true })`** 自动弹出独立无边框 `--app=` 小窗（不可用时回退默认浏览器），并在首条回复给出可点击的 `http://127.0.0.1:<端口>/` 入口提示；随后持续同步阶段、7 角色分身、截图与评审项。未配置时静默忽略。
