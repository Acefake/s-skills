#!/usr/bin/env python3
"""Claude Code hook: nudge the model to load prompt-sharpen on vague requests.

Ported from severity1/claude-code-prompt-improver (MIT, see LICENSE-prompt-improver).
Two events, both read the hook payload from stdin and print one JSON object:

- UserPromptSubmit: classify the prompt into silent skips (``*``, ``#``, ``/``,
  harness messages, confirmations, <=4 chars, or short pure factual/opinion
  questions), a strong prompt-sharpen trigger for vague requests, or a compact
  evaluation note (full once per session, self-contained short thereafter).
- PreToolUse (Bash): remind the model to run long-lived commands in the background.

The hook only adds context. It never rewrites a prompt, blocks a tool call, or
fails the turn: any error exits silently with no output.
"""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hooks"))
    import journal
except Exception:
    journal = None

MACHINE_PREFIXES = (
    "<task-notification>",
    "<command-name>",
    "<command-message>",
    "<local-command-stdout>",
    "<local-command-stderr>",
    "<local-command-caveat>",
    "<system-reminder>",
    "[T3 Code:",
    "Delegated task ",
)

WRAPPER_TAGS = re.compile(
    r"<(t3_code_instructions|runtime_info|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE)>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)
OUTER_USER_REQUEST_BLOCK = re.compile(r"^\s*<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>\s*$", re.DOTALL)
USER_REQUEST_BLOCK = re.compile(r"^\s*<user_request>\s*(.*?)\s*</user_request>\s*$", re.DOTALL)

LONG_RUNNING = re.compile(
    r"\b(npm|pnpm|yarn|bun)\s+(run\s+)?(dev|start|serve|watch)\b"
    r"|\b(vite|webpack(-dev-server)?|nodemon|next\s+dev|rails\s+server|flask\s+run|uvicorn|gunicorn)\b"
    r"|--watch\b|\btail\s+-[fF]\b|\b(http\.server|live-server)\b",
    re.IGNORECASE,
)

EVALUATION = (
    "提示词评估：结合对话判断是否存在影响结果的关键缺口（目标、作用对象、范围、约束、验收缺一且上下文补不上，"
    "或存在多个合理解释）。需求短、没文件名不算缺口；只说了动作也不等于信息足够。"
    "有缺口或用户要求优化提示词时，先加载 wukong:prompt-sharpen，动手前先展示「优化后提示词」引用块，再转入对口技能"
    "（bug→debug；新功能/改行为→spec 与 write-plan 落盘；精简重构→code-style）。信息足够直接先加载对口技能再读文件、跑命令。"
)
EVALUATION_VAGUE = (
    "提示词优化（强触发）：本条需求表述较笼统且缺少具体锚点。"
    "若结合当前对话上下文目标与范围已明确，则直接转入对口技能；"
    "否则立即加载 wukong:prompt-sharpen（即使后续走 spec/debug/code-style 也先完成目标与范围澄清）："
    "先速读项目补背景；有方向分叉先用提问工具给 1-3 个带推荐项的具体选择；"
    "无论是否提问，动手或交棒前都须先展示 3-4 行「优化后提示词」引用块（目标/范围/约束与假设/验收），再转入对口技能（第2档起新功能/改行为仍须走 spec→write-plan 落盘，不直接跳过写代码）。"
)
# 同一会话第二条起附这条自包含短提醒（不依赖“同上”，压缩或跨轮裁剪后仍独立生效）。
EVALUATION_SHORT = "提示词评估：目标或范围有关键缺口先加载 wukong:prompt-sharpen；信息足够先加载对口技能再动手。"
SESSION_SEEN_DAYS = 7
USER_NOTICE = "[wukong] prompt-sharpen：检测到需求较笼统，已提醒先澄清或补全意图"

CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

# 粗判笼统需求：字数单位不多、含泛化动作词、无具体锚点；纯事实/意见问句不算，带动作请求的礼貌问句算。
VAGUE_MAX = 45
VAGUE_VERBS = re.compile(
    r"优化|改进|完善|调整|处理|整理|重构|美化|提升|改善|升级|重写|重新设计"
    r"|看看|看一下|改一下|改改|弄一下|搞一下|搞定|弄好|做个|做一个|加个|加一个|弄个|修一下|修修"
    r"|好看点|顺手点|好用点|更好|不太好用|不好用"
    r"|\b(improve|optimi[sz]e|refactor|redesign|rework|enhance|clean\s*up|polish|make\s+it\s+better|fix\s+it)\b",
    re.IGNORECASE,
)
QUESTION = re.compile(r"(吗|么|呢|[?？])[。.!！~～\s]*$")
PURE_QUESTION_MAX = 30
PURE_QUESTION_CUES = re.compile(
    r"怎么用|怎么配|怎么装|怎么安装|是什么|为什么|为啥|哪一种|哪种|建议哪种|推荐哪种"
    r"|有什么区别|啥区别|对不对|行不行|好不好|可以吗|可以么|好了吗|触发了吗|成功了吗|生效了吗"
)
EN_QUESTION_START = re.compile(
    r"^\s*(?:how|why|what|which|when|where|does|do|is|are|can\s+you\s+explain|could\s+you\s+explain)\b",
    re.IGNORECASE,
)
NON_ACTION_QUESTION = re.compile(
    r"^\s*(?:为什么|为啥|怎么会|难道|是不是|有没有)"
    r"|(?:怎么用|怎么配|怎么装|怎么安装|是什么|有什么区别|啥区别)"
    r"|(?:了吗|了没|对不对|是不是|掉了)[?？。.\s]*$"
)
IMPERATIVE_ACTION_START = re.compile(
    r"^\s*(?:帮我|给我|麻烦|请)?(?:修一下|修修|排查|查一下|看看|看一下|改一下|改改|做个|做一个|加个|加一个|弄一下|搞一下"
    r"|(?:优化|重构|处理|整理|美化|完善|升级|重写|重新设计)一下)"
    r"|^\s*(?:帮我|给我|麻烦|请)(?:优化|重构|处理|整理|美化|完善|升级|重写|重新设计)"
)
POLITE_ZH_ACTION = re.compile(
    r"(?:可以|能否|能不能|能|帮我|给我|麻烦|请)\s*(?:你)?\s*(?:把|将)[^，。！？；\n]{1,24}"
    r"(?:改|优化|修|加|删|重构|调整|升级|整理|美化|完善|重写|合并|推|测|弄|搞|做|提升|改善)"
    r"|(?:可以|能否|能不能|帮我|给我|麻烦|请)\s*(?:你)?\s*"
    r"(?:改一下|改改|优化|重构|调整|升级|整理|美化|完善|重写|修一下|修修|弄一下|搞一下|做个|做一个|加个|加一个|提升|改善)"
)
POLITE_EN_ACTION = re.compile(
    r"\b(?:can|could|would|please)\s+(?:you\s+)?(?:please\s+)?"
    r"(?:improve|optimi[sz]e|refactor|redesign|rework|enhance|clean\s*up|polish|fix|update|rewrite)\b",
    re.IGNORECASE,
)
CONCRETE_ANCHORS = re.compile(
    r"`[^`]+`"
    r"|[\w-]+\.[A-Za-z][A-Za-z0-9]{0,5}\b"
    r"|[/\\][\w.-]+"
    r"|https?://"
    r"|\b[a-z]+[A-Z]\w*"
    r"|\b\w+_\w+"
    r"|[「」“”\"']"
    r"|\d"
    r"|\b(?!(?:UI|UX|API|CSS|HTML|SQL|DOM|SSR|SEO|CLI|SDK|PR|AI|DB|QA|OS|ID)\b)[A-Z]{2,}\b",
)
MAX_LOG_ENTRIES = 50
LOG_TRIM_THRESHOLD = 80
STALE_LOG_LOCK_SECONDS = 30

# 确认、继续这类回复和极短消息没有可澄清的需求，附评估说明只会拖慢这一轮。
SHORT_LIMIT = 4
CONFIRMATION = re.compile(
    r"^(可以|好|好的|行|嗯|对|是|是的|没问题|同意|确认|继续|开始|做吧|就这样|按你说的(做|来)?|ok|okay|yes|y|go|lgtm)[。.!！~～\s]*$",
    re.IGNORECASE,
)

BACKGROUND = (
    "这看起来是长时间运行或不会退出的进程（开发服务器、watch、tail -f）。"
    "用 run_in_background 放到后台，不要卡住本轮。"
    "轮询时只取要紧的输出（错误、ready 行、你在等的信号），"
    "在源头用 grep、tail、--quiet 过滤，不要把整段日志灌进上下文。"
    "若命令很快就结束，忽略本条。"
)


def extract_user_prompt(prompt):
    if journal is not None and hasattr(journal, "extract_user_prompt"):
        return journal.extract_user_prompt(prompt)
    if not isinstance(prompt, str):
        return ""
    cleaned = WRAPPER_TAGS.sub("", prompt).strip()
    outer = OUTER_USER_REQUEST_BLOCK.match(cleaned)
    if outer:
        cleaned = outer.group(1).strip()
    inner = USER_REQUEST_BLOCK.match(cleaned)
    if inner:
        cleaned = inner.group(1).strip()
    return cleaned


def notice_enabled():
    return os.environ.get("WUKONG_HOOK_NOTICE", "1").strip().lower() not in ("0", "false", "off", "no")


def hook_log_enabled():
    return os.environ.get("WUKONG_HOOK_LOG", "1").strip().lower() not in ("0", "false", "off", "no")


def hook_log_path():
    home = os.environ.get("WUKONG_HOME")
    base = Path(home) if home else Path.home() / ".wukong"
    return base / "prompt-hook-log.jsonl"


def _restrict_path_mode(path, mode):
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _acquire_log_lock(lock_path, timeout=0.3):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    _restrict_path_mode(lock_path.parent, 0o700)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                os.write(fd, str(os.getpid()).encode("ascii"))
            finally:
                os.close(fd)
            return True
        except FileExistsError:
            try:
                if (time.time() - lock_path.stat().st_mtime) >= STALE_LOG_LOCK_SECONDS:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)
        except OSError:
            return False


