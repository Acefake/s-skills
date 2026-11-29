# 子代理模型分层：方案

状态：已实现（选项 A；实施默认继承；升级阈值 2 次；保留 wukong-init 模型配置；随 1.0.42 发布）　｜　档位：第3档（跨模块、改派发规则与脚本）　｜　目标版本：随 1.0.42 或单独 1.0.43

## 1. 要解决的问题

子代理用哪个模型，现在分散在 6 处，互相有矛盾：

| 位置 | 现状 | 问题 |
|---|---|---|
| `run-plan/references/subagents.md` | 四角色 + 取值顺序：用户点名 → 模型块 → 技能自带默认 → 继承 | 主规则，但"技能自带默认"没有统一出处 |
| `wukong-init/SKILL.md` §4 | 每个宿主各角色的推荐模型 | 只在初始化时用；没配模型块时派发不看它 |
| `claude-code-tools.md` | 按技能写死：how 讲解 `opus`、探索 `sonnet`/`haiku`；reflect 工具视角 `sonnet`；why 调查 `sonnet`；群体作战 `sonnet`；worklog"父级 sonnet 就用 opus" | 和 init 推荐表不一致（why 调查属于"检索"，init 推荐 `haiku`，这里写 `sonnet`） |
| `antigravity-tools.md` | 再写一遍四角色默认映射 | 和 init 表重复 |
| `how`/`why`/`reflect` SKILL.md | 各写一句"没有模型块时用较快/最强的模型" | 第四套描述 |
| `wukong-swarm/SKILL.md` | 所有工作者用主模型，不许为省钱换模型 | 和 `claude-code-tools.md` 群体作战写 `sonnet` 直接矛盾 |

另外：
- 写代码的实现者"一律继承"，没有配置入口，想做"强模型规划、便宜模型执行"只能每次口头点名。
- 便宜模型做不好时没有兜底规则。
- 没有检查能发现以上不一致，以后改一处漏一处还会再出现。

## 2. 目标与不做的事

**目标**
1. 模型选择分三层，每层只在一个地方写。
2. 加可选的"实施"角色，默认继承，不配置行为不变。
3. 统一的升级规则：便宜模型失败两次换主模型。
4. 加自动检查，防止再写死模型名或角色表不同步。

**不做**
- 不改全局指令 `AGENTS.md`（不需要冻结新版本）。
- 不改派不派子代理的门槛（仍是第2档起派评审）。
- 不改日常改动由主模型直接做的方式。
- 不做固定子代理 bot（另议）。

## 3. 新架构

```
第1层 角色定义   run-plan/references/subagents.md
                 唯一定义：有哪些角色、哪些子代理属于哪个角色、默认推理档位、升级规则
        │
第2层 宿主默认   wukong-router/references/<宿主>-tools.md 里一张「角色默认模型」表
                 只写"角色 → 模型名"，没有模型块时派发用它，wukong-init 推荐也引用它
        │
第3层 用户配置   全局指令里的模型块（/wukong-init 写入）
                 覆盖第2层；用户本次点名再覆盖第3层
```

取值顺序（写进 `subagents.md`）：**用户本次点名 → 模型块该角色行 → 宿主默认表该角色行 → 继承父会话**。

技能正文只写"派一个 X 角色"，不写模型名，也不再写"没有模型块时用……"。

### 3.1 角色表（第1层）

| 角色 | 适用的子代理 | 默认档位 | 新增/变化 |
|---|---|---|---|
| 检索 | 只读检索派发、`how` 探索者、`why` 调查者、读项目的只读子代理 | medium | — |
| 规划 | `how` 讲解者、`why` 综合者、`reflect` 判断/发散/综合、群体作战方案综合 | high | — |
| 审查 | `ask-review` 评审、`run-plan` 任务评审与终审、`reflect` 工具视角、`worklog` 复看 | high | 并入 `worklog`；要求尽量与父会话不同系列 |
| 测试 | 复现、回归、跑测试、实测验证、群体作战验证工作者 | medium | — |
| 实施 | `run-plan` 实现者与修复者、群体作战里写代码的工作者 | 不传 | **新增，可选** |

### 3.2 宿主默认表（第2层）

| 角色 | Claude Code | Codex | Antigravity |
|---|---|---|---|
| 检索 | `haiku` | 继承 | `flash_lite` |
| 规划 | `opus` | 继承 | `pro` |
| 审查 | `opus` | 继承 | `pro` |
| 测试 | `sonnet` | 继承 | `flash` |
| 实施 | 继承 | 继承 | `inherit` |

- Codex 全写"继承"：账号里有哪些模型名无法预先确定，沿用现有"无法确认名字就写继承"的原则；用户可用 `/wukong-init` 配。
- "实施"在所有宿主默认继承，保证不配置时行为不变。
- 宿主拒绝表里的名字时，沿用现有规则：去掉模型参数重派一次并说明。

### 3.3 升级规则（写进 `subagents.md`）

检索、测试、实施三个角色用的模型弱于父会话时：同一件事失败或被评审打回 **2 次**，第 3 次改用父会话模型（不传模型），并在交付时说明换过。规划、审查角色不降级也不升级。

## 4. 行为变化（Claude Code，未配置模型块时）

