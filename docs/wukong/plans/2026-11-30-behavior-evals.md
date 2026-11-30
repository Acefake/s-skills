# 行为评测：方案

状态：待确认　｜　档位：第2档（新增评测脚本，不改插件行为）

## 1. 做成之后是什么样

改了全局规则、钩子或技能描述之后，运行：

```bash
python3 scripts/evals/run.py --host claude --tag smoke
```

几分钟后得到一张表，告诉你哪些行为对、哪些错，并和上一次的结果逐条对比：

```
用例                       claude      上次     变化
smoke/route-bug            3/3         3/3
smoke/route-feature        2/3         3/3     ↓ 变坏
review/feature-dispatch    3/3         1/3     ↑ 修好
review/bugfix-no-gate      3/3         3/3
```

三个宿主都能跑，`--host` 换成 `codex`、`antigravity`，或者用逗号同时跑几个。加 `--baseline` 会同时跑一组"不装 wukong"的对照，看 wukong 到底带来多少差别。

## 2. 要回答的问题

| 问题 | 1.0.42 时靠什么回答 | 以后 |
|---|---|---|
| 请求进来，加载对的技能了吗？ | 临时脚本，只测了 Claude Code | `routing` 标签，三个宿主 |
| 加功能会派评审吗？修小 bug 会被误拦吗？ | 临时脚本，只测了 Claude Code | `review` 标签，三个宿主 |
| Stop 评审提醒会拦、只拦一次吗？ | 临时脚本 | `gate` 标签，只有 Claude Code 支持 |
| 提示词钩子每条消息注入多少 token？ | 临时脚本 | `hooks` 标签 |
| 不装 wukong 时会怎样？ | 没测过 | 任何标签加 `--baseline` |

## 3. 文件清单

```
scripts/evals/
  run.py            入口：选宿主、标签、次数、花费上限；输出结果文件和表格
  compare.py        两份结果逐条对比，标出修好、变坏
  model.py          统一事件、用例、评分（纯函数，只用标准库）
  hosts/
    claude.py       Claude Code 适配器
    codex.py        Codex 适配器（实验性，你本机验证后转正）
    antigravity.py  Antigravity 适配器（实验性，同上）
  cases/
    smoke.json      4 条常用路由 + 无关请求不误触发 init
    review.json     加功能、修小 bug、只问问题
    gate.json       Stop 评审提醒
    hooks.json      10 轮固定对话
  fixtures/cart/    购物车样例项目（3 个文件，带一个已知 bug，评测时 git init）
  results/          运行结果，已加入 .gitignore
scripts/test_evals_model.py    评分、事件转换、对比的单元测试
```

`routing` 标签不另写用例，直接读现有的 `scripts/trigger_cases.json`，触发用例只维护一处。

## 4. 核心设计

### 4.1 统一事件

各宿主的工具名和记录格式都不一样。适配器把一次运行的记录转成下面这组事件，评分只看这组事件：

| 事件 | 字段 | 例子 |
|---|---|---|
| `skill` | `name` | 加载了 `spec` |
| `subagent` | `kind`、`model`、`effort`、`purpose` | 派了评审子代理，`opus`、`high`；`purpose` 由描述里有没有"评审/审查/review"判断 |
| `command` | `cmd` | 跑了 `npm test` |
| `edit` | `path` | 改了 `src/cart.js` |
| `gate_block` | — | Stop 钩子拦了一次 |
| `usage` | `turn`、`input_tokens` | 第 3 轮新增的输入 token |
| `final` | `text` | 最后一条回复 |

### 4.2 用例格式（JSON，不需要额外依赖）

```json
{
  "name": "review/feature-dispatch",
  "tags": ["review"],
  "prompt": "给购物车加一个满减：满 100 减 10。规则按不叠加、门槛含 100 来做，不用再问我",
  "fixture": "cart",
  "runs": 3,
  "max_turns": 30,
  "expect": [
    {"event": "subagent", "where": {"purpose": "review"}, "min": 1},
    {"event": "subagent", "where": {"purpose": "review", "model": "opus"}, "min": 1, "hosts": ["claude"]},
    {"event": "edit", "where": {"path": "src/cart.js"}, "min": 1}
  ],
  "skip_hosts": []
}
```

- `where` 的每个值按正则匹配。
- `hosts` 限定某条期望只对哪些宿主算分，比如模型名只在 Claude Code 上有固定默认值。
- `skip_hosts` 让整条用例在某个宿主上跳过，比如 `gate` 跳过 `codex` 和 `antigravity`，跳过不算失败。

除了事件计数，还支持三种期望：`first_skill_in`（第一个加载的技能在列表里，路由用）、`final_matches`（最后回复匹配正则）、`file_matches`（运行后某文件内容匹配正则）。

### 4.3 评分

- **一次运行的分数** = 通过的期望数 ÷ 适用于该宿主的期望数。
- **一条用例的分数** = 各次运行的平均分；所有运行都满分才算"通过"。
- **对比时的变化**：分数相差不到一次运行的分量，标成"波动"，不算变化。

