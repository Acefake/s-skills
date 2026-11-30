# 行为评测固化：方案

状态：待确认　｜　档位：第2档（新增评测用例与生成脚本，不改插件行为）

## 1. 要解决的问题

1.0.42 的每一项优化，都是靠临时写的评测脚本实测才发现问题、确认效果的：

| 临时脚本 | 测什么 | 发现了什么 |
|---|---|---|
| `route_eval.py` | 带全局规则时，58 条请求各加载哪个技能 | 精简规则不掉准确率；评估说明加两句后 50 → 55 条 |
| `run_task.py` | 在样例项目里跑真实任务，记录技能、子代理、模型 | 加功能时派评审只有 1/5；修 bug 被误拦 3/3 |
| `ab.py` | 同一段对话重放，比较每条消息的注入量 | 提示词钩子每条约 223 → 59 token |

这些脚本放在会话的临时目录，会话结束就没了。下次改规则、钩子或技能描述，只能凭感觉，或者从头再写一遍。

**目标**：把这三类评测固化进仓库，改完跑一条命令就能和上次的结果对比。

## 2. 选型：用 `claude plugin eval`，不引入 promptfoo

| | `claude plugin eval` | promptfoo |
|---|---|---|
| 加载插件的技能和钩子 | 会，原生支持 | 要自己拼 `claude -p` 调用 |
| 新依赖 | 无，Claude Code 自带 | 要装 Node 包 |
| 仓库现状 | `plugins/wukong/evals/` 已有 1 个用例 | 无 |
| 有无插件对照 | 自带 `--ablation with-without` | 要自己做 |
| 报告 | 自带 HTML 报告和 `aggregate-result.json` | 自带 |

选 `claude plugin eval`。它覆盖不了的两件事（注入量、两版规则对比）用一个小脚本补，见第 5 节。

## 3. 它的能力和限制（来自官方文档，部分需实测）

| 能做 | 做不了 |
|---|---|
| 加载插件的技能、钩子（含 `Stop`） | **不加载 `CLAUDE.md`**，全局规则只能用 `append_system_prompt` 注入 |
| `tool_used` 评分器：查某技能有没有加载、某种子代理派了几次、`model` 传了什么 | 没有能跑脚本或看 `git diff` 的评分器 |
| `file_exists`、按路径读文件内容做正则或 LLM 评判 | 每个用例只有一条用户消息，不能模拟多轮 |
| `scaffold_script` 在空目录里先跑一段 bash 搭样例项目（需 `--scaffold`） | 文档没写脚本能不能读到用例目录，所以样例代码要内联在脚本里 |
| 有插件和无插件对照，算分差 | 没有直接看"Stop 钩子拦了几次"的评分器，要实测能不能从 `trace` 里匹配 |

## 4. 用例设计

全局规则和触发用例只各写一处：**用例文件由脚本生成，不手写**。`scripts/render_evals.py` 读 `plugins/wukong/AGENTS.md` 和 `scripts/trigger_cases.json`，生成 `plugins/wukong/evals/` 下的用例，规则通过 `append_system_prompt` 注入。规则或触发用例一改，重新生成即可；`check_marketplace.py` 加一项检查，生成结果和仓库里的不一致就报错。

| 标签 | 用例 | 评分器 | 默认次数 | 估算花费 |
|---|---|---|---|---|
| `smoke` | 现有的 `no-init-on-unrelated`，再加 3 条最常用的路由 | `tool_used` | 1 | < $0.5 |
| `routing` | 58 条触发用例，每条一个用例 | `tool_used`：期望技能至少加载 1 次（多个期望技能用正则的"或"） | 1 | 约 $3 |
| `review` | 样例项目里加功能：要派评审子代理，`subagent_type` 是 `general-purpose`，传了审查角色的模型 | `tool_used` 匹配 `Agent` 的输入，`llm` 判断交付说明里有没有写评审结论 | 3 | 约 $3 |
| `review` | 样例项目里修小 bug：不派评审，也不该被拦 | `tool_used` 的 `Agent` 次数上限 0；`trace` 正则查有没有拦截提示 | 3 | 约 $1 |
| `review` | 只问问题、跑测试：不改代码、不派评审 | 同上 | 2 | < $0.5 |
| `hooks` | 首条消息带完整评估说明，后续只带一句 | `trace` 正则 | 1 | < $0.5 |

样例项目用 1.0.42 实测时那个"购物车"小项目（3 个文件、带 git），代码直接写在 `scaffold_script` 里。

## 5. 补充脚本：`scripts/compare_evals.py`

`claude plugin eval` 每次只评一份插件。改规则时要比较"改前和改后"，做法是：

1. 把当前分支和对比基准（默认 `origin/main`）各导出一份插件到临时目录；
2. 对两份插件跑同一组标签的评测，各写一份 `aggregate-result.json`；
3. 按用例逐条对比：哪些修好了、哪些变坏了、总分变化。

另外，注入量（每条消息多少 token）评测框架给不出，这个脚本顺带用 `claude -p --output-format json` 重放一段固定对话，读 `usage` 计算每轮新增的输入 token。

## 6. 分步实施

| 步骤 | 内容 | 产出 |
|---|---|---|
| 0. 实测确认 | 用 1 个最小用例确认四件事：`append_system_prompt` 能注入整段规则；`Stop` 钩子在评测里会拦；`trace` 里能匹配到拦截提示；`scaffold_script` 能建 git 仓库 | 结论写进方案。任何一项不成立就调整对应用例的评分方式 |
| 1. 生成脚本 | `scripts/render_evals.py` 和对应检查、测试 | 能生成 smoke 和 routing 用例 |
| 2. 评审用例 | 样例项目脚手架和 3 个 review 用例 | review 标签能跑通 |
| 3. 对比脚本 | `scripts/compare_evals.py` | 改前改后一条命令出对比表 |
| 4. 建基线 | 在 1.0.42 上各标签跑一遍，结果摘要写进 `evals/README.md` | 以后的对比基准 |
| 5. 文档 | README「维护」一节写何时跑哪个标签 | — |

## 7. 不做的

- **不进 CI**：每次都要调真实模型、花钱，而且结果有随机波动。改规则、钩子、技能描述时手动跑，发版前跑一遍 `smoke` 和 `review`。
- **不测 Codex、Antigravity**：`claude plugin eval` 只能跑 Claude Code。
- **不做多轮对话评测**：框架不支持，单轮覆盖不到的场景（比如评审后再修）还是靠人工实测。

## 8. 风险

| 风险 | 应对 |
|---|---|
| 规则用 `append_system_prompt` 注入，和真实场景（写在 `CLAUDE.md`）的位置不同，模型对它的重视程度可能不一样 | 第 0 步实测时，同一组路由用例和临时脚本的结果比一下；差距大就在报告里注明 |
| 单次运行有波动，一条用例的变化可能只是随机 | 对比脚本只把"连续两次都变"的用例标成真变化；`routing` 默认 1 次，关键改动时用 `--runs 3` |
| 花费：全量一次约 $8 | 默认只跑 `smoke`；`routing`、`review` 在改了对应部分时才跑；所有命令都带 `--max-cost-usd` |

## 9. 需要你确认

1. 选 `claude plugin eval`、不引入 promptfoo，是否同意。
2. 全量一次约 $8，花费上能不能接受；默认 `smoke` 是否够用。
3. 是否先只做到第 2 步（能跑 routing 和 review），对比脚本和基线以后再说。
