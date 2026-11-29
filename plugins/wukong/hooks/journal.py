#!/usr/bin/env python3
"""Record local usage events for the personal learning layer.

Writes one row per event to the SQLite database ``~/.wukong/journal.db`` (or
``$WUKONG_HOME/journal.db``). Every write is a transaction, so a crash cannot
leave a half-written record, and concurrent sessions are serialized by SQLite's
own locking. The hook never prints, so it adds nothing to the model context,
and any error (including a lock it cannot get within three seconds) is swallowed
so a session never breaks.

Events: ``session`` (SessionStart), ``skill`` (PreToolUse on Skill, or a slash
command), ``correction`` / ``explicit`` / ``task`` (UserPromptSubmit). Only a
short, redacted excerpt of the user's own message is kept; tool output, model
replies and file contents are never read. ``WUKONG_JOURNAL=0`` turns it off.

    python3 journal.py --dump [--limit N]   print recent events as JSON lines
"""
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import sqlite3
except Exception:  # 少数精简版 Python 没有 _sqlite3：不记录，也不报错。
    sqlite3 = None

SCHEMA_VERSION = 1
MAX_AGE_SECONDS = 90 * 24 * 3600
MAX_ROWS = 50000
PRUNE_EVERY = 200
# 一次记录等锁的总时限（不是每条语句）：多会话排队时不丢数据，最坏也远低于钩子的 5 秒超时。
LOCK_TIMEOUT = 3.0
TASK_EXCERPT = 80
EXPLICIT_EXCERPT = 120
SHORT_LIMIT = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY,
    at      INTEGER NOT NULL,
    ts      TEXT    NOT NULL,
    event   TEXT    NOT NULL,
    session TEXT    NOT NULL DEFAULT '',
    project TEXT    NOT NULL DEFAULT '',
    name    TEXT,
    via     TEXT,
    text    TEXT
);
CREATE INDEX IF NOT EXISTS events_at ON events(at);
CREATE INDEX IF NOT EXISTS events_event_at ON events(event, at);
"""
COLUMNS = ("at", "ts", "event", "session", "project", "name", "via", "text")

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

CONFIRMATION = re.compile(
    r"^(可以|好|好的|行|嗯|对|是|是的|没问题|同意|确认|继续|开始|做吧|就这样|按你说的(做|来)?|ok|okay|yes|y|go|lgtm)[。.!！~～\s]*$",
    re.IGNORECASE,
)
# 用户明说的长期偏好：一次就算数。
EXPLICIT = re.compile(r"以后|每次都|不要再|别再|记住|从今往后|always|never again|from now on", re.IGNORECASE)
# 纠正用语只做粗筛，语义归类交给 reflect --me。
CORRECTION = re.compile(
    r"不对|错了|不是这样|别这样|说了多少次|又.{0,6}了|太长|太慢|太啰嗦|简单点|简洁点|^no[,，\s]|wrong|don'?t do",
    re.IGNORECASE,
)

PLACEHOLDER = "[已隐藏]"
REDACT_SCAN_LIMIT = 4096
LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-+=]{20,}")
SLASH_SECRET = re.compile(r"(?<![A-Za-z0-9/_:-])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9/_-])")


def _redact_long_token(match):
    token = match.group(0)
    if re.fullmatch(r"[A-Za-z_-]+", token) or re.fullmatch(r"\d{4}-\d{2}-\d{2}-[a-z0-9-]+", token):
        return token
    return PLACEHOLDER


def _redact_slash_secret(match):
    token = match.group(0)
    if "/" not in token:
        return token
    has_b64_punct = "+" in token or "=" in token
    has_mixed_entropy = any(c.isupper() for c in token) and any(c.islower() for c in token) and any(c.isdigit() for c in token)
    return PLACEHOLDER if (has_b64_punct or has_mixed_entropy) else token


REDACTIONS = (
    (re.compile(r"\b(sk|pk|rk|ghp|gho|ghu|ghs|github_pat|xox[abprs]|AKIA|AIza)[-_A-Za-z0-9]{8,}"), PLACEHOLDER),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), PLACEHOLDER),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{8,}=*"), "Bearer " + PLACEHOLDER),
    # 值只取 ASCII 可见字符，「token: 一段中文」这类正常说明不会被吞掉。
    (re.compile(r"(?i)\b(bearer|token|secret|password|passwd|api[_-]?key)\s*[:=]\s*[\x21-\x7e]+"), r"\1=" + PLACEHOLDER),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), PLACEHOLDER),
    (re.compile(r"(https?://[^\s?#]+)\?\S*"), r"\1?" + PLACEHOLDER),
    (LONG_TOKEN, _redact_long_token),
    (SLASH_SECRET, _redact_slash_secret),
)


def journal_dir():
    home = os.environ.get("WUKONG_HOME")
    return Path(home) if home else Path.home() / ".wukong"


def enabled():
    return os.environ.get("WUKONG_JOURNAL", "1").strip().lower() not in ("0", "false", "off", "no")


def redact(text):
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def excerpt(text, limit):
    normalized = " ".join(text.split())[:max(limit * 16, REDACT_SCAN_LIMIT)]
    redacted = redact(normalized)
    if len(redacted) <= limit:
        return redacted
    cut = redacted[:limit]
    for i in range(1, len(PLACEHOLDER)):
        if cut.endswith(PLACEHOLDER[:i]) and redacted[limit - i:limit - i + len(PLACEHOLDER)] == PLACEHOLDER:
            return redacted[:limit - i + len(PLACEHOLDER)]
    return cut


def extract_user_prompt(prompt):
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


def classify_prompt(prompt):
    """Return (event, extra fields) for a user message, or None to skip it."""
    if not isinstance(prompt, str):
        return None
    stripped = extract_user_prompt(prompt)
    if not stripped or stripped.startswith(MACHINE_PREFIXES):
        return None
    if stripped[0] == "/":
        name = stripped[1:].split()[0] if len(stripped) > 1 else ""
        return ("skill", {"name": name, "via": "slash"}) if name else None
    if stripped[0] in "*#":
        return None
    if EXPLICIT.search(stripped):
        return "explicit", {"text": excerpt(stripped, EXPLICIT_EXCERPT)}
    if CORRECTION.search(stripped):
        return "correction", {"text": excerpt(stripped, TASK_EXCERPT)}
    if len("".join(stripped.split())) <= SHORT_LIMIT or CONFIRMATION.match(stripped):
        return None
    return "task", {"text": excerpt(stripped, TASK_EXCERPT)}


def build_event(data, now=None):
    """Map a hook payload to one journal record, or None."""
    event = data.get("hook_event_name")
    if event == "SessionStart":
        kind, extra = "session", {}
    elif event == "UserPromptSubmit":
        found = classify_prompt(data.get("prompt"))
        if not found:
            return None
        kind, extra = found
    elif event == "PreToolUse" and data.get("tool_name") == "Skill":
        name = (data.get("tool_input") or {}).get("skill")
        if not isinstance(name, str) or not name.strip():
            return None
        kind, extra = "skill", {"name": name.strip(), "via": "tool"}
    else:
        return None
    now = time.time() if now is None else now
    record = {
        "at": int(now),
        "ts": datetime.fromtimestamp(now, timezone.utc).astimezone().isoformat(timespec="seconds"),
        "event": kind,
        "session": str(data.get("session_id") or ""),
        "project": Path(str(data.get("cwd") or "")).name,
    }
    record.update(extra)
    return record


def _restrict(path, mode):
    """Tighten permissions on files created elsewhere (e.g. by hand); best effort."""
    try:
        if os.name == "posix" and path.stat().st_mode & 0o777 != mode:
            os.chmod(str(path), mode)
    except OSError:
        pass


def _within(conn, deadline):
    """Let the next statement wait only for what is left of the call's lock budget."""
    remaining = max(0.0, deadline - time.monotonic())
    conn.execute("PRAGMA busy_timeout = %d" % int(remaining * 1000))


