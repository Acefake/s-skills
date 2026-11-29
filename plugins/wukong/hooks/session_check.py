#!/usr/bin/env python3
"""Claude Code SessionStart hook: record the plugin source and check the global rules once.

Prints one JSON object whose additionalContext tells the model which wukong
build is loaded and whether the global skill instructions are current. It runs
the read-only check in wukong-init (no --apply), never writes
configuration, and exits silently on any error so a session always starts.
When the local journal holds LESSON_REMINDER or more corrections/preferences
not yet distilled, it adds one line suggesting /reflect --me, at most once a week
(no subagent; the only write is a "reminded" row in the journal).
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import journal
except Exception:
    journal = None

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
CHECK = PLUGIN_ROOT / "skills/wukong-init/scripts/global_instructions.py"

STATUS_TEXT = {
    "configured": "全局技能提示词已是最新，本会话不必再自检。",
    "missing": "全局技能提示词缺失，可显式调用 wukong-init 初始化；只提醒一次，不阻塞原任务。",
    "outdated": "全局技能提示词需更新，可显式调用 wukong-init 更新；只提醒一次，不阻塞原任务。",
}
UNKNOWN_TEXT = "暂时无法确认全局技能提示词。"
# 未归纳的纠正和偏好攒到这么多条，才提醒一次可以运行 /reflect --me。
LESSON_REMINDER = 5
LESSON_TEXT = "本机日志里有 {} 条纠正或偏好还没归纳成个人规则，可在合适时提醒用户运行 /reflect --me；本会话只提一次，不打断原任务。"


# Claude Code 与 Codex 都会读的项目约定文件。
PROJECT_FILES = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md")


def project_rules_status(module, cwd):
    """
    规则也可以放进项目约定文件：从 cwd 往上找 Claude Code 会读的项目文件
    @returns 找到当前版完整块为 configured，找到旧块为 outdated，都没有为 None
    """
    if not cwd:
        return None
    block = module.managed_block()
    found = None
    folder = Path(cwd).resolve()
    for _ in range(20):
        for name in PROJECT_FILES:
            path = folder / name
            try:
                text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
            except (OSError, UnicodeError):
                continue
            if block in text:
                return {"status": "configured", "target": str(path)}
            if module.START in text:
                found = found or {"status": "outdated", "target": str(path)}
        if folder.parent == folder:
            break
        folder = folder.parent
    return found


def run_check(cwd=None):
    """Return the check result by loading global_instructions in-process, or None on failure."""
    if not CHECK.is_file():
        return None
    prev_bytecode = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec = importlib.util.spec_from_file_location("wukong_global_instructions", CHECK)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            result = module.sync_global(
                "claude-code",
                home=Path.home(),
                claude_config_dir=os.environ.get("CLAUDE_CONFIG_DIR") or None,
                apply=False,
            )
            if result.get("status") != "configured":
                # 同一个钩子也给 Codex 用：Codex 的全局规则已是最新也算配置好了。
                try:
                    codex = module.sync_global("codex", home=Path.home(),
                                               codex_home=os.environ.get("CODEX_HOME") or None, apply=False)
                except (module.ConfigurationError, OSError, UnicodeError):
                    codex = {}
                if codex.get("status") == "configured":
                    result = codex
            if result.get("status") != "configured":
                project = project_rules_status(module, cwd)
                if project and (project["status"] == "configured" or result.get("status") == "missing"):
                    result = dict(result, **project)
            return result
        except (module.ConfigurationError, OSError, UnicodeError) as error:
            return {"status": "error", "error": str(error)}
    except Exception:
        return None
    finally:
        sys.dont_write_bytecode = prev_bytecode


def plugin_version():
    try:
        return json.loads((PLUGIN_ROOT / "plugin.json").read_text(encoding="utf-8"))["version"]
    except Exception:
        return "未知版本"


def build_message(check, root=PLUGIN_ROOT, version=None, pending=0):
    status = (check or {}).get("status")
    version = (check or {}).get("version") or version or plugin_version()
    message = "wukong {}（{}）。{}".format(version, root, STATUS_TEXT.get(status, UNKNOWN_TEXT))
    if pending >= LESSON_REMINDER:
        message += LESSON_TEXT.format(pending)
    return message


def pending_lessons(payload):
    # resume、clear、compact 也会触发 SessionStart；只在新会话启动时提醒，避免同一会话反复出现。
    if not journal or not isinstance(payload, dict) or payload.get("source") not in (None, "", "startup"):
        return 0
    try:
        return journal.pending_lessons()
    except Exception:
        return 0


def main():
    try:
        raw = sys.stdin.buffer.read()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = None
        # 压缩或清空后，第一条消息的完整评估说明可能已不在上下文里：让下一条重新拿完整说明。
        if journal and isinstance(payload, dict) and payload.get("source") in ("compact", "clear"):
            journal.forget_prompt_session(payload.get("session_id"))
        pending = pending_lessons(payload)
        cwd = payload.get("cwd") if isinstance(payload, dict) else None
        message = build_message(run_check(cwd), pending=pending)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message}}), flush=True)
        if journal and pending >= LESSON_REMINDER:
            journal.record_reminder()
        if journal:
            try:
                journal.record(json.loads(raw.decode("utf-8")))
            except Exception:
                pass
    except Exception:
        pass


if __name__ == "__main__":
    main()