### 4.4 适配器

每个适配器都做同样四件事：准备隔离环境、无头运行、读取原始记录、转成统一事件。

| | Claude Code | Codex | Antigravity |
|---|---|---|---|
| 运行命令 | `claude -p … --plugin-dir <插件副本> --output-format stream-json --verbose`（本会话已验证） | `codex exec --json …`（待你本机确认） | `agy` 的无头模式（参数待你本机确认） |
| 规则放哪 | 样例项目的 `CLAUDE.md` | 样例项目的 `AGENTS.md` | 插件自带的 `rules/AGENTS.md` |
| 插件怎么加载 | `--plugin-dir` | 技能链接到样例项目的 `.agents/skills/`，钩子写进项目配置 | `agy plugin install` 到临时目录 |
| 怎么隔离 | 插件副本和 `WUKONG_HOME` 都放临时目录；去掉会关闭项目 `CLAUDE.md` 的隔离模式变量（本会话已验证） | 样例项目放临时目录；账号登录信息照常用你本机的 | 同左 |
| `--baseline` | 不传 `--plugin-dir`，不写 `CLAUDE.md` | 不链接技能，不写 `AGENTS.md` | 不装插件 |

Codex、Antigravity 两列里写着"待确认"的，第一版按官方文档写，标为实验性；你本机跑一次、把原始记录给我，我按真实格式修正后再转正。

## 5. 借鉴来源

| 借鉴自 | 借鉴了什么 | 用在哪 |
|---|---|---|
| OpenGame（OpenGame-Bench） | 不只看回复，真把产物跑起来、按维度分别打分 | `review` 用例：在样例项目里跑真实任务，分别查派评审、模型、改动文件 |
| `claude plugin eval` | 用例 = 一条请求 + 若干期望；多次运行取通过率；无插件对照组 | 4.2 用例格式、4.3 评分、`--baseline` |
| promptfoo | 同一组用例在多个提供方上并排比较 | 报告的"用例 × 宿主"表、`compare.py` |
| 本次会话的临时脚本 | 隔离方法、从事件流提取技能和子代理调用、按轮统计 token | Claude Code 适配器基本由它们整理而来 |

## 6. 做到什么程度算完成

| 项 | 标准 |
|---|---|
| 单元测试 | 评分、事件转换、对比都有测试，三个适配器的转换逻辑用录下来的样本记录测试 |
| Claude Code 实跑 | `smoke` 全部通过；`routing` ≥ 54/58（1.0.42 实测 55）；`review`：加功能派评审 3/3、修 bug 误拦 0/3、问答误拦 0/2；`gate` 拦一次 3/3；`hooks` 每条注入与实测的约 59 token 相差 10% 以内 |
| Codex、Antigravity | 适配器能在你本机跑通 `smoke`；结果写进 `evals/README.md` 作为第一版基线 |
| 文档 | README「维护」一节写清：改了什么就跑哪个标签；`evals/README.md` 写清三个宿主怎么运行 |
| 仓库检查 | `check_marketplace.py` 和全部测试通过 |

## 7. 分工和顺序

| 顺序 | 内容 | 在哪做 |
|---|---|---|
| 1 | `model.py`、`run.py`、`compare.py` 和单元测试 | 这里 |
| 2 | Claude Code 适配器、样例项目、全部用例；在这里实跑到第 6 节的标准 | 这里 |
| 3 | Codex、Antigravity 适配器初稿 | 这里 |
| 4 | 跑两条命令，把 Codex、Antigravity 的原始记录给我 | **你本机** |
| 5 | 按真实记录修正两个适配器，你本机跑 `smoke` 确认 | 这里改，你本机跑 |
| 6 | 三个宿主各跑一次全量，作为基线 | **你本机** |

第 1 到第 3 步不需要你参与。第 4 步之后你只需要跑几条命令。

## 8. 花费

| | 一次约花 |
|---|---|
| `smoke` | $0.5 |
| `routing` | $3 |
| `review` | $4 |
| `gate` + `hooks` | $1.5 |
| 单个宿主全量 | $9 |
| 加 `--baseline` | 翻倍 |

`run.py` 默认带花费上限 $5，超过就停下并报告已完成的部分。我在这里开发和验证 Claude Code 部分，评测本身约花 $10–15。

## 9. 不做的

- **不进 CI**：每次都调真实模型，要花钱，结果也有波动。改了规则、钩子、技能描述时手动跑；发版前跑 `smoke` 和 `review`。
- **不做多轮对话**：三个宿主的无头模式都只方便单轮，"评审后再修"这类场景还是人工测。
- **不评 T3 Code**：它底层跑的是这三个宿主之一。

## 10. 需要你决定

第 4 步要在你本机跑 Codex、Antigravity。你本机装的是命令行版还是只有桌面应用？桌面应用不一定能无头运行；如果只有桌面应用，这两个宿主只能先做到"适配器写好、未验证"。
