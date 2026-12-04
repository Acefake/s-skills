# 钩子（Claude Code、Antigravity 默认开启，Codex 需手动配置）

[improve_hook.py](../scripts/improve_hook.py) 让含糊的提示词更稳定地触发本技能。

| 宿主 | 状态 |
| --- | --- |
| Claude Code | 装上插件后由 [hooks.json](../../../hooks/hooks.json) 自动注册，默认开启。 |
| Antigravity | 挂载插件后由插件根 [hooks.json](../../../hooks.json) 注册 `PreInvocation`（经 [agy_hook.py](../../../hooks/agy_hook.py) 复用同一套评估规则，按会话与用户输入去重，每轮用户消息只注入一次），默认开启。 |
| Codex | 实测不读取插件自带的 `hooks/hooks.json`，要在 `~/.codex/hooks.json` 里手动加，并在 `/hooks` 里批准一次，见下文。 |

## 它做什么

- `UserPromptSubmit` / `PreInvocation`：对用户提示词做分级评估：
  - **静默跳过**：以 `*`、`#`、`/` 开头的提示词、系统消息、「可以」「继续」这类确认、4 个字以内的消息，以及不超过 30 字且不含明确改动请求的纯事实/意见问句（`skipped:question`，如「后续怎么用」「你更建议哪种？」），不注入任何上下文。
  - **模糊需求强触发**（`injected:vague`）：不超过 45 字、含泛化动作词（如「优化」「改一下」「重构」「做个」「不好用」等，含带明确改动动作的礼貌问句）、且缺少文件名/路径/代码/数字/引号等具体锚点时，每次注入短而明确的强指令，要求先加载 `prompt-sharpen` 速补背景，有分叉则弹 1–3 个带推荐默认项的快选卡片；无论是否提问，动手或交棒前都先展示 3–4 行「优化后提示词」引用块（目标/范围/约束与假设/验收），再转入对口技能（即便后续转 `spec`/`debug`/`code-style` 也先完成目标与范围澄清）。
  - **常规具象消息**（`injected` / `injected:short`）：同一会话首条携带轻量评估说明，后续轮次只附约 50 字的一句短提醒，避免长会话上下文膨胀与提示词疲劳。
- `PreToolUse`（只匹配 `Bash`）：命令是 dev server、watch、`tail -f` 这类长时间运行的进程时，提醒用 `run_in_background`。

