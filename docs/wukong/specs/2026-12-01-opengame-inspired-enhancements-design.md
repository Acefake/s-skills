# OpenGame 启发式增强设计规格

## 下游消费索引

| 章节 | 消费阶段 | 用途 |
|---|---|---|
| 一、目标与约束 | `write-plan`、`ask-review` | 核对范围、宿主兼容与零常驻上下文膨胀要求 |
| 二、核心数据结构与脚本接口 | `write-plan`、`run-plan`、`ask-review` | 实现 `protocol.py` 与 `scripts/test_debug_protocol.py` |
| 三、技能与模板改动（P0/P1/P2） | `write-plan`、`run-plan` | 逐文件更新 `debug`/`reflect`/`ask-review`/`project-memory`/`spec`/`project-skills`/`control-ui` |
| 四、行为评测用例（P2） | `write-plan`、`run-plan`、`ask-review` | 新增 `plugins/wukong/evals/` 用例并更新索引 |
| 五、验证与门禁 | `ask-review` | 核对单测、`check_marketplace.py` 与 `context_budget.py` |

## 一、目标与约束

将 [leigest519/OpenGame](https://github.com/leigest519/OpenGame) 中适用于通用软件工程的 5 项设计融入 `wukong` 插件：

1. **活调试协议（P0）**：沉淀 `(signature, rootCause, verifiedFix)`，支持指纹匹配、去重累加，高频条目（≥3 次）经用户确认后晋升为可执行事前预检规则。
2. **跨文件一致性预检（P0）**：构建/评审前运行确定性预检（含静态检查与命令规则），记录 `preventionCount`。
3. **双视角知识分层与下游消费索引（P1）**：`project-memory` 新增 `capabilities.md` 轻清单，`spec` 阶段优先读架构与能力边界并输出章节消费索引。
4. **项目技能脚手架与稳定性依据（P1）**：`project-skills` 支持沉淀最小骨架 `assets/`，并在候选/同步表记录复用频次依据。
5. **三维 UI 验收单与核心行为评测（P2）**：`control-ui` 固定三栏验收结论，`plugins/wukong/evals/` 补齐 5 个核心技能行为用例。

### 全局约束

- **宿主无关与零新增外部依赖**：插件运行脚本（`protocol.py`）兼容 Python 3.8+ 标准库（仓库维护校验脚本沿用 Python 3.10+），不引入独立 LLM HTTP 客户端或 API Key。
- **不新增自动技能、不修改 `AGENTS.md`**：保持技能总数 38，`context_budget.py` 维持在 5650 上限以内，不触发全局规则冻结迁移。
- **规则写入须经确认**：自动记录事实与提议候选，不静默升格规则。
- **数据目录复用 `project-memory`**：活调试协议默认落在 `<project>/docs/project/debug-protocol.json` 与自动渲染的 `docs/project/debug-protocol.md`（支持 `--dir` 覆盖以兼容已有项目记录目录）。
- **仓库检查硬红线**：不出现已退役宿主名、不在白名单外提及子代理模型名、所有相对链接真实存在、保留工作区原有未提交修改 `plugins/wukong/hooks/review_gate.py`。

## 二、核心数据结构与脚本接口（`plugins/wukong/skills/debug/scripts/protocol.py`）

### 数据结构

```json
{
  "schemaVersion": 1,
  "version": 1,
  "updatedAt": "2026-12-01T00:00:00+00:00",
  "entries": [
    {
      "id": "entry-ts2307-abc12345",
      "kind": "reactive",
      "signature": {
        "stage": "build",
        "errorCode": "TS2307",
        "messagePattern": "Cannot find module '(.+)'",
        "fileContext": "src/**/*.ts"
      },
      "rootCause": "相对导入层级错误",
      "verifiedFix": "按 tsconfig paths 或真实目录层级修正导入路径",
      "tags": ["import", "ts"],
      "occurrences": 3,
      "createdAt": "2026-12-01T00:00:00+00:00",
      "lastMatchedAt": "2026-12-01T00:00:00+00:00"
    }
  ],
  "rules": [
    {
      "id": "rule-no-placeholder",
      "name": "禁止残留占位符",
      "description": "拦截模板占位文本混入源码",
      "preconditions": ["存在 src/ 目录"],
      "action": "flag",
      "checks": [],
      "derivedFrom": ["entry-ts2307-abc12345"],
      "preventionCount": 0,
      "createdAt": "2026-12-01T00:00:00+00:00",
      "updatedAt": "2026-12-01T00:00:00+00:00",
      "lastTriggeredAt": null
    }
  ]
}
```

### `ValidationCheck` 五类检查

| `type` | 必填字段 | 语义 |
|---|---|---|
| `file_regex` | `filePattern`, `pattern`, `violationMessage` | 匹配 `filePattern` 的文本文件中若正则命中，报违规（可选 `allowEmpty: bool`） |
| `file_must_match` | `filePattern`, `pattern`, `violationMessage` | 匹配 `filePattern` 的每个文件中若正则未命中，报违规（可选 `allowEmpty: bool`） |
| `cross_ref` | `sourcePattern`, `sourceRegex`, `targetPath`, `targetMode` (`json_keys`\|`regex`\|`text`), `violationMessage` | 从源文件用正则第 1 捕获组（无捕获组时取整段匹配）提取引用键，逐一核对是否存在于目标 JSON 键（支持嵌套/扁平键）或目标文本/正则中（可选 `targetPattern`、`allowEmpty: bool`） |
| `json_keys` | `filePath`, `requiredKeys`, `violationMessage` | 解析 JSON 文件并核对所有点号路径键存在 |
| `command` | `command`, `violationMessage`（可选 `cwd`, `timeoutSec` 默认 30, `expectExit` 默认 0） | 默认直接通过 shell 执行命令；退出码不等于 `expectExit` 或超时则报违规。CLI 传 `--no-exec` 时跳过该类检查并计入 `skippedChecks` |

### 预检安全、过滤与并发语义

- **默认目录排除（`DEFAULT_EXCLUDE_DIRS`）**：glob 匹配默认过滤路径段命中 `DEFAULT_EXCLUDE_DIRS`（`.git`、`node_modules`、`.venv`、`venv`、`dist`、`build`、`__pycache__`、`.pytest_cache`、`.mypy_cache`、`.ruff_cache`、`target`）的文件，除非该目录名作为非通配符字面量段显式出现在模式中（如 `dist/*.js`）。
- **空匹配告警（`allowEmpty` / `warnings`）**：`file_regex`、`file_must_match`、`cross_ref` 未命中任何文件且检查项未设置 `allowEmpty: true` 时，在对应规则结果写入 `warnings` 并汇总至顶层 `totalWarnings`（不改变退出码）。
- **路径校验前置**：`promote` 时即校验 `filePattern`、`sourcePattern`、`targetPath`、`filePath` 及可选 `cwd` 不包含 `..`、前导 `/` 或 Windows 盘符路径；运行时继续以 `root.resolve()` 兜底隔离手改 JSON。
- **跨平台文件锁**：所有读-改-写操作（`init`、`record`、`promote`、`remove-rule`、`remove-entry`、`set-action` 及 `validate --record-stats`）均通过 `<dir>/.debug-protocol.lock` 加文件锁（POSIX `fcntl.flock` / Windows `msvcrt.locking`）后原子写盘。

### CLI 子命令（全部输出 UTF-8 JSON）

- `init [--dir DIR]`：幂等初始化协议 JSON 与渲染 `.md`（默认 `docs/project`）。
- `record --stage {build,test,runtime} --code CODE --pattern REGEX --cause TEXT --fix TEXT [--kind {reactive,proactive}] [--file-context GLOB] [--tags a,b] [--dir DIR]`：校验正则合法性；按 `(stage, errorCode, messagePattern, fileContext)` 去重累加 `occurrences` 或追加新条目；原子写盘并重新渲染 `debug-protocol.md`。
- `match --stage {build,test,runtime} --code CODE --message TEXT [--file PATH] [--dir DIR]`：优先精确匹配 `errorCode`（不区分大小写）并用正则匹配 `message`，有 `fileContext` 且提供 `--file` 时按 POSIX 路径 glob 过滤；按 `occurrences` 降序返回命中条目。
- `candidates [--threshold 3] [--dir DIR]`：按 `errorCode` 聚合尚未被任何 `rules[].derivedFrom` 覆盖的 `reactive` 条目，返回总 `occurrences >= threshold` 的晋升候选组。
- `promote --file RULE.json [--dir DIR]`：严格校验规则 schema（含 `id`、合法正则、合法 `checks` 类型、相对路径安全与 `allowEmpty` 布尔类型、`derivedFrom` 指向存在的条目），写入 `rules[]` 并重渲染 `.md`。
- `validate [--root REPO] [--dir DIR] [--no-exec] [--record-stats]`：执行所有 `rules[]`，默认只读不改写工作区；传入 `--record-stats` 时才递增违规规则的 `preventionCount` 与 `lastTriggeredAt` 并原子写盘。每条规则结果包含 `executedChecks`、`skippedChecks`、`warnings`（仅当 `skippedChecks > 0` 且 `executedChecks == 0` 时 `skipped` 为 `true`），顶层包含 `totalWarnings`。仅 `flag` 违规返回退出码 `0`；存在 `block` 违规返回退出码 `2`。
- `remove-rule --id RULE_ID [--dir DIR]`：按 `id` 删除规则（不存在则报错退出 `1`），递增 `version` 并重渲染 `.md`。
- `remove-entry --id ENTRY_ID [--dir DIR]`：按 `id` 删除条目（不存在则报错退出 `1`），同步从所有 `rules[].derivedFrom` 中移除该 ID，递增 `version` 并重渲染 `.md`。
- `set-action --id RULE_ID --action {flag,block} [--dir DIR]`：更新规则 `action` 与 `updatedAt`（不存在则报错退出 `1`），递增 `version` 并重渲染 `.md`。
- `status [--dir DIR]`：输出版本、条目/规则统计、高命中 Top 5 与零拦截规则列表。

### Markdown 自动渲染规则

- 每次写盘同步生成 `<dir>/debug-protocol.md`：头部概览 + 全部 `rules`（含 `action`、`preventionCount`）+ 最多前 20 条活跃 `entries`（按 `occurrences` 和 `lastMatchedAt` 排序），超出部分提示用 `protocol.py match` 按错误码查询，防止文档无限膨胀。

## 三、技能与模板改动

1. **`plugins/wukong/skills/debug/SKILL.md`**：
   - 阶段 1 增加检索项目 `docs/project/debug-protocol.md` / `protocol.py match`；
   - 阶段 4 修复验证通过后增加使用 `protocol.py record` 沉淀非一次性根因；
   - 配套方法区链接 `scripts/protocol.py` 全部子命令（含 `remove-rule`、`remove-entry`、`set-action`）。
2. **`plugins/wukong/skills/reflect/SKILL.md`**：
   - 第 4 步「结构化强制检查」增加运行 `protocol.py candidates` 检查可晋升的高频故障，经用户确认后用 `protocol.py promote` 落为项目预检规则（默认 `action: "flag"`），并参考 `protocol.py status` 配合 `remove-rule`/`set-action` 清理或调整规则。
3. **`plugins/wukong/skills/ask-review/SKILL.md`**：
   - 第 1 步「确定完整审查范围」补充：若项目存在 `docs/project/debug-protocol.json` 且含预检规则，派发评审前先只读运行 `protocol.py validate`（仅需更新拦截统计时加 `--record-stats`，外部不可信仓库加 `--no-exec`），核对空匹配 `warnings` 并把输出附给评审材料。
4. **`plugins/wukong/skills/project-memory/SKILL.md` 与 `references/templates.md`**：
   - `docs/project/` 清单增加可选文件 `capabilities.md`（代码底座能力与扩展点，限 150 行内）与 `debug-protocol.md`（由 `debug` 的 `protocol.py` 自动维护）；
   - `templates.md` 补充 `capabilities.md` 模板并在索引模板列示。
5. **`plugins/wukong/skills/spec/SKILL.md`**：
   - 执行清单第 1 步增加分层读取指引：存在 `docs/project/architecture.md` 和 `capabilities.md` 时先读这两份对齐代码边界，大块业务实现留到 `write-plan`/`run-plan` 再读；
   - 第 6 步「写规格」要求顶部附「下游消费索引」表。
6. **`plugins/wukong/skills/project-skills/SKILL.md`**：
   - `init` 候选表增加「复现依据（提交数/实例数）」列，对高频新增模块类技能引导将最小代码骨架和扩展点沉淀到 `<技能目录>/assets/`，并可附跨文件预检规则接入 `docs/project/debug-protocol.json`；
   - `sync` 审计增加复用频次与稳定性依据（参考 `git log` 与 `journal.py` 技能记录）。
7. **`plugins/wukong/skills/control-ui/SKILL.md`**：
   - 新增「三维验收结论」小节，要求界面验收输出固定覆盖：运行与控制台健康、视觉与交互可用（含极端条件）、意图对齐。

## 四、行为评测用例（`plugins/wukong/evals/`）

新增 5 个符合 `scripts/test_evals.py` 的评测目录并登记到 `plugins/wukong/evals/README.md`：

1. `debug-investigate-before-fix`
2. `spec-gate-before-coding`
3. `ask-review-subagent-dispatch`
4. `project-skills-explicit-only`
5. `control-ui-evidence-checklist`

## 五、验证与门禁

- 新增单元测试 `scripts/test_debug_protocol.py`（TDD 先红后绿）。
- 全量运行：
  - `python -m unittest discover -s scripts -p "test_*.py"`
  - `python scripts/bump_plugin_version.py wukong --refresh`
  - `python scripts/check_marketplace.py`
  - `python scripts/context_budget.py`
- 完成后先做 `code-style` 自审与 `deslop` 清理，再派只读子代理执行 `ask-review` 独立评审。