def connect(directory=None, deadline=None):
    """Open the journal, creating it with private permissions on first use."""
    deadline = time.monotonic() + LOCK_TIMEOUT if deadline is None else deadline
    directory = directory or journal_dir()
    path = directory / "journal.db"
    old_umask = os.umask(0o077)
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        _restrict(directory, 0o700)
        conn = sqlite3.connect(str(path), timeout=LOCK_TIMEOUT, isolation_level=None)
        _restrict(path, 0o600)
    finally:
        os.umask(old_umask)
    try:
        _within(conn, deadline)
        if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            _within(conn, deadline)
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                for statement in filter(None, (s.strip() for s in SCHEMA.split(";"))):
                    conn.execute(statement)
                conn.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)
            conn.execute("COMMIT")
        _within(conn, deadline)
        if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            _within(conn, deadline)
            conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = FULL")
    except Exception:
        conn.close()
        raise
    return conn


def prune(conn, now=None, cap=True, deadline=None):
    """Delete events older than 90 days; with cap, keep at most MAX_ROWS newest rows."""
    now = time.time() if now is None else now
    if deadline is not None:
        _within(conn, deadline)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("DELETE FROM events WHERE at < ?", (int(now) - MAX_AGE_SECONDS,))
        if cap:
            conn.execute(
                "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (MAX_ROWS,),
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def append(record, directory=None):
    deadline = time.monotonic() + LOCK_TIMEOUT
    conn = connect(directory, deadline)
    try:
        values = tuple(record.get(column, "" if column in ("session", "project") else None) for column in COLUMNS)
        _within(conn, deadline)
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "INSERT INTO events (%s) VALUES (%s)" % (", ".join(COLUMNS), ", ".join("?" * len(COLUMNS))),
                values,
            ).lastrowid
            conn.execute("DELETE FROM events WHERE at < ?", (int(time.time()) - MAX_AGE_SECONDS,))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if row % PRUNE_EVERY == 0:
            prune(conn, deadline=deadline)
    finally:
        conn.close()