def _release_log_lock(lock_path):
    try:
        lock_path.unlink(missing_ok=True)
    except OSError:
        pass


def record_hook_status(event, outcome, *, via="improve_hook", session_id="", cwd="", path=None):
    """Append one compact, prompt-free status entry so users can verify hook firing."""
    if not hook_log_enabled():
        return
    try:
        target = path or hook_log_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        _restrict_path_mode(target.parent, 0o700)
        entry = {
            "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "via": via,
            "event": event,
            "outcome": outcome,
            "session": str(session_id or ""),
            "project": Path(str(cwd or "")).name,
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        lock = target.with_suffix(".lock")
        locked = _acquire_log_lock(lock)
        try:
            fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(line)
            _restrict_path_mode(target, 0o600)
            if not locked:
                return
            lines = target.read_text(encoding="utf-8").splitlines()
            if len(lines) > LOG_TRIM_THRESHOLD:
                tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                try:
                    tmp_fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
                        handle.write("\n".join(lines[-MAX_LOG_ENTRIES:]) + "\n")
                    _restrict_path_mode(tmp, 0o600)
                    os.replace(tmp, target)
                finally:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
        finally:
            if locked:
                _release_log_lock(lock)
    except Exception:
        pass


def format_hook_status(limit=10, path=None):
    target = path or hook_log_path()
    notice = "开启" if notice_enabled() else "关闭（WUKONG_HOOK_NOTICE=0）"
    logging_state = "开启" if hook_log_enabled() else "关闭（WUKONG_HOOK_LOG=0）"
    header = f"prompt-sharpen 钩子状态 | 界面提示：{notice} | 状态日志：{logging_state} | 日志：{target}"
    if not target.exists():
        return header + "\n暂无触发记录。"
    lines = [line for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return header + "\n暂无触发记录。"
    rows = [header]
    for raw in lines[-max(1, limit):]:
        try:
            item = json.loads(raw)
        except Exception:
            continue
        if not isinstance(item, dict):
            continue
        ts = str(item.get("ts") or "")
        via = str(item.get("via") or "")
        event = str(item.get("event") or "")
        outcome = str(item.get("outcome") or "")
        project = str(item.get("project") or "-")
        session = str(item.get("session") or "-")[:8]
        rows.append(f"  {ts}  {outcome:<20}  {via}/{event}  project={project}  session={session}")
    return "\n".join(rows)


def first_evaluation_in_session(session_id, directory=None):
    """
    记下本会话已注入过完整说明；返回这是不是第一次
    @param session_id 宿主给的会话 id，空则一律当第一次
    @param directory WUKONG_HOME，测试用
    @returns 是第一次（或无法判断）时为 True
    """
    if not session_id or journal is None:
        return True
    try:
        marker = journal.prompt_session_marker(session_id, directory)
        folder = marker.parent
        folder.mkdir(parents=True, exist_ok=True)
        _restrict_path_mode(folder, 0o700)
        try:
            fd = os.open(str(marker), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return False
        os.close(fd)
        cutoff = time.time() - SESSION_SEEN_DAYS * 86400
        for old in folder.iterdir():
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
        return True
    except Exception:
        return True


def _text_units(prompt):
    """按汉字 1 单位、英文/ASCII 每 4 字符 1 单位折算长度，避免英文短句被过早截断。"""
    compact = "".join(prompt.split())
    cjk = len(CJK_RE.findall(compact))
    return cjk + (len(compact) - cjk + 3) // 4


def is_action_request(prompt):
    """判断提示词是否包含明确的动手/排查请求（区分于“优化提示词怎么用”“为什么把…去掉了”“…触发了吗”等事实/状态问句）。"""
    if NON_ACTION_QUESTION.search(prompt):
        return False
    if IMPERATIVE_ACTION_START.search(prompt) or POLITE_EN_ACTION.search(prompt):
        return True
    return bool(POLITE_ZH_ACTION.search(prompt))


def is_pure_question(prompt):
    """
    判断是否为简短的纯事实/意见/状态问句（不含明确改动或排查请求），避免日常追问产生狼来了噪音
    @param prompt 已剥掉宿主包装的用户原话
    @returns 是否应静默跳过
    """
    if _text_units(prompt) > PURE_QUESTION_MAX or is_action_request(prompt):
        return False
    return bool(QUESTION.search(prompt) or PURE_QUESTION_CUES.search(prompt) or EN_QUESTION_START.search(prompt))


def classify_evaluation(data):
    """Return (evaluation_text, outcome_reason) for a user prompt payload."""
    prompt = extract_user_prompt(data.get("prompt", ""))
    if not prompt:
        return "", "skipped:empty"
    if prompt[0] in "*#/":
        return "", "skipped:prefix"
    if prompt.startswith(MACHINE_PREFIXES):
        return "", "skipped:machine"
    if CONFIRMATION.match(prompt):
        return "", "skipped:confirmation"
    compact = "".join(prompt.split())
    if len(compact) <= SHORT_LIMIT:
        return "", "skipped:short"
    if is_pure_question(prompt):
        return "", "skipped:question"
    if looks_vague(prompt):
        return EVALUATION_VAGUE, "injected:vague"
    if not first_evaluation_in_session(data.get("session_id")):
        return EVALUATION_SHORT, "injected:short"
    return EVALUATION, "injected"


def looks_vague(prompt):
    """
    粗判一条提示词是否笼统：不太长、含泛化动作、无具体锚点；纯问句不算，带明确改动动作的礼貌问句算
    @param prompt 已剥掉宿主包装的用户原话
    @returns 是否命中笼统需求（触发强评估指令与界面提示）
    """
    if _text_units(prompt) > VAGUE_MAX or CONCRETE_ANCHORS.search(prompt):
        return False
    if (QUESTION.search(prompt) or PURE_QUESTION_CUES.search(prompt) or EN_QUESTION_START.search(prompt)) and not is_action_request(prompt):
        return False
    return bool(VAGUE_VERBS.search(prompt))


def evaluate_prompt(data):
    return classify_evaluation(data)[0]


QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?.*?^\s*\1\s*$", re.DOTALL | re.MULTILINE)


SHELL_C = re.compile(r"\b(?:ba|z|da|k)?sh\s+(?:-\w+\s+)*-\w*c\s+(['\"])(.*?)\1", re.DOTALL)


def executable_text(command):
    """去掉引号里的字符串和 heredoc 正文，只留真正会被执行的部分；`sh -c '…'` 里的脚本照样算。"""
    without_heredoc = HEREDOC.sub("", command)
    scripts = [executable_text(match.group(2)) for match in SHELL_C.finditer(without_heredoc)]
    return " ; ".join([QUOTED.sub("''", without_heredoc), *scripts])


def remind_background(data):
    if data.get("tool_name") != "Bash":
        return ""
    command = (data.get("tool_input") or {}).get("command", "")
    if isinstance(command, str) and LONG_RUNNING.search(executable_text(command)):
        return BACKGROUND
    return ""


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--status"]:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        limit = 10
        if argv[1:2] == ["--limit"] and len(argv) > 2:
            try:
                limit = int(argv[2])
            except ValueError:
                limit = 10
        print(format_hook_status(limit=limit))
        return
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        event = data.get("hook_event_name")
        outcome = None
        if event == "UserPromptSubmit":
            text, outcome = classify_evaluation(data)
        elif event == "PreToolUse":
            text = remind_background(data)
        else:
            text = ""
        if text:
            payload = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
            if event == "UserPromptSubmit" and notice_enabled() and outcome == "injected:vague":
                payload["systemMessage"] = USER_NOTICE
            print(json.dumps(payload), flush=True)
        if event == "UserPromptSubmit" and outcome:
            record_hook_status(
                event,
                outcome,
                via="improve_hook",
                session_id=data.get("session_id", ""),
                cwd=data.get("cwd", ""),
            )
        # 先交出提醒再记日志：记录变慢或失败都不影响这一轮的输出。
        if journal and event == "UserPromptSubmit":
            journal.record(data)
    except Exception:
        pass


if __name__ == "__main__":
    main()
