#!/usr/bin/env python3
"""Living debug protocol for wukong: record, match, promote, validate, status.

Stores structured (signature, rootCause, verifiedFix) entries and proactive
validation rules in ``docs/project/debug-protocol.json`` (configurable via
``--dir``), and renders a compact human-readable ``debug-protocol.md`` on every
write. All commands print a single UTF-8 JSON object to stdout.

Security note: ``validate`` runs read-only by default (pass ``--record-stats``
to persist rule interception counts) and executes ``command`` checks directly
via the local shell unless ``--no-exec`` is passed.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    try:
        import msvcrt
    except ImportError:
        msvcrt = None

SCHEMA_VERSION = 1
DEFAULT_DIR = Path("docs/project")
JSON_FILENAME = "debug-protocol.json"
MD_FILENAME = "debug-protocol.md"
LOCK_FILENAME = ".debug-protocol.lock"
RENDER_ENTRY_LIMIT = 20
DEFAULT_COMMAND_TIMEOUT = 30
DEFAULT_EXCLUDE_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "target",
}

STAGES = ("build", "test", "runtime")
ENTRY_KINDS = ("reactive", "proactive")
RULE_ACTIONS = ("flag", "block")
CHECK_TYPES = ("file_regex", "file_must_match", "cross_ref", "json_keys", "command")
CROSS_REF_MODES = ("json_keys", "regex", "text")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_rel(path_str: str) -> str:
    normalized = path_str.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _is_unsafe_rel(rel_path: str) -> bool:
    if not rel_path or rel_path.startswith("/") or re.match(r"^[A-Za-z]:", rel_path):
        return True
    parts = [p for p in rel_path.split("/") if p]
    return ".." in parts


def _resolve_under_root(root: Path, rel_path: str, label: str) -> Path:
    normalized = _normalize_rel(rel_path)
    if _is_unsafe_rel(normalized):
        raise ValueError(f"{label} must stay within root: {rel_path}")
    root_resolved = root.resolve()
    candidate = (root_resolved / normalized).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"{label} escapes root: {rel_path}") from exc
    return candidate


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


@contextmanager
def _locked(directory: Path):
    """Serialize read-modify-write operations on debug-protocol.json and .md."""
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(str(directory / LOCK_FILENAME), "a+")
    acquired = False
    try:
        if fcntl:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            acquired = True
        elif msvcrt:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            acquired = True
        yield
    finally:
        try:
            if acquired:
                if fcntl:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                elif msvcrt:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()


def _empty_protocol() -> dict:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "version": 1,
        "updatedAt": _now_iso(),
        "entries": [],
        "rules": [],
    }


def protocol_paths(directory: Path) -> tuple[Path, Path]:
    return directory / JSON_FILENAME, directory / MD_FILENAME


def load_protocol(directory: Path) -> dict:
    json_path, _ = protocol_paths(directory)
    if not json_path.exists():
        return _empty_protocol()
    data = json.loads(json_path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list) or not isinstance(data.get("rules"), list):
        raise ValueError(f"{json_path} is not a valid debug protocol")
    return data


def _sorted_entries(entries: list[dict]) -> list[dict]:
    return sorted(
        entries,
        key=lambda e: (int(e.get("occurrences") or 0), str(e.get("lastMatchedAt") or "")),
        reverse=True,
    )


def render_markdown(protocol: dict) -> str:
    entries = protocol.get("entries") or []
    rules = protocol.get("rules") or []
    lines = [
        "# Debug Protocol（自动生成）",
        "",
        f"> 版本：v{protocol.get('version', 1)} | 更新：{protocol.get('updatedAt', '')} | "
        f"条目：{len(entries)} | 预检规则：{len(rules)}",
        "",
        "> 本文件由 `protocol.py` 自动渲染，事实源为同目录 `debug-protocol.json`。请勿手动改写。",
        "",
    ]
    if rules:
        lines += ["## 事前预检规则（Proactive Rules）", ""]
        lines += ["| ID | 名称 | 动作 | 检查数 | 拦截次数 |", "|---|---|---|---|---|"]
        for rule in rules:
            lines.append(
                f"| `{_escape_cell(rule.get('id', ''))}` | {_escape_cell(rule.get('name', ''))} "
                f"| `{_escape_cell(rule.get('action', 'flag'))}` | "
                f"{len(rule.get('checks') or [])} | {rule.get('preventionCount', 0)} |"
            )
        lines.append("")

    ordered = _sorted_entries(entries)
    shown = ordered[:RENDER_ENTRY_LIMIT]
    lines += [f"## 高频故障条目（Top {RENDER_ENTRY_LIMIT}）", ""]
    if shown:
        lines += ["| 错误码 | 阶段 | 命中 | 匹配模式 | 根因 | 已验证修复 |", "|---|---|---|---|---|---|"]
        for entry in shown:
            sig = entry.get("signature") or {}
            lines.append(
                f"| `{sig.get('errorCode', '')}` | {sig.get('stage', '')} | {entry.get('occurrences', 0)} "
                f"| `{_escape_cell(sig.get('messagePattern', ''))}` "
                f"| {_escape_cell(entry.get('rootCause', ''))} "
                f"| {_escape_cell(entry.get('verifiedFix', ''))} |"
            )
    else:
        lines.append("暂无故障条目。")
    if len(ordered) > RENDER_ENTRY_LIMIT:
        hidden = len(ordered) - RENDER_ENTRY_LIMIT
        lines += ["", f"> 其余 {hidden} 条低频记录保存在 `debug-protocol.json`，请用 `protocol.py match` 按错误码检索。"]
    lines.append("")
    return "\n".join(lines)


def _escape_cell(value: str) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")[:120]


def save_protocol(directory: Path, protocol: dict, bump: bool = False) -> None:
    if bump:
        protocol["version"] = int(protocol.get("version") or 0) + 1
    protocol["updatedAt"] = _now_iso()
    md_text = render_markdown(protocol)
    json_text = json.dumps(protocol, ensure_ascii=False, indent=2) + "\n"
    json_path, md_path = protocol_paths(directory)
    _atomic_write_text(json_path, json_text)
    _atomic_write_text(md_path, md_text)


def _compile_regex(pattern: str, label: str) -> re.Pattern:
    if not isinstance(pattern, str) or not pattern:
        raise ValueError(f"{label} must be a non-empty regex string")
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex in {label}: {exc}") from exc


def _entry_id(stage: str, code: str, pattern: str, file_context: str | None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", code.lower()).strip("-")[:20] or "err"
    digest = hashlib.sha256(f"{stage}|{code}|{pattern}|{file_context or ''}".encode("utf-8")).hexdigest()[:8]
    return f"entry-{slug}-{digest}"


# ------------------------------------------------------------------ commands

def cmd_init(directory: Path) -> dict:
    with _locked(directory):
        json_path, md_path = protocol_paths(directory)
        if json_path.exists():
            protocol = load_protocol(directory)
            if not md_path.exists():
                _atomic_write_text(md_path, render_markdown(protocol))
            return {"ok": True, "created": False, "json": str(json_path), "markdown": str(md_path)}
        protocol = _empty_protocol()
        save_protocol(directory, protocol, bump=False)
        return {"ok": True, "created": True, "json": str(json_path), "markdown": str(md_path)}


def cmd_record(
    directory: Path,
    stage: str,
    code: str,
    pattern: str,
    cause: str,
    fix: str,
    kind: str = "reactive",
    file_context: str | None = None,
    tags: list[str] | None = None,
) -> dict:
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}")
    if kind not in ENTRY_KINDS:
        raise ValueError(f"kind must be one of {ENTRY_KINDS}")
    if not code.strip() or not cause.strip() or not fix.strip():
        raise ValueError("code, cause and fix must be non-empty")
    _compile_regex(pattern, "messagePattern")

    ctx = _normalize_rel(file_context) if file_context else None
    clean_tags = sorted({t.strip() for t in (tags or []) if t.strip()})
    now = _now_iso()

    with _locked(directory):
        protocol = load_protocol(directory)

        for entry in protocol["entries"]:
            sig = entry.get("signature") or {}
            if (
                sig.get("stage") == stage
                and str(sig.get("errorCode", "")).lower() == code.strip().lower()
                and sig.get("messagePattern") == pattern
                and sig.get("fileContext") == ctx
            ):
                entry["occurrences"] = int(entry.get("occurrences") or 0) + 1
                entry["lastMatchedAt"] = now
                entry["rootCause"] = cause.strip()
                entry["verifiedFix"] = fix.strip()
                if clean_tags:
                    entry["tags"] = sorted(set(entry.get("tags") or []) | set(clean_tags))
                save_protocol(directory, protocol, bump=True)
                return {"ok": True, "deduplicated": True, "entry": entry}

        entry = {
            "id": _entry_id(stage, code.strip(), pattern, ctx),
            "kind": kind,
            "signature": {
                "stage": stage,
                "errorCode": code.strip(),
                "messagePattern": pattern,
                "fileContext": ctx,
            },
            "rootCause": cause.strip(),
            "verifiedFix": fix.strip(),
            "tags": clean_tags,
            "occurrences": 1,
            "createdAt": now,
            "lastMatchedAt": now,
        }
        protocol["entries"].append(entry)
        save_protocol(directory, protocol, bump=True)
        return {"ok": True, "deduplicated": False, "entry": entry}


def _file_matches_context(file_path: str | None, context: str | None) -> bool:
    if not context or not file_path:
        return True
    normalized = _normalize_rel(file_path)
    if fnmatch.fnmatch(normalized, context):
        return True
    return "**/" in context and fnmatch.fnmatch(normalized, context.replace("**/", ""))


def cmd_match(directory: Path, stage: str, code: str, message: str = "", file_path: str | None = None) -> dict:
    protocol = load_protocol(directory)
    matches = []
    target_code = code.strip().lower()
    for entry in protocol["entries"]:
        sig = entry.get("signature") or {}
        if stage and sig.get("stage") != stage:
            continue
        if target_code and str(sig.get("errorCode", "")).lower() != target_code:
            continue
        if not _file_matches_context(file_path, sig.get("fileContext")):
            continue
        if not message:
            matches.append(entry)
            continue
        try:
            if re.search(sig.get("messagePattern", ""), message):
                matches.append(entry)
        except re.error:
            continue
    return {"ok": True, "matches": _sorted_entries(matches)}


def cmd_candidates(directory: Path, threshold: int = 3) -> dict:
    if threshold < 1:
        raise ValueError("threshold must be >= 1")
    protocol = load_protocol(directory)
    covered = {eid for rule in protocol["rules"] for eid in (rule.get("derivedFrom") or [])}
    grouped: dict[str, list[dict]] = {}
    display_code: dict[str, str] = {}
    for entry in protocol["entries"]:
        if entry.get("kind") != "reactive" or entry.get("id") in covered:
            continue
        raw_code = str((entry.get("signature") or {}).get("errorCode") or "").strip()
        key = raw_code.lower()
        display_code.setdefault(key, raw_code)
        grouped.setdefault(key, []).append(entry)

    candidates = []
    for key, items in sorted(grouped.items()):
        total = sum(int(e.get("occurrences") or 0) for e in items)
        if total >= threshold:
            candidates.append({
                "errorCode": display_code[key],
                "totalOccurrences": total,
                "entryIds": [e["id"] for e in items],
                "entries": _sorted_entries(items),
            })
    candidates.sort(key=lambda c: c["totalOccurrences"], reverse=True)
    return {"ok": True, "threshold": threshold, "candidates": candidates}


def _validate_rel_field(check: dict, field: str, index: int) -> str | None:
    value = check.get(field)
    if not isinstance(value, str) or not value.strip():
        return f"checks[{index}].{field} is required"
    if _is_unsafe_rel(_normalize_rel(value)):
        return f"checks[{index}].{field} must stay within root: {value}"
    return None


def _validate_check_spec(check: object, index: int) -> str | None:
    if not isinstance(check, dict):
        return f"checks[{index}] must be an object"
    ctype = check.get("type")
    if ctype not in CHECK_TYPES:
        return f"checks[{index}].type must be one of {CHECK_TYPES}"
    if not isinstance(check.get("violationMessage"), str) or not check["violationMessage"].strip():
        return f"checks[{index}].violationMessage must be a non-empty string"
    if "allowEmpty" in check and check["allowEmpty"] is not None:
        if not isinstance(check["allowEmpty"], bool):
            return f"checks[{index}].allowEmpty must be a boolean"
    if ctype in ("file_regex", "file_must_match"):
        err = _validate_rel_field(check, "filePattern", index)
        if err:
            return err
        _compile_regex(check.get("pattern", ""), f"checks[{index}].pattern")
    elif ctype == "cross_ref":
        err = _validate_rel_field(check, "sourcePattern", index)
        if err:
            return err
        _compile_regex(check.get("sourceRegex", ""), f"checks[{index}].sourceRegex")
        err = _validate_rel_field(check, "targetPath", index)
        if err:
            return err
        if check.get("targetMode") not in CROSS_REF_MODES:
            return f"checks[{index}].targetMode must be one of {CROSS_REF_MODES}"
        if "targetPattern" in check and check["targetPattern"] is not None:
            if not isinstance(check["targetPattern"], str) or not check["targetPattern"].strip():
                return f"checks[{index}].targetPattern must be a non-empty string"
            _compile_regex(check["targetPattern"].replace("{key}", "x"), f"checks[{index}].targetPattern")
    elif ctype == "json_keys":
        err = _validate_rel_field(check, "filePath", index)
        if err:
            return err
        keys = check.get("requiredKeys")
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k.strip() for k in keys):
            return f"checks[{index}].requiredKeys must be a non-empty string list"
    elif ctype == "command":
        if not isinstance(check.get("command"), str) or not check["command"].strip():
            return f"checks[{index}].command is required"
        if "timeoutSec" in check and check["timeoutSec"] is not None:
            if isinstance(check["timeoutSec"], bool) or not isinstance(check["timeoutSec"], (int, float)) or check["timeoutSec"] <= 0:
                return f"checks[{index}].timeoutSec must be a positive number"
        if "expectExit" in check and check["expectExit"] is not None:
            if isinstance(check["expectExit"], bool) or not isinstance(check["expectExit"], int):
                return f"checks[{index}].expectExit must be an integer"
        if "cwd" in check and check["cwd"] is not None:
            if not isinstance(check["cwd"], str) or not check["cwd"].strip():
                return f"checks[{index}].cwd must be a non-empty string"
            if _is_unsafe_rel(_normalize_rel(check["cwd"])):
                return f"checks[{index}].cwd must stay within root: {check['cwd']}"
    return None


def _validate_rule_spec(raw: object, protocol: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("rule file must contain a JSON object")
    rid = raw.get("id")
    if not isinstance(rid, str) or not ID_RE.match(rid):
        raise ValueError("rule id must match ^[a-z0-9][a-z0-9_-]{0,63}$")
    if any(r.get("id") == rid for r in protocol["rules"]):
        raise ValueError(f"rule id already exists: {rid}")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("rule name is required")
    action = raw.get("action", "flag")
    if action not in RULE_ACTIONS:
        raise ValueError(f"rule action must be one of {RULE_ACTIONS}")
    checks = raw.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError("rule checks must be a non-empty list")
    for idx, check in enumerate(checks):
        err = _validate_check_spec(check, idx)
        if err:
            raise ValueError(err)

    derived = raw.get("derivedFrom")
    if derived is None:
        derived = []
    if not isinstance(derived, list) or not all(isinstance(i, str) and i.strip() for i in derived):
        raise ValueError("derivedFrom must be a list of entry ids")
    known_entries = {e.get("id") for e in protocol["entries"]}
    missing = [i for i in derived if i not in known_entries]
    if missing:
        raise ValueError(f"derivedFrom references unknown entry id(s): {', '.join(missing)}")

    preconditions = raw.get("preconditions")
    if preconditions is None:
        preconditions = []
    if not isinstance(preconditions, list) or not all(isinstance(p, str) for p in preconditions):
        raise ValueError("preconditions must be a list of strings")

    now = _now_iso()
    return {
        "id": rid,
        "name": name.strip(),
        "description": str(raw.get("description") or "").strip(),
        "preconditions": preconditions,
        "action": action,
        "checks": checks,
        "derivedFrom": derived,
        "preventionCount": 0,
        "createdAt": now,
        "updatedAt": now,
        "lastTriggeredAt": None,
    }


def cmd_promote(directory: Path, rule_file: Path) -> dict:
    raw = json.loads(rule_file.read_text(encoding="utf-8-sig"))
    with _locked(directory):
        protocol = load_protocol(directory)
        rule = _validate_rule_spec(raw, protocol)
        protocol["rules"].append(rule)
        save_protocol(directory, protocol, bump=True)
        return {"ok": True, "rule": rule}


def _require_protocol_file(directory: Path) -> Path:
    json_path, _ = protocol_paths(directory)
    if not json_path.exists():
        raise ValueError(f"debug protocol not found: {json_path}")
    return json_path


def cmd_remove_rule(directory: Path, rule_id: str) -> dict:
    _require_protocol_file(directory)
    with _locked(directory):
        protocol = load_protocol(directory)
        for idx, rule in enumerate(protocol["rules"]):
            if rule.get("id") == rule_id:
                removed = protocol["rules"].pop(idx)
                save_protocol(directory, protocol, bump=True)
                return {"ok": True, "ruleId": rule_id, "rule": removed}
        raise ValueError(f"rule not found: {rule_id}")


def cmd_remove_entry(directory: Path, entry_id: str) -> dict:
    _require_protocol_file(directory)
    with _locked(directory):
        protocol = load_protocol(directory)
        removed = None
        for idx, entry in enumerate(protocol["entries"]):
            if entry.get("id") == entry_id:
                removed = protocol["entries"].pop(idx)
                break
        if removed is None:
            raise ValueError(f"entry not found: {entry_id}")
        now = _now_iso()
        pruned_from: list[str] = []
        for rule in protocol["rules"]:
            derived = rule.get("derivedFrom") or []
            if entry_id in derived:
                rule["derivedFrom"] = [eid for eid in derived if eid != entry_id]
                rule["updatedAt"] = now
                pruned_from.append(rule["id"])
        save_protocol(directory, protocol, bump=True)
        return {"ok": True, "entryId": entry_id, "entry": removed, "prunedFromRules": pruned_from}


def cmd_set_action(directory: Path, rule_id: str, action: str) -> dict:
    if action not in RULE_ACTIONS:
        raise ValueError(f"action must be one of {RULE_ACTIONS}")
    _require_protocol_file(directory)
    with _locked(directory):
        protocol = load_protocol(directory)
        for rule in protocol["rules"]:
            if rule.get("id") == rule_id:
                rule["action"] = action
                rule["updatedAt"] = _now_iso()
                save_protocol(directory, protocol, bump=True)
                return {"ok": True, "rule": rule}
        raise ValueError(f"rule not found: {rule_id}")


# --------------------------------------------------------------- validation

def _explicit_exclude_dirs(normalized_pattern: str) -> set[str]:
    parts = [p for p in normalized_pattern.split("/") if p]
    return {
        seg
        for seg in parts
        if seg in DEFAULT_EXCLUDE_DIRS and not any(ch in seg for ch in "*?[")
    }


def _glob_files(root: Path, pattern: str) -> list[Path]:
    normalized = _normalize_rel(pattern)
    if _is_unsafe_rel(normalized):
        raise ValueError(f"glob pattern must stay within root: {pattern}")
    root_resolved = root.resolve()
    explicit_dirs = _explicit_exclude_dirs(normalized)
    matched = []
    for path in sorted(root_resolved.glob(normalized)):
        if not path.is_file():
            continue
        try:
            resolved_rel = path.resolve().relative_to(root_resolved)
            direct_rel = path.relative_to(root_resolved)
        except ValueError:
            continue
        dir_parts = set(direct_rel.parts[:-1]) | set(resolved_rel.parts[:-1])
        if any(seg in DEFAULT_EXCLUDE_DIRS and seg not in explicit_dirs for seg in dir_parts):
            continue
        matched.append(path)
    return matched


def _collect_json_keys(obj: object, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else k
            keys.add(k)
            keys.add(full)
            keys |= _collect_json_keys(v, full)
    elif isinstance(obj, list):
        for item in obj:
            keys |= _collect_json_keys(item, prefix)
    return keys


def _has_dot_key(obj: object, dot_path: str) -> bool:
    current = obj
    for part in dot_path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def _run_file_regex(root: Path, check: dict, must_match: bool) -> tuple[list[str], list[str]]:
    root_resolved = root.resolve()
    regex = _compile_regex(check["pattern"], "pattern")
    files = _glob_files(root_resolved, check["filePattern"])
    warnings: list[str] = []
    if not files and check.get("allowEmpty") is not True:
        warnings.append(
            f"{check['violationMessage']} (glob matched 0 files: {check['filePattern']})"
        )
    violations: list[str] = []
    for path in files:
        rel = path.relative_to(root_resolved).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        found = bool(regex.search(text))
        if must_match and not found:
            violations.append(f"{check['violationMessage']} ({rel})")
        elif not must_match and found:
            violations.append(f"{check['violationMessage']} ({rel})")
    return violations, warnings


def _run_cross_ref(root: Path, check: dict) -> tuple[list[str], list[str]]:
    root_resolved = root.resolve()
    target = _resolve_under_root(root_resolved, check["targetPath"], "targetPath")
    if not target.is_file():
        return [f"{check['violationMessage']} (target missing: {check['targetPath']})"], []
    mode = check["targetMode"]
    target_text = target.read_text(encoding="utf-8-sig", errors="replace")
    json_key_set = _collect_json_keys(json.loads(target_text)) if mode == "json_keys" else set()
    regex = _compile_regex(check["sourceRegex"], "sourceRegex")

    files = _glob_files(root_resolved, check["sourcePattern"])
    warnings: list[str] = []
    if not files and check.get("allowEmpty") is not True:
        warnings.append(
            f"{check['violationMessage']} (glob matched 0 files: {check['sourcePattern']})"
        )
    violations: list[str] = []
    for src in files:
        rel = src.relative_to(root_resolved).as_posix()
        text = src.read_text(encoding="utf-8", errors="replace")
        for match in regex.finditer(text):
            key = next((g for g in match.groups() if g is not None), match.group(0))
            if mode == "json_keys":
                present = key in json_key_set
            elif mode == "regex":
                tpl = check.get("targetPattern")
                needle = tpl.replace("{key}", re.escape(key)) if tpl else re.escape(key)
                present = bool(re.search(needle, target_text))
            else:
                present = key in target_text
            if not present:
                violations.append(f"{check['violationMessage']} ({rel}: '{key}')")
    return violations, warnings


def _run_json_keys(root: Path, check: dict) -> list[str]:
    target = _resolve_under_root(root, check["filePath"], "filePath")
    if not target.is_file():
        return [f"{check['violationMessage']} (file missing: {check['filePath']})"]
    data = json.loads(target.read_text(encoding="utf-8-sig"))
    violations = []
    for key in check["requiredKeys"]:
        if not _has_dot_key(data, key):
            violations.append(f"{check['violationMessage']} ({check['filePath']}: missing '{key}')")
    return violations


def _run_command(root: Path, check: dict) -> list[str]:
    cwd = _resolve_under_root(root, check["cwd"], "cwd") if check.get("cwd") else root.resolve()
    raw_timeout = check.get("timeoutSec")
    timeout = float(raw_timeout) if raw_timeout is not None else float(DEFAULT_COMMAND_TIMEOUT)
    raw_expected = check.get("expectExit")
    expected = int(raw_expected) if raw_expected is not None else 0
    try:
        proc = subprocess.run(
            check["command"],
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return [f"{check['violationMessage']} (command timed out after {timeout}s)"]
    if proc.returncode != expected:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[:2]
        suffix = f": {' | '.join(detail)}" if detail else ""
        return [f"{check['violationMessage']} (exit {proc.returncode}, expected {expected}{suffix})"]
    return []


def _run_rule(root: Path, rule: dict, no_exec: bool) -> dict:
    violations: list[str] = []
    warnings: list[str] = []
    executed_checks = 0
    skipped_checks = 0
    for check in rule.get("checks") or []:
        ctype = check.get("type")
        if ctype == "command" and no_exec:
            skipped_checks += 1
            continue
        executed_checks += 1
        try:
            if ctype == "file_regex":
                v, w = _run_file_regex(root, check, must_match=False)
                violations.extend(v)
                warnings.extend(w)
            elif ctype == "file_must_match":
                v, w = _run_file_regex(root, check, must_match=True)
                violations.extend(v)
                warnings.extend(w)
            elif ctype == "cross_ref":
                v, w = _run_cross_ref(root, check)
                violations.extend(v)
                warnings.extend(w)
            elif ctype == "json_keys":
                violations.extend(_run_json_keys(root, check))
            elif ctype == "command":
                violations.extend(_run_command(root, check))
        except Exception as exc:
            violations.append(f"{check.get('violationMessage', ctype)} (check error: {exc})")
    return {
        "ruleId": rule["id"],
        "name": rule["name"],
        "action": rule["action"],
        "passed": len(violations) == 0,
        "skipped": skipped_checks > 0 and executed_checks == 0,
        "executedChecks": executed_checks,
        "skippedChecks": skipped_checks,
        "warnings": warnings,
        "violations": violations,
    }


def _validate_protocol(directory: Path, root: Path, protocol: dict, no_exec: bool, record_stats: bool) -> tuple[int, dict]:
    results = []
    triggered_any = False
    blocked = False
    now = _now_iso()

    for rule in protocol["rules"]:
        result = _run_rule(root, rule, no_exec=no_exec)
        results.append(result)
        if result["violations"]:
            if record_stats:
                rule["preventionCount"] = int(rule.get("preventionCount") or 0) + 1
                rule["lastTriggeredAt"] = now
                rule["updatedAt"] = now
                triggered_any = True
            if rule.get("action") == "block":
                blocked = True

    if record_stats and triggered_any:
        save_protocol(directory, protocol, bump=False)

    payload = {
        "ok": not blocked,
        "blocked": blocked,
        "totalRules": len(results),
        "failedRules": sum(1 for r in results if not r["passed"]),
        "totalWarnings": sum(len(r["warnings"]) for r in results),
        "results": results,
    }
    return (2 if blocked else 0), payload


def cmd_validate(
    directory: Path,
    root: Path,
    no_exec: bool = False,
    record_stats: bool = False,
) -> tuple[int, dict]:
    json_path, _ = protocol_paths(directory)
    if not record_stats or not json_path.exists():
        protocol = load_protocol(directory)
        return _validate_protocol(directory, root, protocol, no_exec=no_exec, record_stats=False)
    with _locked(directory):
        protocol = load_protocol(directory)
        return _validate_protocol(directory, root, protocol, no_exec=no_exec, record_stats=True)


def cmd_status(directory: Path) -> dict:
    protocol = load_protocol(directory)
    entries = protocol["entries"]
    rules = protocol["rules"]
    top_entries = [
        {"id": e["id"], "errorCode": e["signature"]["errorCode"], "occurrences": e["occurrences"]}
        for e in _sorted_entries(entries)[:5]
    ]
    zero_rules = [
        {"id": r["id"], "name": r["name"], "action": r["action"], "createdAt": r.get("createdAt")}
        for r in rules
        if int(r.get("preventionCount") or 0) == 0
    ]
    return {
        "ok": True,
        "version": protocol.get("version", 1),
        "updatedAt": protocol.get("updatedAt"),
        "entries": len(entries),
        "rules": len(rules),
        "topEntries": top_entries,
        "zeroPreventionRules": zero_rules,
    }


# ---------------------------------------------------------------------- cli

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Living debug protocol manager for wukong.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--dir", type=Path, default=DEFAULT_DIR)

    p_rec = sub.add_parser("record")
    p_rec.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_rec.add_argument("--stage", required=True, choices=STAGES)
    p_rec.add_argument("--code", required=True)
    p_rec.add_argument("--pattern", required=True)
    p_rec.add_argument("--cause", required=True)
    p_rec.add_argument("--fix", required=True)
    p_rec.add_argument("--kind", default="reactive", choices=ENTRY_KINDS)
    p_rec.add_argument("--file-context", default=None)
    p_rec.add_argument("--tags", default="")

    p_match = sub.add_parser("match")
    p_match.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_match.add_argument("--stage", default="", choices=("", *STAGES))
    p_match.add_argument("--code", default="")
    p_match.add_argument("--message", default="")
    p_match.add_argument("--file", dest="file_path", default=None)

    p_cand = sub.add_parser("candidates")
    p_cand.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_cand.add_argument("--threshold", type=int, default=3)

    p_prom = sub.add_parser("promote")
    p_prom.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_prom.add_argument("--file", dest="rule_file", type=Path, required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_val.add_argument("--root", type=Path, default=Path("."))
    p_val.add_argument("--no-exec", action="store_true")
    p_val.add_argument("--record-stats", action="store_true")

    p_rm_rule = sub.add_parser("remove-rule")
    p_rm_rule.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_rm_rule.add_argument("--id", dest="rule_id", required=True)

    p_rm_entry = sub.add_parser("remove-entry")
    p_rm_entry.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_rm_entry.add_argument("--id", dest="entry_id", required=True)

    p_set_act = sub.add_parser("set-action")
    p_set_act.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p_set_act.add_argument("--id", dest="rule_id", required=True)
    p_set_act.add_argument("--action", required=True, choices=RULE_ACTIONS)

    p_st = sub.add_parser("status")
    p_st.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            code, res = 0, cmd_init(args.dir)
        elif args.command == "record":
            tags = [t for t in args.tags.split(",") if t.strip()]
            code, res = 0, cmd_record(
                args.dir, args.stage, args.code, args.pattern, args.cause, args.fix,
                kind=args.kind, file_context=args.file_context, tags=tags,
            )
        elif args.command == "match":
            code, res = 0, cmd_match(args.dir, args.stage, args.code, args.message, args.file_path)
        elif args.command == "candidates":
            code, res = 0, cmd_candidates(args.dir, args.threshold)
        elif args.command == "promote":
            code, res = 0, cmd_promote(args.dir, args.rule_file)
        elif args.command == "validate":
            code, res = cmd_validate(
                args.dir,
                args.root.resolve(),
                no_exec=args.no_exec,
                record_stats=args.record_stats,
            )
        elif args.command == "remove-rule":
            code, res = 0, cmd_remove_rule(args.dir, args.rule_id)
        elif args.command == "remove-entry":
            code, res = 0, cmd_remove_entry(args.dir, args.entry_id)
        elif args.command == "set-action":
            code, res = 0, cmd_set_action(args.dir, args.rule_id, args.action)
        else:
            code, res = 0, cmd_status(args.dir)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        code, res = 1, {"ok": False, "error": str(exc)}
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