| 子代理 | 现在 | 改后 | 影响 |
|---|---|---|---|
| `how` 探索者 | `sonnet` 或 `haiku` | `haiku` | 略省 |
| `how` 讲解者 | `opus` | `opus` | 不变 |
| `why` 调查者 | `sonnet` | `haiku` | 更省，可能查得没那么细 |
| `why` 综合者 | `opus` | `opus` | 不变 |
| `reflect` 判断/发散/综合 | `opus` | `opus` | 不变 |
| `reflect` 工具视角 | `sonnet` | `opus` | 更强、更贵 |
| `ask-review` / 任务评审 / 终审 | 继承 | `opus` | 父会话是 opus 时不变；是 sonnet 时变强 |
| 只读检索派发 | 继承 | `haiku` | 更省 |
| 测试、复现、验证 | 继承 | `sonnet` | 父会话是 opus 时更省 |
| 群体作战工作者 | `sonnet`（与 `wukong-swarm` 矛盾） | 写代码的继承，验证的 `sonnet` | 消除矛盾 |
| `worklog` 复看 | 父级 sonnet 才用 opus | 审查角色 `opus` | 规则统一 |
| `run-plan` 实现者 | 继承 | 继承（可配） | 不变 |

已配置模型块的用户：除新增的"实施"行外，行为不变。

**待你决定：** 第2层是否在没配模型块时生效。
- **A（推荐）生效**：不配置也有"检索/测试便宜、规划/审查强"的分工，即上表。
- **B 不生效**：没配模型块就全部继承，第2层只作为 `/wukong-init` 的推荐值。行为最保守，但 how/why/reflect 会失去现在的模型区分，全用主模型。

## 5. 改动清单

| # | 文件 | 改动 |
|---|---|---|
| 1 | `plugins/wukong/skills/run-plan/references/subagents.md` | 角色表加"实施"、`worklog`；取值顺序改为四步；写升级规则；删"技能自带默认" |
| 2 | `plugins/wukong/skills/wukong-router/references/claude-code-tools.md` | 新增「角色默认模型」表；删 how/reflect/why/群体作战/worklog 小节里的写死模型名，改成"按角色" |
| 3 | `plugins/wukong/skills/wukong-router/references/codex-tools.md` | 新增「角色默认模型」表（全继承）；群体作战点名模型改为按角色 |
| 4 | `plugins/wukong/skills/wukong-router/references/antigravity-tools.md` | 第 40 行的映射改成「角色默认模型」表，加"实施" |
| 5 | `plugins/wukong/skills/how/SKILL.md`、`why/SKILL.md`、`reflect/SKILL.md` | 删"没有模型块时用……"句，只保留角色归属 |
| 6 | `plugins/wukong/skills/worklog/SKILL.md` | 复看子代理标为"审查"角色 |
| 7 | `plugins/wukong/skills/wukong-swarm/SKILL.md` | "所有工作者用主模型"改为：写代码的按"实施"、验证的按"测试"；用户点名仍优先 |
| 8 | `plugins/wukong/skills/run-plan/implementer-prompt.md` | 注释"Omit model to inherit"改为按"实施"角色 |
| 9 | `plugins/wukong/skills/wukong-init/SKILL.md` §4 | 角色表加"实施"（可选）；推荐模型改为引用各宿主默认表，不再重复写 |
| 10 | `plugins/wukong/skills/wukong-init/scripts/models.py` | `ROLES` 拆成 `REQUIRED_ROLES`（原四个）+ `OPTIONAL_ROLES`（实施）；缺"实施"不算 missing/outdated；`render` 只在给了时写出；`resolve` 里实施默认继承、不传档位 |
| 11 | `scripts/check_marketplace.py` | 新增两项检查（见第 6 节） |
| 12 | `scripts/test_models.py` 等 | 补测试（见第 6 节） |
| 13 | `CHANGELOG.md`、版本锁、README/架构文档中提到"四个角色"的地方 | 同步 |

## 6. 验证

**新增检查（`check_marketplace.py`）**
1. 模型名白名单：`opus`、`sonnet`、`haiku`、`fable`、`pro`、`flash`、`flash_lite` 等写成代码形式（反引号）时，只允许出现在三份宿主参考的「角色默认模型」表与工具参数说明行、`wukong-init/SKILL.md`、`subagents.md` 的格式示例里。其他技能出现即失败。
2. 角色同步：`models.py` 的 `REQUIRED_ROLES + OPTIONAL_ROLES` 与 `subagents.md` 角色表第一列一致，且三份宿主默认表都覆盖全部角色。

**新增测试**
- 老模型块只有四个角色：`--show` 不报 missing，`resolve` 里实施为继承、档位为空。
- 写入含"实施"的模型块后能读回；未知角色仍报错。
- 两项新检查各有一个故意违规的用例能被拦下。

**命令**
```bash
python3 scripts/check_marketplace.py
```
```bash
python3 -m unittest discover -s scripts -p "test_*.py"
```
预期：全部通过。改完按第3档规则派只读评审子代理复审。

## 7. 风险与回退

| 风险 | 应对 |
|---|---|
| 方案 A 下 why 调查改用 `haiku`，质量下降 | 有升级规则兜底；仍不满意可在模型块把检索配成 `sonnet` |
| 宿主默认表里的名字在某账号不可用 | 沿用现有规则：被拒就去掉模型参数重派并说明 |
| 白名单检查误报正常文字（如 archify 里的 `inheritance`） | 只匹配反引号包住的完整模型名，并只扫描 `skills/` 下的 Markdown |
| 回退 | 所有改动在一个提交里，`git revert` 即可；模型块格式向后兼容，不影响已配置用户 |

## 8. 需要你确认

1. 第 4 节选 **A** 还是 **B**。
2. "实施"默认继承，是否同意（推荐同意）。
3. 升级阈值"2 次"是否合适。
4. 随 1.0.42 一起发，还是单独发 1.0.43。
