"""Shared layout rules for the s-skills plugin marketplace.

Plugin versions live only in each plugin's manifest files. Marketplace
entries do not repeat the version: supported hosts use the copy
in plugin.json, and they warn if the two disagree.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGINS_DIR = ROOT / "plugins"
LOCK_PATH = ROOT / "plugin-versions.lock.json"

PLUGIN_ORDER = ("wukong", "wukong-panel")

# Docs that print the current plugin version. Each regex has one group: the
# version. bump_plugin_version.py rewrites them; check_marketplace.py compares.
DOC_VERSION_REFS = {
    "wukong": (
        ("README.md", re.compile(r"当前版本 (\d+\.\d+\.\d+)")),
        ("docs/architecture.md", re.compile(r"当前版本 \*\*(\d+\.\d+\.\d+)\*\*")),
        ("docs/architecture/wukong-panorama.html", re.compile(r"<title>wukong 技能全景 · (\d+\.\d+\.\d+)</title>")),
        ("docs/architecture/wukong-panorama.html", re.compile(r"版本 (\d+\.\d+\.\d+) ·")),
    ),
}

EXPECTED_SKILL_COUNTS = {
    "wukong": 38,
    "wukong-panel": 1,
}

# Skills removed from the repo over past releases. Active skills must not name them.
RETIRED_SKILLS = frozenset({
    "animate",
    "animation-glossary",
    "animation-performance",
    "apple-design",
    "apple-glass",
    "arena",
    "ask-sonner",
    "automate-me",
    "benchmark-checklist",
    "blast-radius",
    "brainstorming",
    "break-ui",
    "correct",
    "create-verification-skill",
    "design-system",
    "dispatching-parallel-agents",
    "e2e-testing",
    "emil-design",
    "executing-plans",
    "expo-animate",
    "figure-it-out",
    "find-animation-opportunities",
    "finishing-a-development-branch",
    "frontend-design",
    "html-mockup",
    "improve-animations",
    "in-your-own-words",
    "interrogate",
    "ketchup",
    "learn",
    "maintain-verification-skill",
    "make-bot-ui",
    "native-mobile-feel",
    "no-comments",
    "orca-bot-bug-hunt",
    "orca-bot-ci-triage",
    "orca-bot-deps",
    "orca-bot-pr-review",
    "orca-bot-release",
    "orca-bots",
    "patent-application",
    "patent-disclosure",
    "pdf",
    "pick-frontend-lib",
    "plain-language",
    "pptx",
    "premium-visual",
    "principle-attack-the-premise",
    "principle-boundary-discipline",
    "principle-build-the-lever",
    "principle-encode-lessons-in-structure",
    "principle-exhaust-the-design-space",
    "principle-experience-first",
    "principle-explain-the-number",
    "principle-fix-root-causes",
    "principle-foundational-thinking",
    "principle-guard-the-context-window",
    "principle-laziness-protocol",
    "principle-make-operations-idempotent",
    "principle-migrate-callers-then-delete-legacy-apis",
    "principle-minimize-reader-load",
    "principle-model-the-domain",
    "principle-never-block-on-the-human",
    "principle-outcome-oriented-execution",
    "principle-prove-it-works",
    "principle-redesign-from-first-principles",
    "principle-separate-before-serializing-shared-state",
    "principle-sequence-verifiable-units",
    "principle-subtract-before-you-add",
    "principle-test-behavior-not-implementation",
    "principle-type-system-discipline",
    "prototype",
    "recall",
    "receiving-code-review",
    "refactor-architecture",
    "remotion-create",
    "requesting-code-review",
    "review-animations",
    "s-help",
    "self-improvement",
    "setup-s-instructions",
    "setup-s-models",
    "shadcn",
    "sharpen",
    "show-me-your-work",
    "subagent-driven-development",
    "swarm",
    "systematic-debugging",
    "taste-skill",
    "teach",
    "technical-writing",
    "test-driven-development",
    "theme-factory",
    "timed-loop",
    "translate",
    "typescript-best-practices",
    "ui-ux-pro-max",
    "unslop",
    "using-git-worktrees",
    "verification-before-completion",
    "visual-suite",
    "web-design-guidelines",
    "writing-plans",
    "writing-skills",
    "wukong-agent",
    "wukong-mode",
    "xlsx",
})

MANIFEST_REL_PATHS = (
    "plugin.json",
    ".claude-plugin/plugin.json",
)

SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
KEBAB_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
CLAUDE_NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")
AGENT_NAME_RE = re.compile(r"^(?!.*(?:--|\\.\\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")

MARKETPLACE_NAME = "s-skills"

def plugin_dir(name: str) -> Path:
    return PLUGINS_DIR / name

def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))

def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")

def plugin_files(root: Path) -> list[Path]:
    """Files git would commit under root: tracked plus untracked, minus ignored.

    Ignored local files such as node_modules must not change the hash. Outside a
    git checkout every file counts.
    """
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
            cwd=root, capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"warning: git ls-files failed ({error}); hashing every file under {root}", file=sys.stderr)
        return list(root.rglob("*"))
    return [root / item.decode("utf-8") for item in set(listed.split(b"\0")) if item]

def content_hash(name: str) -> str:
    """Hash everything in the plugin except its registered manifest files.

    Manifests hold the version string. Leaving them out means a version bump
    does not look like a content change, and a content change does not hide
    inside a manifest edit.
    """
    root = plugin_dir(name)
    excluded = set(MANIFEST_REL_PATHS)
    files: list[Path] = []
    for path in plugin_files(root):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        if rel in excluded or rel.startswith("evals/results/"):
            continue
        files.append(path)
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()

def manifest_paths(name: str) -> list[Path]:
    return [plugin_dir(name) / rel for rel in MANIFEST_REL_PATHS]

def manifest_version(path: Path) -> str:
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("version"), str):
        raise ValueError(f"{path} is missing a string version")
    return data["version"]

def set_manifest_version(path: Path, version: str) -> None:
    data = read_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    data["version"] = version
    write_json(path, data)

def doc_versions(name: str) -> list[tuple[str, str | None]]:
    """Return (relative path, version printed in that doc or None)."""
    found: list[tuple[str, str | None]] = []
    for rel, pattern in DOC_VERSION_REFS.get(name, ()):
        path = ROOT / rel
        match = pattern.search(path.read_text(encoding="utf-8")) if path.is_file() else None
        found.append((rel, match.group(1) if match else None))
    return found

def set_doc_versions(name: str, version: str) -> None:
    for rel, pattern in DOC_VERSION_REFS.get(name, ()):
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        match = pattern.search(text)
        if not match:
            raise ValueError(f"{rel} has no version line matching {pattern.pattern!r}")
        start, end = match.span(1)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text[:start] + version + text[end:])

def load_lock() -> dict:
    data = read_json(LOCK_PATH)
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), dict):
        raise ValueError("plugin-versions.lock.json is missing a plugins object")
    return data

def bump_patch(version: str) -> str:
    match = SEMVER_RE.fullmatch(version)
    if not match:
        raise ValueError(f"version {version!r} is not X.Y.Z")
    major, minor, patch = (int(part) for part in match.groups())
    return f"{major}.{minor}.{patch + 1}"

def frontmatter_name(text: str) -> str | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    block = text[3:end]
    match = re.search(r"^name:\s*(.+?)\s*$", block, re.M)
    if not match:
        return None
    value = match.group(1)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1]
    return value

def skill_dirs(name: str) -> list[Path]:
    skills_root = plugin_dir(name) / "skills"
    found = []
    if not skills_root.is_dir():
        return found
    for child in sorted(skills_root.iterdir(), key=lambda item: item.name):
        if child.is_dir() and (child / "SKILL.md").is_file():
            found.append(child)
    return found