只加提醒，不改写提示词，不拦截工具，出错时静默退出。同一进程还会往本地写使用日志，不进对话，说明见[插件钩子](../../../hooks/README.md#本地使用日志)。流程和绕过规则改写自 [severity1/claude-code-prompt-improver](https://github.com/severity1/claude-code-prompt-improver)（MIT，见 [LICENSE-prompt-improver](../../../LICENSE-prompt-improver)），只保留这两条，不含它的做法评估、工作流、计划模式等提醒，那些和 wukong 的技能路由重复。

## 代价

同一会话里常规具象消息首条携带约 190 token 的评估说明，后续轮次只带一句约 50 token 的自包含短提醒（不依赖上文“同上”，即便会话压缩后也独立有效）；简短纯问句、确认词和极短消息完全跳过（0 token）；命中笼统需求时注入约 211 token 的强触发指令（含对话上下文已明确时的豁免条件）。Claude Code 与 Antigravity 均按宿主给的会话 id 区分，标记存在 `~/.wukong/prompt-sessions/`，7 天后自动清理；Claude Code 压缩（`/compact` 或自动压缩）或 `/clear` 后会删掉标记，下一条重新给完整说明。拿不到会话 id 或标记写不了时退回完整说明。后台提醒只在命中长命令时出现。需要本机有 `python3` 或 `python`，两者都没有时钩子报错但不影响对话。修改源码不证明已安装的插件缓存或现有会话已热更新；以新一轮实际注入的文本为准，不为刷新擅自重写钩子配置或信任信息。

## 单条跳过、可见性与关闭

- 单条跳过：提示词以 `*` 开头。
- 界面可见提示：命中 `injected:vague` 时，Claude Code 通过顶层 `systemMessage` 显示一行 `[wukong] prompt-sharpen：检测到需求较笼统，已提醒先澄清或补全意图`（仅展示给用户，不占模型上下文；设环境变量 `WUKONG_HOOK_NOTICE=0` 可关闭）。Antigravity 当前仅注入模型侧评估说明，不附带 `metadata.user_markdown`（当前宿主遇到该字段会整条丢弃 `injectSteps`），而是通过强触发指令让模型直接在回复里弹快选卡片并在动手前展示「优化后提示词」引用块来体现效果（也可用 `agy_hook.py --status` 核对日志）。Codex 对顶层 `systemMessage` 的兼容尚未实测；若在 Codex 侧未展示或有兼容性提示，可设 `WUKONG_HOOK_NOTICE=0` 并改用下方本地状态日志核对。
- 本地状态排查（全宿主通用，含 Codex）：钩子会把最近 50 条触发结果（时间、入口、结果如 `injected:vague` / `injected` / `injected:short` / `skipped:question` / `skipped:short` / `skipped:confirmation` / `skipped:prefix`，不存提示词正文）记到 `~/.wukong/prompt-hook-log.jsonl`（`WUKONG_HOOK_LOG=0` 关闭）。随时运行下面任一命令核对最近是否触发：

```sh
python <插件目录>/skills/prompt-sharpen/scripts/improve_hook.py --status
python <插件目录>/hooks/agy_hook.py --status --limit 20
```

- 整体关闭：Claude Code 不能单独停用单个钩子，需停用整个插件或把 `~/.claude/settings.json` 的 `disableAllHooks` 设为 `true`（会同时关掉所有钩子）；Antigravity 可在插件根 `hooks.json` 中把 `wukong-prompt-sharpen` 设为 `"enabled": false`。

## Codex 手动配置

升级或插件改名后，先运行当前插件的 `skills/wukong-init/scripts/codex_hooks.py` 检查旧路径。默认只读；明确授权迁移后加 `--apply`，会在 `~/.codex/wukong-hooks/` 下生成不随版本号变动的稳定转发脚本，并只修已注册的已知内置命令（不安装缺失项、不改其他插件，保留首份 `hooks.json.wukong.bak`）。迁移完成并在新会话 `/hooks` 批准一次后，后续通过市场升级 `wukong` 版本时转发脚本会自动定位最新缓存版本，无需再改 `hooks.json`。`CODEX_HOME` 和 `--codex-home` 可指定实际配置目录；路径检查通过不等于运行时已经生效。

在 `~/.codex/hooks.json` 的 `UserPromptSubmit` 和 `PreToolUse` 数组里各加一项，已有其他钩子时并进去，不要覆盖。`<路径>` 换成本机 `improve_hook.py` 的绝对路径；Windows 上 `commandWindows` 用 `python`，其余用 `command`：

```json
{ "matcher": "", "hooks": [{ "type": "command", "command": "python3 \"<路径>/improve_hook.py\" || python \"<路径>/improve_hook.py\"", "commandWindows": "python \"<路径>/improve_hook.py\" || python3 \"<路径>/improve_hook.py\"", "timeout": 5 }] }
```

`PreToolUse` 那一项的 `matcher` 写 `"Bash"`。Codex 对新增钩子要求用户批准：新会话里打开 `/hooks`，核对来源后批准，否则钩子不会运行。脚本读取的字段（`hook_event_name`、`prompt`、`tool_name`、`tool_input.command`）和输出格式（`hookSpecificOutput.additionalContext`）在 Codex 里一致，已在 Codex 0.166 上实测：含糊提示词会触发，清楚的不会。

## 在 Claude Code 用户配置里自行注册

不想装插件、或插件钩子没生效时，在 `~/.claude/settings.json` 的 `hooks` 里加这两项，路径换成本机的 `improve_hook.py`：

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "python3 \"<路径>/improve_hook.py\" || python \"<路径>/improve_hook.py\"", "timeout": 5 }] }
    ],
    "PreToolUse": [
      { "matcher": "Bash", "hooks": [{ "type": "command", "command": "python3 \"<路径>/improve_hook.py\" || python \"<路径>/improve_hook.py\"", "timeout": 5 }] }
    ]
  }
}
```

插件钩子和用户配置里的同一条会各跑一次，两处只留一处。新会话才生效。
