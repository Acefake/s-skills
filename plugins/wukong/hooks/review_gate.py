#!/usr/bin/env python3
"""Claude Code Stop hook: ask once for a review decision before a code-changing turn ends.

The global rules send changes from tier 2 up (new features, new exports, behavior
changes) to a read-only review subagent, but in practice the model often wraps up
without one. When this turn edited code, the change is not tiny, and no review
subagent was dispatched, this hook blocks the stop once with a short reason. The
model then either dispatches the review or states the tier and why it is skipping.

Only the files this turn touched count, compared per repository against the commit
before the turn when the turn itself committed. Once the reminder was shown in a
turn it is not shown again in that turn, so background-task notifications cannot
re-trigger it; `stop_hook_active` covers the immediate second stop.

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
EDIT_TOOLS = ("Edit", "Write", "MultiEdit")
CODE_TOKEN = re.compile(r"[\w./\\-]+(" + "|".join(re.escape(s) for s in CODE_SUFFIXES) + r")\b", re.I)
# Bash 写文件：重定向到文件、tee、原地编辑、移动复制、打补丁。只有命令里同时出现代码文件名才算。
BASH_WRITES = re.compile(r">>?\s*(?!/dev/null|&)\S|\btee\b|\bsed\s+-i|\bperl\s+-p?i|\bmv\s|\bcp\s|\bpatch\b|\bgit\s+apply\b")
GIT_COMMIT = re.compile(r"\bgit\b[^|;&]*\bcommit\b")
REVIEW_WORDS = re.compile(r"评审|审查|复审|review", re.I)
DEFINITION = re.compile(
    r"^[+-]\s*(?:export\s+(?:default\s+)?(?:async\s+)?(?:function\*?|class|const|let|var|interface|type|enum)?\s*"
    r"|(?:async\s+)?def\s+|func\s+(?:\([^)]*\)\s*)?|class\s+|(?:pub(?:\([^)]*\))?\s+)?fn\s+"
    r"|(?:public|protected)\s+(?:static\s+)?(?:[\w<>\[\],\s]+\s)?|module\.exports\.?|exports\.)"
    r"([A-Za-z_$][\w$]*)"
)
MIN_LINES = 10
# 测试文件不计入改动量：修 bug 补回归测试是好事，不该因此被当成大改动。
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.[A-Za-z]+$|(^|/)test_[^/]*$|_test\.[A-Za-z]+$")
# 宿主塞进来的"用户消息"：后台任务完成通知等不算新一轮。用户敲的斜杠命令（<command-name>）算。
MACHINE_PREFIXES = ("<task-notification>", "<system-reminder>", "<local-command-stdout>", "<local-command-caveat>")
MARK = "wukong 交付前检查"
MODELS = Path(__file__).resolve().parents[1] / "skills/wukong-init/scripts/models.py"
GIT_TIMEOUT = 3

REASON = (
    MARK + "：本轮改了代码，还没派独立评审。按改动性质定档（不按文件数）："
    "第2档起（加功能、新增导出、改行为、修非小范围 bug、跨模块）请自审后按 ask-review 派只读评审子代理"
    "（subagent_type 用 general-purpose{role}；不用 Explore）；"
    "判断为第0、1档的，在交付说明里写明档位和理由再结束。"
    "若涉及架构/目录/规范/命令变更且项目已有记录，同步检查 project-memory sync。只提醒这一次。"
)


def review_role():
    """按用户模型块和宿主默认表算出「审查」角色的 model/effort，写进提醒；读不到就不写。"""
    try:
        spec = importlib.util.spec_from_file_location("wukong_models_gate", MODELS)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            roles = module.read_models("claude-code", home=Path.home(),
                                       claude_config_dir=os.environ.get("CLAUDE_CONFIG_DIR") or None)
        except Exception:
            roles = None  # 模型块读不了（软链、格式错）时仍用宿主默认表。
        chosen = module.resolve(roles, "claude-code")["审查"]
    except Exception:
        return ""
    parts = [f'model 传 {chosen["model"]}' if chosen["model"] else "不传 model"]
    if chosen["effort"]:
        parts.append(f'effort 传 {chosen["effort"]}')
    return "，" + "，".join(parts)


def enabled():
    return os.environ.get("WUKONG_REVIEW_GATE", "1").strip().lower() not in ("0", "false", "off", "no")


def is_code(path):
    return bool(path) and str(path).lower().endswith(CODE_SUFFIXES)


def is_test(path):
    return bool(TEST_PATH.search(str(path).replace("\\", "/")))


def text_of(entry):
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(part, dict) and part.get("type") == "tool_result" for part in content):
            return None
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return content if isinstance(content, str) else None


def is_user_prompt(entry):
    """A message the person typed starts a new turn; tool results, injections and notices do not."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary"):
        return False
    origin = entry.get("origin")
    if isinstance(origin, dict) and origin.get("kind") and origin.get("kind") != "human":
        return False
    text = text_of(entry)
    return text is not None and not text.lstrip().startswith(MACHINE_PREFIXES)


