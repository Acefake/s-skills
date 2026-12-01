# OpenGame 启发式增强实现计划

- **目标**：在不新增自动技能、不引入外部依赖、不触碰全局规则 `AGENTS.md` 的前提下，将活调试协议、跨文件预检、双视角文档分层、项目技能脚手架与三维验收/行为评测落地到 `plugins/wukong`。
- **规格**：`docs/wukong/specs/2026-12-01-opengame-inspired-enhancements-design.md`
- **技术栈与约束**：Python 3.10+ 标准库、Markdown SKILL.md、`unittest`、`scripts/check_marketplace.py`、`scripts/context_budget.py`；保留未提交文件 `plugins/wukong/hooks/review_gate.py` 不动；不自动执行 git commit/push。

---

## 任务 1（P0）：TDD 实现活调试协议脚本 `protocol.py`

- **文件**：
  - 新增 `plugins/wukong/skills/debug/scripts/protocol.py`
  - 新增 `scripts/test_debug_protocol.py`
- **步骤**：
  1. 先写 `scripts/test_debug_protocol.py`，覆盖：`init` 幂等、`record` 新增与去重累加及 Markdown Top-20 渲染、`match` 阶段/错误码/正则/fileContext 匹配排序、`candidates` 阈值聚合与已晋升排除、`promote` 校验与拒错、`validate` 全部 5 类检查（`file_regex`、`file_must_match`、`cross_ref`、`json_keys`、`command` 成功/失败/超时/`--no-exec`）、`preventionCount` 递增与 `flag(0)`/`block(2)` 退出码、`status` 统计与非法输入边界处理。
  2. 运行 `python -m unittest scripts/test_debug_protocol.py`，确认初始因模块缺失而失败。
  3. 实现 `plugins/wukong/skills/debug/scripts/protocol.py`，确保所有写盘使用临时文件原子替换、UTF-8 编码、POSIX 路径统一匹配、单函数简洁清晰（不超过 50 行、嵌套不超过 3 层）。
  4. 复跑 `python -m unittest scripts/test_debug_protocol.py`，确认全部通过。

## 任务 2（P0）：接入 `debug`、`reflect`、`ask-review`

- **文件**：
  - 修改 `plugins/wukong/skills/debug/SKILL.md`
  - 修改 `plugins/wukong/skills/reflect/SKILL.md`
  - 修改 `plugins/wukong/skills/ask-review/SKILL.md`
- **步骤**：
  1. 在 `debug/SKILL.md` 阶段 1 加入 `docs/project/debug-protocol.md` / `protocol.py match` 查旧坑；阶段 4 加入修复验证后用 `protocol.py record` 沉淀非一次性根因；配套方法补充 `scripts/protocol.py`。
  2. 在 `reflect/SKILL.md` 第 4 步「结构化强制检查」补充 `protocol.py candidates` 候选晋升（经用户确认后 `protocol.py promote`，默认 `action: "flag"`）及 `protocol.py status` 清理零拦截旧规则。
  3. 在 `ask-review/SKILL.md` 第 1 步补充：存在 `docs/project/debug-protocol.json` 且含预检规则时先跑 `protocol.py validate` 并将结果纳入评审材料（不可信外部仓库加 `--no-exec`）。
  4. 核对所有链接指向存在文件，不改动 frontmatter `description`。

## 任务 3（P1）：升级 `project-memory`、`spec`、`project-skills`

- **文件**：
  - 修改 `plugins/wukong/skills/project-memory/SKILL.md`
  - 修改 `plugins/wukong/skills/project-memory/references/templates.md`
  - 修改 `plugins/wukong/skills/spec/SKILL.md`
  - 修改 `plugins/wukong/skills/project-skills/SKILL.md`
- **步骤**：
  1. 在 `project-memory/SKILL.md` 与 `references/templates.md` 增加可选文件 `capabilities.md`（代码底座能力与扩展点清单，限 150 行内）及 `debug-protocol.md` 说明和索引项。
  2. 在 `spec/SKILL.md` 第 1 步补充双视角分层读取（先读 `architecture.md` + `capabilities.md`，实现细节留到实施阶段），第 6 步要求规格顶部附「下游消费索引」表。
  3. 在 `project-skills/SKILL.md` 候选表加入「复现依据（提交数/实例数）」、指导把高频模块最小骨架与扩展点放进 `<技能目录>/assets/`、支持附跨文件预检规则接入 `debug-protocol.json`，并在 `sync` 加入复用频次/稳定性淘汰依据。

## 任务 4（P2）：升级 `control-ui` 与补齐 `evals/` 行为评测

- **文件**：
  - 修改 `plugins/wukong/skills/control-ui/SKILL.md`
  - 新增 `plugins/wukong/evals/debug-investigate-before-fix/`（`prompt.md` + `graders/*.md`）
  - 新增 `plugins/wukong/evals/spec-gate-before-coding/`（`prompt.md` + `graders/*.md`）
  - 新增 `plugins/wukong/evals/ask-review-subagent-dispatch/`（`prompt.md` + `graders/*.md`）
  - 新增 `plugins/wukong/evals/project-skills-explicit-only/`（`prompt.md` + `graders/*.md`）
  - 新增 `plugins/wukong/evals/control-ui-evidence-checklist/`（`prompt.md` + `graders/*.md`）
  - 修改 `plugins/wukong/evals/README.md`
- **步骤**：
  1. 在 `control-ui/SKILL.md` 增加「三维验收结论」小节（运行与控制台健康 / 视觉与交互可用 / 意图对齐）。
  2. 按 `scripts/test_evals.py` 规范创建 5 个行为评测用例与 grader（覆盖 `tool_used`、`tool_order`、`regex`），同步更新 `plugins/wukong/evals/README.md`。
  3. 运行 `python -m unittest scripts/test_evals.py` 验证通过。

## 任务 5：版本锁刷新、全量验证、自审与独立评审

- **步骤**：
  1. 运行 `python scripts/bump_plugin_version.py wukong --refresh`。
  2. 全量运行：
     - `python -m unittest discover -s scripts -p "test_*.py"`
     - `python scripts/check_marketplace.py`
     - `python scripts/context_budget.py`
  3. 按 `code-style` 与 `deslop` 自审全部 diff 与关键调用方。
  4. 按 `ask-review` 派只读子代理做独立评审，修复任何 P0/P1 问题并复查后交付（不自行 commit/push）。
