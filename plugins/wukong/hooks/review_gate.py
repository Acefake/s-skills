#!/usr/bin/env python3
"""Claude Code Stop hook: ask once for a review decision before a code-changing turn ends.

The global rules send changes from tier 2 up (new features, new exports, behavior
changes) to a read-only review subagent, but in practice the model often wraps up
without one. When this turn edited code, the change is not tiny, and no review
subagent was dispatched, this hook blocks the stop once with a short reason. The
model then either dispatches the review or states the tier and why it is skipping.
`stop_hook_active` lets the second stop through, so it never loops.

The tier is still the model's call; the hook only makes the decision explicit.
It never writes files and exits silently on any error. ``WUKONG_REVIEW_GATE=0``
turns it off.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# 只认常见源码扩展名：未被 ignore 的数据库、日志、构建产物不能算成代码改动。
CODE_SUFFIXES = (
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte", ".py", ".go", ".java",
    ".kt", ".kts", ".rb", ".rs", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".swift", ".scala",
    ".sh", ".bash", ".zsh", ".ps1", ".sql", ".lua", ".dart", ".ex", ".exs", ".erl", ".clj", ".m", ".mm",
)
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# Bash 里常见的写文件方式；只用来判断"这一轮动过文件"，改了多少以 git diff 为准。
BASH_WRITES = re.compile(r"(?<![<>&\d])>(?!&)|>>|\btee\b|\bsed\s+-i|\bperl\s+-p?i|\bmv\s|\bcp\s|\bpatch\b|\bgit\s+apply\b")
REVIEW_WORDS = re.compile(r"评审|审查|复审|review", re.I)
NEW_DEFINITION = re.compile(
    r"^\+\s*(export\s|def\s|async\s+def\s|func\s|class\s|pub\s+fn\s|fn\s|public\s|module\.exports|exports\.)"
)
MIN_LINES = 10
# 测试文件不计入改动量：修 bug 补回归测试是好事，不该因此被当成大改动。
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.[A-Za-z]+$|(^|/)test_[^/]*$|_test\.[A-Za-z]+$")
# 宿主或其他钩子塞进来的"用户消息"：后台任务完成通知等，不算用户开启新一轮。
MACHINE_PREFIXES = ("<task-notification>", "<system-reminder>", "<command-name>", "<local-command-stdout>")
MODELS = Path(__file__).resolve().parents[1] / "skills/wukong-init/scripts/models.py"

REASON = (
    "wukong 交付前检查：本轮改了代码，还没派独立评审。按改动性质定档（不按文件数）："
    "第2档起（加功能、新增导出、改行为、修非小范围 bug、跨模块）请自审后按 ask-review 派只读评审子代理"
    "（subagent_type 用 general-purpose，不用 Explore{role}）；"
    "判断为第0、1档的，在交付说明里写明档位和理由再结束。只提醒这一次。"
)


def review_role():
    """按用户模型块和宿主默认表算出「审查」角色的 model/effort，写进提醒；读不到就不写。"""
    try:
        spec = importlib.util.spec_from_file_location("wukong_models_gate", MODELS)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        roles = module.read_models("claude-code", home=Path.home(),
                                   claude_config_dir=os.environ.get("CLAUDE_CONFIG_DIR") or None)
        chosen = module.resolve(roles, "claude-code")["审查"]
    except Exception:
        return ""
    parts = [f'model 传 {chosen["model"]}' if chosen["model"] else "不传 model", 
             f'effort 传 {chosen["effort"]}' if chosen["effort"] else ""]
    return "，" + "，".join(part for part in parts if part)


def enabled():
    return os.environ.get("WUKONG_REVIEW_GATE", "1").strip().lower() not in ("0", "false", "off", "no")


def is_code(path):
    return bool(path) and str(path).lower().endswith(CODE_SUFFIXES)


def is_test(path):
    return bool(TEST_PATH.search(str(path).replace("\\", "/")))


def is_user_prompt(entry):
    """A real user message (not a tool result) starts a new turn."""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(part, dict) and part.get("type") == "tool_result" for part in content):
            return False
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return isinstance(content, str) and not content.lstrip().startswith(MACHINE_PREFIXES)


def turn_tool_uses(transcript_path):
    """Tool calls the main thread made since the last real user message."""
    uses = []
    with open(transcript_path, encoding="utf-8") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if is_user_prompt(entry):
                uses = []
            elif entry.get("type") == "assistant" and not entry.get("isSidechain"):
                for part in (entry.get("message") or {}).get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "tool_use":
                        uses.append(part)
    return uses


def touched_code(uses):
    for use in uses:
        args = use.get("input") or {}
        if use.get("name") in EDIT_TOOLS and is_code(args.get("file_path") or args.get("notebook_path")):
            return True
        if use.get("name") == "Bash" and BASH_WRITES.search(str(args.get("command", ""))):
            return True
    return False


def dispatched_review(uses):
    for use in uses:
        if use.get("name") in ("Agent", "Task"):
            args = use.get("input") or {}
            if REVIEW_WORDS.search(f'{args.get("description", "")} {args.get("prompt", "")}'):
                return True
    return False


def git(cwd, *args):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=5)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout


def change_is_substantial(cwd):
    """
    看工作区相对 HEAD 的代码改动是否值得评审
    @returns True/False；不是 git 仓库或 git 不可用时为 None
    """
    try:
        numstat = git(cwd, "diff", "HEAD", "--numstat")
        untracked = git(cwd, "ls-files", "--others", "--exclude-standard").splitlines()
    except Exception:
        return None
    lines = 0
    code_paths = []
    for row in numstat.splitlines():
        added, deleted, path = (row.split("\t") + ["", "", ""])[:3]
        if is_code(path) and not is_test(path) and added.isdigit() and deleted.isdigit():
            lines += int(added) + int(deleted)
            code_paths.append(path)
    for path in untracked:
        if is_code(path) and not is_test(path):
            try:
                with open(Path(cwd) / path, encoding="utf-8", errors="ignore") as stream:
                    lines += sum(1 for _ in stream)
            except OSError:
                continue
            code_paths.append(path)
    if lines >= MIN_LINES:
        return True
    if not code_paths:
        return False
    try:
        diff = git(cwd, "diff", "HEAD", "--unified=0", "--", *code_paths)
    except Exception:
        return False
    return any(NEW_DEFINITION.match(line) for line in diff.splitlines())


def decide(data):
    """Return the block reason, or None to let the turn end."""
    if not enabled() or data.get("stop_hook_active"):
        return None
    transcript = data.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return None
    uses = turn_tool_uses(transcript)
    if not touched_code(uses) or dispatched_review(uses):
        return None
    substantial = change_is_substantial(data.get("cwd") or os.getcwd())
    if substantial is None:
        # 没有 git 就数编辑次数：两次以上改代码才提醒。
        edits = sum(1 for use in uses if use.get("name") in EDIT_TOOLS
                    and is_code((use.get("input") or {}).get("file_path")))
        substantial = edits >= 2
    return REASON.format(role=review_role()) if substantial else None


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        reason = decide(data) if isinstance(data, dict) else None
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False), flush=True)
    except Exception:
        pass


if __name__ == "__main__":
    main()