def read_turn(transcript_path):
    """Return (tool calls since the last typed message, its timestamp, whether the reminder was shown)."""
    uses, started, shown = [], None, False
    with open(transcript_path, encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            if is_user_prompt(entry):
                uses, started, shown = [], entry.get("timestamp"), False
            elif entry.get("type") == "user" and MARK in (text_of(entry) or ""):
                shown = True
            elif entry.get("type") == "assistant" and not entry.get("isSidechain"):
                for part in (entry.get("message") or {}).get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "tool_use":
                        uses.append(part)
    return uses, started, shown


def edited_paths(uses, cwd):
    paths = []
    for use in uses:
        path = (use.get("input") or {}).get("file_path")
        if use.get("name") in EDIT_TOOLS and is_code(path):
            path = Path(path) if os.path.isabs(path) else Path(cwd) / path
            if path not in paths:
                paths.append(path)
    return paths


def bash_commands(uses):
    return [str((use.get("input") or {}).get("command", "")) for use in uses if use.get("name") == "Bash"]


def bash_wrote_code(commands):
    return any(BASH_WRITES.search(command) and CODE_TOKEN.search(command) for command in commands)


def dispatched_review(uses):
    for use in uses:
        if use.get("name") in ("Agent", "Task"):
            args = use.get("input") or {}
            if args.get("subagent_type") != "Explore" and REVIEW_WORDS.search(
                    f'{args.get("description", "")} {args.get("prompt", "")}'):
                return True
    return False


def git(cwd, *args):
    result = subprocess.run(["git", "-c", "core.quotePath=off", *args], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout


def repo_root(directory):
    try:
        return Path(git(directory, "rev-parse", "--show-toplevel").strip())
    except Exception:
        return None


def base_commit(root, started, committed):
    """本轮提交过就和本轮开始前的提交比，否则和 HEAD 比。"""
    if committed and started:
        try:
            found = git(root, "rev-list", "-1", f"--before={started}", "HEAD").strip()
            if found:
                return found
        except Exception:
            pass
    return "HEAD"


def measure(root, base, paths):
    """
    统计一个仓库里这些路径（None 表示整个仓库）相对 base 的非测试代码改动
    @returns (改动行数, 净新增的定义名集合)
    """
    spec = ["--", *[str(p.relative_to(root)) for p in paths]] if paths is not None else []
    lines, code = 0, []
    for row in git(root, "diff", base, "--numstat", "--no-renames", *spec).splitlines():
        added, deleted, path = (row.split("\t") + ["", "", ""])[:3]
        if is_code(path) and not is_test(path) and added.isdigit() and deleted.isdigit():
            lines += int(added) + int(deleted)
            code.append(path)
    plus, minus = set(), set()
    for path in git(root, "ls-files", "--others", "--exclude-standard", *spec).splitlines():
        if is_code(path) and not is_test(path):
            with open(root / path, encoding="utf-8", errors="replace") as stream:
                for text in stream:
                    lines += 1
                    match = DEFINITION.match("+" + text)
                    if match:
                        plus.add(match.group(1))
    if code:
        for text in git(root, "diff", base, "--unified=0", "--no-renames", "--", *code).splitlines():
            if text.startswith(("+++", "---")):
                continue
            match = DEFINITION.match(text)
            if match:
                (plus if text.startswith("+") else minus).add(match.group(1))
    return lines, plus - minus


def change_is_substantial(uses, started, cwd):
    paths = edited_paths(uses, cwd)
    commands = bash_commands(uses)
    committed = any(GIT_COMMIT.search(command) for command in commands)
    groups, outside = {}, 0
    for path in paths:
        root = repo_root(path.parent if path.parent.exists() else cwd)
        if root is None:
            outside += 1
        else:
            groups.setdefault(root, []).append(path)
    if bash_wrote_code(commands) or (committed and not paths):
        root = repo_root(cwd)
        if root is not None:
            groups[root] = None  # 不知道 Bash 改了哪些文件：看整个仓库。
    lines, new_names = 0, set()
    for root, group in groups.items():
        try:
            count, names = measure(root, base_commit(root, started, committed), group)
        except Exception:
            continue
        lines += count
        new_names |= names
    return lines >= MIN_LINES or bool(new_names) or outside >= 2


def decide(data):
    """Return the block reason, or None to let the turn end."""
    if not enabled() or data.get("stop_hook_active"):
        return None
    transcript = data.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return None
    uses, started, shown = read_turn(transcript)
    if shown or dispatched_review(uses):
        return None
    if not edited_paths(uses, data.get("cwd") or os.getcwd()) and not bash_wrote_code(bash_commands(uses)) \
            and not any(GIT_COMMIT.search(command) for command in bash_commands(uses)):
        return None
    if not change_is_substantial(uses, started, data.get("cwd") or os.getcwd()):
        return None
    return REASON.format(role=review_role())


def main():
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
        reason = decide(data) if isinstance(data, dict) else None
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False), flush=True)
    except Exception:
        pass


if __name__ == "__main__":
    main()