def record(data):
    """Record one hook payload. Safe to call from any hook; never raises."""
    try:
        if not enabled() or sqlite3 is None:
            return
        event = build_event(data)
        if event:
            append(event)
    except Exception:
        pass


REMIND_EVERY = 7 * 24 * 3600


def prompt_session_marker(session_id, directory=None):
    """Where prompt-sharpen notes that a session already got the full evaluation note."""
    digest = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:32]
    return (directory or journal_dir()) / "prompt-sessions" / digest


def forget_prompt_session(session_id, directory=None):
    """Drop the marker so the next prompt gets the full note again (after compact or clear)."""
    if not session_id:
        return
    try:
        prompt_session_marker(session_id, directory).unlink()
    except OSError:
        pass


def _read_stamp(source, key):
    """Return (data, aware datetime or None); raise when the file exists but cannot be read."""
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("%s is not an object" % source.name)
    stamp = datetime.fromisoformat(data[key]) if data.get(key) else None
    if stamp is not None and stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return data, stamp


def pending_lessons(directory=None, now=None):
    """Count corrections and explicit preferences the session-start reminder should mention.

    The window starts where ``profile.py collect`` starts (profile.json ``updated``, or
    the last 30 days when there is none), moved forward to reviewed.json ``reviewed``
    when a later --me run looked without writing rules. Returns 0 when the journal or
    personal rules are off, when profile.json cannot be read (``--me`` would fail),
    when a reminder was already shown in this window within the last 7 days, or on
    any error. Read-only.
    """
    try:
        if not enabled() or sqlite3 is None:
            return 0
        directory = directory or journal_dir()
        path = directory / "journal.db"
        if not path.exists():
            return 0
        now = time.time() if now is None else now
        updated = None
        profile_path = directory / "profile.json"
        if profile_path.exists():
            try:
                profile, updated = _read_stamp(profile_path, "updated")
            except Exception:
                return 0
            if profile.get("enabled") is False:
                return 0
        at = int(updated.timestamp()) if updated else int(now) - 30 * 24 * 3600
        reviewed_path = directory / "reviewed.json"
        if reviewed_path.exists():
            try:
                reviewed = _read_stamp(reviewed_path, "reviewed")[1]
            except Exception:
                reviewed = None
            if reviewed:
                at = max(at, int(reviewed.timestamp()))
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        try:
            reminded = conn.execute(
                "SELECT count(*) FROM events WHERE event = 'reminded' AND at >= ?",
                (max(at, int(now) - REMIND_EVERY),)).fetchone()[0]
            if reminded:
                return 0
            return conn.execute(
                "SELECT count(*) FROM events WHERE event IN ('correction', 'explicit') AND at >= ?", (at,)
            ).fetchone()[0]
        finally:
            conn.close()
    except Exception:
        return 0


def record_reminder(directory=None, now=None):
    """Note that the session-start reminder was shown, so it backs off for 7 days."""
    try:
        if not enabled() or sqlite3 is None:
            return
        now = time.time() if now is None else now
        append({"at": int(now), "ts": datetime.fromtimestamp(now, timezone.utc).astimezone().isoformat(timespec="seconds"),
                "event": "reminded"}, directory)
    except Exception:
        pass


def dump(limit=200, directory=None, out=sys.stdout):
    path = (directory or journal_dir()) / "journal.db"
    if sqlite3 is None or not path.exists():
        return
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=LOCK_TIMEOUT)
    try:
        rows = conn.execute(
            "SELECT %s FROM events ORDER BY id DESC LIMIT ?" % ", ".join(COLUMNS[1:]), (limit,)
        ).fetchall()
    finally:
        conn.close()
    for row in reversed(rows):
        item = {key: value for key, value in zip(COLUMNS[1:], row) if value not in (None, "")}
        out.write(json.dumps(item, ensure_ascii=False) + "\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--dump"]:
        # Windows 控制台默认不是 UTF-8，中文摘要会报错。
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        limit = int(argv[2]) if argv[1:2] == ["--limit"] and len(argv) > 2 else 200
        dump(limit)
        return
    try:
        record(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Exception:
        pass


if __name__ == "__main__":
    main()
