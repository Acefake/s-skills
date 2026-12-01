"""Tests for plugins/wukong/skills/debug/scripts/protocol.py."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/wukong/skills/debug/scripts/protocol.py"


def load_protocol():
    spec = importlib.util.spec_from_file_location("wukong_debug_protocol", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args: str, cwd: Path) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    return proc.returncode, json.loads(proc.stdout)


class DebugProtocolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_init_creates_json_and_md_and_is_idempotent(self) -> None:
        code, res = run_cli("init", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(res["ok"])
        json_path = self.repo / "docs/project/debug-protocol.json"
        md_path = self.repo / "docs/project/debug-protocol.md"
        self.assertTrue(json_path.is_file())
        self.assertTrue(md_path.is_file())

        # Record one entry, then run init again; entry must remain intact.
        code, _ = run_cli(
            "record",
            "--stage", "build",
            "--code", "TS2307",
            "--pattern", r"Cannot find module '(.+)'",
            "--cause", "Wrong relative import depth",
            "--fix", "Fix import path",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        code, second = run_cli("init", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertFalse(second["created"])
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["entries"]), 1)

    def test_record_deduplicates_increments_and_caps_rendered_markdown(self) -> None:
        proto = load_protocol()
        for i in range(25):
            code, res = run_cli(
                "record",
                "--stage", "build",
                "--code", f"E{i:03d}",
                "--pattern", f"error number {i}",
                "--cause", f"cause {i}",
                "--fix", f"fix {i}",
                cwd=self.repo,
            )
            self.assertEqual(code, 0)
            self.assertTrue(res["ok"])

        # Duplicate record increments occurrences instead of adding a 26th entry.
        code, dup = run_cli(
            "record",
            "--stage", "build",
            "--code", "E000",
            "--pattern", "error number 0",
            "--cause", "cause 0",
            "--fix", "fix 0",
            "--tags", "import,ts",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        self.assertEqual(dup["entry"]["occurrences"], 2)
        self.assertEqual(dup["entry"]["tags"], ["import", "ts"])

        data = json.loads((self.repo / "docs/project/debug-protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["entries"]), 25)
        md = (self.repo / "docs/project/debug-protocol.md").read_text(encoding="utf-8")
        self.assertIn("E000", md)
        self.assertIn(f"Top {proto.RENDER_ENTRY_LIMIT}", md)
        self.assertIn("protocol.py match", md)

    def test_record_rejects_invalid_regex(self) -> None:
        code, res = run_cli(
            "record",
            "--stage", "runtime",
            "--code", "TypeError",
            "--pattern", "[unclosed",
            "--cause", "bad",
            "--fix", "bad",
            cwd=self.repo,
        )
        self.assertNotEqual(code, 0)
        self.assertFalse(res["ok"])
        self.assertIn("regex", res["error"].lower())

    def test_match_filters_by_stage_code_regex_and_windows_file_context(self) -> None:
        run_cli(
            "record",
            "--stage", "build",
            "--code", "TS2307",
            "--pattern", r"Cannot find module '(.+)'",
            "--file-context", "src/scenes/*.ts",
            "--cause", "Scene relative import depth",
            "--fix", "Use ../utils",
            cwd=self.repo,
        )
        # Bump occurrences of a broader match so ordering is tested.
        for _ in range(2):
            run_cli(
                "record",
                "--stage", "build",
                "--code", "TS2307",
                "--pattern", r"Cannot find module '(.+)'",
                "--cause", "Generic missing import",
                "--fix", "Check package or path",
                cwd=self.repo,
            )

        code, res = run_cli(
            "match",
            "--stage", "build",
            "--code", "ts2307",
            "--message", "Cannot find module '../missing'",
            "--file", r"src\scenes\Title.ts",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(res["matches"]), 2)
        self.assertEqual(res["matches"][0]["occurrences"], 2)

        # File outside fileContext should match only the generic entry.
        code, other = run_cli(
            "match",
            "--stage", "build",
            "--code", "TS2307",
            "--message", "Cannot find module '../missing'",
            "--file", "tests/unit.ts",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(other["matches"]), 1)
        self.assertEqual(other["matches"][0]["rootCause"], "Generic missing import")

    def test_candidates_and_promote_lifecycle(self) -> None:
        entry_id = None
        for _ in range(3):
            _, rec = run_cli(
                "record",
                "--stage", "runtime",
                "--code", "TextureNotFound",
                "--pattern", r"Texture '(.+)' missing",
                "--cause", "Key absent in asset-pack.json",
                "--fix", "Register texture key",
                cwd=self.repo,
            )
            entry_id = rec["entry"]["id"]

        # Below threshold entry should not show up.
        run_cli(
            "record",
            "--stage", "test",
            "--code", "AssertionError",
            "--pattern", "expected .* got .*",
            "--cause", "Off by one",
            "--fix", "Fix index",
            cwd=self.repo,
        )

        code, cand = run_cli("candidates", "--threshold", "3", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(cand["candidates"]), 1)
        self.assertEqual(cand["candidates"][0]["errorCode"], "TextureNotFound")
        self.assertEqual(cand["candidates"][0]["totalOccurrences"], 3)

        # Promote invalid derivedFrom fails cleanly.
        bad_rule = self.repo / "bad-rule.json"
        bad_rule.write_text(json.dumps({
            "id": "rule-texture",
            "name": "Texture key check",
            "description": "Verify textures exist",
            "preconditions": ["has asset-pack.json"],
            "action": "flag",
            "derivedFrom": ["entry-does-not-exist"],
            "checks": [
                {"type": "file_regex", "filePattern": "src/*.ts", "pattern": "TODO", "violationMessage": "todo"}
            ],
        }), encoding="utf-8")
        code, err = run_cli("promote", "--file", str(bad_rule), cwd=self.repo)
        self.assertNotEqual(code, 0)
        self.assertFalse(err["ok"])

        # Promote valid rule succeeds and removes group from candidates.
        good_rule = self.repo / "good-rule.json"
        good_rule.write_text(json.dumps({
            "id": "rule-texture",
            "name": "Texture key check",
            "description": "Verify textures exist",
            "preconditions": ["has asset-pack.json"],
            "action": "flag",
            "derivedFrom": [entry_id],
            "checks": [
                {"type": "file_regex", "filePattern": "src/*.ts", "pattern": "TODO: Replace", "violationMessage": "placeholder"}
            ],
        }), encoding="utf-8")
        code, promoted = run_cli("promote", "--file", str(good_rule), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(promoted["ok"])

        code, cand_after = run_cli("candidates", "--threshold", "3", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(cand_after["candidates"], [])

    def test_validate_supports_all_five_check_types_and_exit_codes(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "src/app.ts").write_text(
            "const a = useKey('hero');\nconst b = useKey('missing_key');\n// TODO: Replace\n",
            encoding="utf-8",
        )
        (self.repo / "src/main.ts").write_text(
            "register('Home');\n",
            encoding="utf-8",
        )
        (self.repo / "src/nav.ts").write_text(
            "goto('Home');\ngoto('Settings');\n",
            encoding="utf-8",
        )
        (self.repo / "config.json").write_text(
            json.dumps({"assets": {"hero": "hero.png"}, "app": {"name": "demo"}}),
            encoding="utf-8",
        )

        run_cli("init", cwd=self.repo)
        rules = [
            {
                "id": "rule-static-flag",
                "name": "Static consistency checks",
                "description": "Checks regex, must_match, cross_ref, json_keys",
                "preconditions": ["has src/"],
                "action": "flag",
                "derivedFrom": [],
                "checks": [
                    {
                        "type": "file_regex",
                        "filePattern": "src/*.ts",
                        "pattern": r"TODO:\s*Replace",
                        "violationMessage": "Leftover template placeholder",
                    },
                    {
                        "type": "file_must_match",
                        "filePattern": "src/main.ts",
                        "pattern": r"export\s+",
                        "violationMessage": "main.ts should export entry",
                    },
                    {
                        "type": "cross_ref",
                        "sourcePattern": "src/app.ts",
                        "sourceRegex": r"useKey\('([^']+)'\)",
                        "targetPath": "config.json",
                        "targetMode": "json_keys",
                        "violationMessage": "Missing asset key in config.json",
                    },
                    {
                        "type": "cross_ref",
                        "sourcePattern": "src/nav.ts",
                        "sourceRegex": r"goto\('([^']+)'\)",
                        "targetPath": "src/main.ts",
                        "targetMode": "text",
                        "violationMessage": "Unregistered route in main.ts",
                    },
                    {
                        "type": "json_keys",
                        "filePath": "config.json",
                        "requiredKeys": ["app.name", "app.version"],
                        "violationMessage": "Missing required config key",
                    },
                ],
            },
            {
                "id": "rule-cmd-block",
                "name": "Custom script gate",
                "description": "Runs a failing command",
                "preconditions": [],
                "action": "block",
                "derivedFrom": [],
                "checks": [
                    {
                        "type": "command",
                        "command": f'"{sys.executable}" -c "import sys; sys.exit(1)"',
                        "expectExit": 0,
                        "timeoutSec": 10,
                        "violationMessage": "Custom check script failed",
                    }
                ],
            },
        ]
        for rule in rules:
            rule_path = self.repo / f"{rule['id']}.json"
            rule_path.write_text(json.dumps(rule), encoding="utf-8")
            code, res = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
            self.assertEqual(code, 0, res)

        # Full validate runs command -> block violation returns exit code 2 (read-only by default).
        json_path = self.repo / "docs/project/debug-protocol.json"
        before_validate = json_path.read_text(encoding="utf-8")
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 2)
        self.assertFalse(res["ok"])
        by_id = {r["ruleId"]: r for r in res["results"]}
        self.assertEqual(len(by_id["rule-static-flag"]["violations"]), 5)
        self.assertEqual(len(by_id["rule-cmd-block"]["violations"]), 1)
        self.assertEqual(json_path.read_text(encoding="utf-8"), before_validate)

        # With --no-exec, command rule is skipped -> only flag violations remain -> exit code 0.
        code, dry = run_cli("validate", "--root", str(self.repo), "--no-exec", cwd=self.repo)
        self.assertEqual(code, 0)
        dry_by_id = {r["ruleId"]: r for r in dry["results"]}
        self.assertTrue(dry_by_id["rule-cmd-block"]["skipped"])
        self.assertEqual(dry_by_id["rule-cmd-block"]["violations"], [])
        self.assertEqual(json_path.read_text(encoding="utf-8"), before_validate)

        # With --record-stats, preventionCount is persisted across runs.
        code, rec_full = run_cli("validate", "--root", str(self.repo), "--record-stats", cwd=self.repo)
        self.assertEqual(code, 2)
        self.assertFalse(rec_full["ok"])
        code, rec_dry = run_cli("validate", "--root", str(self.repo), "--no-exec", "--record-stats", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(rec_dry["ok"])

        code, st = run_cli("status", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(st["rules"], 2)
        data = json.loads(json_path.read_text(encoding="utf-8"))
        counts = {r["id"]: r["preventionCount"] for r in data["rules"]}
        self.assertEqual(counts["rule-static-flag"], 2)
        self.assertEqual(counts["rule-cmd-block"], 1)

    def test_validate_command_timeout_is_reported_not_crashed(self) -> None:
        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "timeout-rule.json"
        rule_path.write_text(json.dumps({
            "id": "rule-timeout",
            "name": "Slow command",
            "description": "Triggers timeout",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "command",
                    "command": f'"{sys.executable}" -c "import time; time.sleep(3)"',
                    "timeoutSec": 1,
                    "violationMessage": "Command timed out",
                }
            ],
        }), encoding="utf-8")
        run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(res["results"][0]["violations"]), 1)
        self.assertIn("timed out", res["results"][0]["violations"][0].lower())

    def test_status_reports_zero_prevention_rules(self) -> None:
        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "zero-rule.json"
        rule_path.write_text(json.dumps({
            "id": "rule-unused",
            "name": "Unused rule",
            "description": "Never fires",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {"type": "file_regex", "filePattern": "*.txt", "pattern": "NEVER", "violationMessage": "never"}
            ],
        }), encoding="utf-8")
        run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        code, st = run_cli("status", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual([r["id"] for r in st["zeroPreventionRules"]], ["rule-unused"])

    def test_globstar_file_context_and_cross_ref_regex_mode(self) -> None:
        run_cli(
            "record",
            "--stage", "build",
            "--code", "TS2307",
            "--pattern", "missing",
            "--file-context", "src/**/*.ts",
            "--cause", "bad import",
            "--fix", "fix import",
            cwd=self.repo,
        )
        code, matched = run_cli(
            "match",
            "--stage", "build",
            "--code", "TS2307",
            "--message", "missing module",
            "--file", "src/App.ts",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(matched["matches"]), 1)

        (self.repo / "src").mkdir()
        (self.repo / "src/use.ts").write_text("emit('evt.a+b');\nemit('evt.unreg');\n", encoding="utf-8")
        (self.repo / "src/reg.ts").write_text("on('evt.a+b', fn);\n", encoding="utf-8")
        rule_path = self.repo / "regex-cross.json"
        rule_path.write_text(json.dumps({
            "id": "rule-event-reg",
            "name": "Event registration",
            "description": "Every emitted event must be registered",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "cross_ref",
                    "sourcePattern": "src/use.ts",
                    "sourceRegex": r"emit\('([^']+)'\)",
                    "targetPath": "src/reg.ts",
                    "targetMode": "regex",
                    "targetPattern": r"on\('{key}'\s*,",
                    "violationMessage": "Unregistered event",
                }
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(res["results"][0]["violations"]), 1)
        self.assertIn("evt.unreg", res["results"][0]["violations"][0])

    def test_dotfiles_preserved_and_root_escape_rejected(self) -> None:
        (self.repo / ".github/workflows").mkdir(parents=True)
        (self.repo / ".github/workflows/ci.yml").write_text("name: CI\n# TODO: Replace\n", encoding="utf-8")
        (self.repo / ".eslintrc.json").write_text(json.dumps({"root": True}), encoding="utf-8")

        run_cli(
            "record",
            "--stage", "build",
            "--code", "CI_ERR",
            "--pattern", "bad workflow",
            "--file-context", ".github/workflows/*.yml",
            "--cause", "Broken workflow",
            "--fix", "Fix workflow",
            cwd=self.repo,
        )
        # Match by code only (no --message) and dotfile path.
        code, matched = run_cli(
            "match",
            "--code", "CI_ERR",
            "--file", ".github/workflows/ci.yml",
            cwd=self.repo,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(matched["matches"]), 1)

        dot_rule = self.repo / "dot-rule.json"
        dot_rule.write_text(json.dumps({
            "id": "rule-dotfiles",
            "name": "Dotfile | check",
            "description": "Verify dotdirs and dotfiles work",
            "preconditions": ["has .github"],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "file_regex",
                    "filePattern": ".github/workflows/*.yml",
                    "pattern": r"TODO:\s*Replace",
                    "violationMessage": "Workflow placeholder",
                },
                {
                    "type": "json_keys",
                    "filePath": ".eslintrc.json",
                    "requiredKeys": ["root"],
                    "violationMessage": "Missing eslint root",
                },
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(dot_rule), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        # Pipe in rule name must be escaped in rendered markdown.
        md = (self.repo / "docs/project/debug-protocol.md").read_text(encoding="utf-8")
        self.assertIn(r"Dotfile \| check", md)

        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(res["results"][0]["violations"]), 1)
        self.assertIn(".github/workflows/ci.yml", res["results"][0]["violations"][0])

        # Root escape attempts via .. and absolute path must fail at promote time,
        # and runtime guards still catch hand-edited JSON as check errors.
        escape_checks = [
            {
                "type": "json_keys",
                "filePath": "../outside.json",
                "requiredKeys": ["a"],
                "violationMessage": "Escape relative",
            },
            {
                "type": "file_regex",
                "filePattern": "a/../../outside/*.txt",
                "pattern": "secret",
                "violationMessage": "Escape glob",
            },
            {
                "type": "json_keys",
                "filePath": str(self.repo.resolve()),
                "requiredKeys": ["a"],
                "violationMessage": "Escape absolute",
            },
        ]
        escape_rule_payload = {
            "id": "rule-escape",
            "name": "Escape check",
            "description": "Attempts outside root",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": escape_checks,
        }
        escape_rule = self.repo / "escape-rule.json"
        escape_rule.write_text(json.dumps(escape_rule_payload), encoding="utf-8")
        code, prom_esc = run_cli("promote", "--file", str(escape_rule), cwd=self.repo)
        self.assertNotEqual(code, 0)
        self.assertFalse(prom_esc["ok"])

        json_path = self.repo / "docs/project/debug-protocol.json"
        proto_data = json.loads(json_path.read_text(encoding="utf-8"))
        proto_data["rules"].append(escape_rule_payload)
        json_path.write_text(json.dumps(proto_data, indent=2), encoding="utf-8")

        code, esc_res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        by_id = {r["ruleId"]: r for r in esc_res["results"]}
        self.assertEqual(len(by_id["rule-escape"]["violations"]), 3)
        for msg in by_id["rule-escape"]["violations"]:
            self.assertIn("check error", msg)

    def test_command_pass_cwd_nonzero_exit_and_fractional_timeout(self) -> None:
        sub = self.repo / "sub"
        sub.mkdir()
        (sub / "marker.txt").write_text("ok", encoding="utf-8")
        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "cmd-pass.json"
        rule_path.write_text(json.dumps({
            "id": "rule-cmd-pass",
            "name": "Command passing checks",
            "description": "Validates fractional timeout, cwd and expectExit",
            "preconditions": [],
            "action": "block",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "command",
                    "command": f'"{sys.executable}" -c "import pathlib, sys; sys.exit(0 if pathlib.Path(\'marker.txt\').is_file() else 1)"',
                    "cwd": "sub",
                    "timeoutSec": 0.5,
                    "expectExit": 0,
                    "violationMessage": "Marker missing in sub",
                },
                {
                    "type": "command",
                    "command": f'"{sys.executable}" -c "import sys; sys.exit(2)"',
                    "timeoutSec": 5,
                    "expectExit": 2,
                    "violationMessage": "Expected exit 2",
                },
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0, res)
        self.assertTrue(res["ok"])
        self.assertTrue(res["results"][0]["passed"])

    def test_candidates_aggregates_case_insensitive_and_skips_proactive(self) -> None:
        run_cli("record", "--stage", "build", "--code", "TS2307", "--pattern", "pat A", "--cause", "c1", "--fix", "f1", cwd=self.repo)
        run_cli("record", "--stage", "build", "--code", "ts2307", "--pattern", "pat B", "--cause", "c2", "--fix", "f2", cwd=self.repo)
        run_cli("record", "--stage", "build", "--code", "TS2307", "--pattern", "pat B", "--cause", "c2", "--fix", "f2", cwd=self.repo)
        # Proactive entry should not be counted in candidates even with 3 hits.
        for _ in range(3):
            run_cli(
                "record", "--kind", "proactive", "--stage", "build",
                "--code", "PROACTIVE_ONLY", "--pattern", "x", "--cause", "c", "--fix", "f",
                cwd=self.repo,
            )
        code, cand = run_cli("candidates", "--threshold", "3", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(cand["candidates"]), 1)
        self.assertEqual(cand["candidates"][0]["errorCode"], "TS2307")
        self.assertEqual(cand["candidates"][0]["totalOccurrences"], 3)

    def test_cross_ref_alternating_capture_groups_and_promote_validation_errors(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "src/a.ts").write_text("foo('k1');\nbar(\"k2\");\nbar(\"k3\");\n", encoding="utf-8")
        (self.repo / "src/defs.ts").write_text("k1 k2\n", encoding="utf-8")
        run_cli("init", cwd=self.repo)

        alt_rule = self.repo / "alt.json"
        alt_rule.write_text(json.dumps({
            "id": "rule-alt",
            "name": "Alternating groups",
            "description": "Second branch capture group",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "cross_ref",
                    "sourcePattern": "src/a.ts",
                    "sourceRegex": r"foo\('([^']+)'\)|bar\(\"([^\"]+)\"\)",
                    "targetPath": "src/defs.ts",
                    "targetMode": "text",
                    "violationMessage": "Missing key",
                }
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(alt_rule), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(len(res["results"][0]["violations"]), 1)
        self.assertIn("k3", res["results"][0]["violations"][0])

        # Reject duplicate id, bad id, bad timeoutSec, bad expectExit, non-list preconditions.
        bad_payloads = [
            {"id": "rule-alt", "name": "dup", "checks": [{"type": "file_regex", "filePattern": "*.ts", "pattern": "x", "violationMessage": "m"}]},
            {"id": "BAD ID!", "name": "bad", "checks": [{"type": "file_regex", "filePattern": "*.ts", "pattern": "x", "violationMessage": "m"}]},
            {"id": "r-bad-to", "name": "bad", "checks": [{"type": "command", "command": "echo 1", "timeoutSec": -1, "violationMessage": "m"}]},
            {"id": "r-bad-ex", "name": "bad", "checks": [{"type": "command", "command": "echo 1", "expectExit": True, "violationMessage": "m"}]},
            {"id": "r-bad-pre", "name": "bad", "preconditions": "not-a-list", "checks": [{"type": "file_regex", "filePattern": "*.ts", "pattern": "x", "violationMessage": "m"}]},
        ]
        for idx, payload in enumerate(bad_payloads):
            p = self.repo / f"bad-{idx}.json"
            p.write_text(json.dumps(payload), encoding="utf-8")
            code, err = run_cli("promote", "--file", str(p), cwd=self.repo)
            self.assertNotEqual(code, 0, payload)
            self.assertFalse(err["ok"])

    def test_utf8_bom_json_supported_for_promote_and_json_keys(self) -> None:
        (self.repo / "bom-config.json").write_text(json.dumps({"app": {"name": "bom"}}), encoding="utf-8-sig")
        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "bom-rule.json"
        rule_path.write_text(json.dumps({
            "id": "rule-bom",
            "name": "BOM rule",
            "description": "Reads UTF-8 BOM files cleanly",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {"type": "json_keys", "filePath": "bom-config.json", "requiredKeys": ["app.name"], "violationMessage": "missing"}
            ],
        }), encoding="utf-8-sig")
        code, prom = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0, res)
        self.assertTrue(res["results"][0]["passed"])

    def test_validate_read_only_by_default_and_record_stats(self) -> None:
        # Validate without init does not create docs/project or lock files.
        code, empty_res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(empty_res["ok"])
        self.assertFalse((self.repo / "docs/project").exists())

        (self.repo / "a.txt").write_text("BAD\n", encoding="utf-8")
        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "ro-rule.json"
        rule_path.write_text(json.dumps({
            "id": "rule-ro",
            "name": "Read-only check",
            "description": "Triggers on BAD",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {"type": "file_regex", "filePattern": "*.txt", "pattern": "BAD", "violationMessage": "bad text"}
            ],
        }), encoding="utf-8")
        run_cli("promote", "--file", str(rule_path), cwd=self.repo)

        json_path = self.repo / "docs/project/debug-protocol.json"
        md_path = self.repo / "docs/project/debug-protocol.md"
        before_json = json_path.read_text(encoding="utf-8")
        before_md = md_path.read_text(encoding="utf-8")

        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(res["failedRules"], 1)
        self.assertEqual(json_path.read_text(encoding="utf-8"), before_json)
        self.assertEqual(md_path.read_text(encoding="utf-8"), before_md)

        code, rec = run_cli("validate", "--root", str(self.repo), "--record-stats", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(rec["failedRules"], 1)
        after_data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(after_data["rules"][0]["preventionCount"], 1)
        self.assertIsNotNone(after_data["rules"][0]["lastTriggeredAt"])
        self.assertNotEqual(md_path.read_text(encoding="utf-8"), before_md)

    def test_remove_rule_remove_entry_and_set_action(self) -> None:
        _, r1 = run_cli(
            "record", "--stage", "build", "--code", "E1", "--pattern", "err1",
            "--cause", "c1", "--fix", "f1", cwd=self.repo,
        )
        _, r2 = run_cli(
            "record", "--stage", "build", "--code", "E2", "--pattern", "err2",
            "--cause", "c2", "--fix", "f2", cwd=self.repo,
        )
        e1_id = r1["entry"]["id"]
        e2_id = r2["entry"]["id"]

        rule_path = self.repo / "r-manage.json"
        rule_path.write_text(json.dumps({
            "id": "rule-manage",
            "name": "Managed rule",
            "description": "Tests set-action, remove-entry, remove-rule",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [e1_id, e2_id],
            "checks": [
                {"type": "file_regex", "filePattern": "*.txt", "pattern": "BAD", "violationMessage": "bad"}
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        self.assertEqual(code, 0, prom)

        json_path = self.repo / "docs/project/debug-protocol.json"
        md_path = self.repo / "docs/project/debug-protocol.md"
        v_before = json.loads(json_path.read_text(encoding="utf-8"))["version"]

        # set-action updates action, updatedAt, version, and markdown.
        code, sa = run_cli("set-action", "--id", "rule-manage", "--action", "block", cwd=self.repo)
        self.assertEqual(code, 0, sa)
        self.assertEqual(sa["rule"]["action"], "block")
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], v_before + 1)
        self.assertEqual(data["rules"][0]["action"], "block")
        self.assertIn("`block`", md_path.read_text(encoding="utf-8"))

        # Missing rule id fails cleanly on set-action and remove-rule.
        code, sa_err = run_cli("set-action", "--id", "missing-rule", "--action", "flag", cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertFalse(sa_err["ok"])
        code, rr_err = run_cli("remove-rule", "--id", "missing-rule", cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertFalse(rr_err["ok"])

        # remove-entry removes entry and prunes its ID from derivedFrom.
        code, re_res = run_cli("remove-entry", "--id", e1_id, cwd=self.repo)
        self.assertEqual(code, 0, re_res)
        self.assertEqual(re_res["prunedFromRules"], ["rule-manage"])
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], v_before + 2)
        self.assertEqual([e["id"] for e in data["entries"]], [e2_id])
        self.assertEqual(data["rules"][0]["derivedFrom"], [e2_id])
        self.assertNotIn("`E1`", md_path.read_text(encoding="utf-8"))

        code, re_err = run_cli("remove-entry", "--id", "missing-entry", cwd=self.repo)
        self.assertEqual(code, 1)
        self.assertFalse(re_err["ok"])

        # remove-rule removes rule, bumps version, re-renders markdown.
        code, rr_res = run_cli("remove-rule", "--id", "rule-manage", cwd=self.repo)
        self.assertEqual(code, 0, rr_res)
        data = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], v_before + 3)
        self.assertEqual(data["rules"], [])
        self.assertNotIn("rule-manage", md_path.read_text(encoding="utf-8"))

    def test_glob_excludes_vendor_and_build_dirs_unless_explicit(self) -> None:
        for rel in (
            "src/app.ts",
            "node_modules/pkg/index.ts",
            ".venv/lib/mod.ts",
            "dist/bundle.ts",
            "build/out.ts",
            "__pycache__/cache.ts",
            ".git/hooks/pre.ts",
            "target/gen.ts",
            ".github/workflows/check.ts",
        ):
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("// TODO: Replace\n", encoding="utf-8")

        run_cli("init", cwd=self.repo)
        rule_path = self.repo / "glob-excl.json"
        rule_path.write_text(json.dumps({
            "id": "rule-glob-excl",
            "name": "Glob exclusions",
            "description": "Skips vendor/build unless explicitly named",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "file_regex",
                    "filePattern": "**/*.ts",
                    "pattern": r"TODO:\s*Replace",
                    "violationMessage": "Generic glob hit",
                },
                {
                    "type": "file_regex",
                    "filePattern": "dist/*.ts",
                    "pattern": r"TODO:\s*Replace",
                    "violationMessage": "Explicit dist hit",
                },
                {
                    "type": "file_regex",
                    "filePattern": "dis*/*.ts",
                    "pattern": r"TODO:\s*Replace",
                    "allowEmpty": True,
                    "violationMessage": "Wildcard dist skipped",
                },
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(rule_path), cwd=self.repo)
        self.assertEqual(code, 0, prom)
        code, res = run_cli("validate", "--root", str(self.repo), cwd=self.repo)
        self.assertEqual(code, 0)
        violations = res["results"][0]["violations"]
        generic_hits = [v for v in violations if v.startswith("Generic glob hit")]
        explicit_hits = [v for v in violations if v.startswith("Explicit dist hit")]
        wildcard_hits = [v for v in violations if v.startswith("Wildcard dist skipped")]
        self.assertEqual(len(generic_hits), 2)
        self.assertTrue(any("src/app.ts" in v for v in generic_hits))
        self.assertTrue(any(".github/workflows/check.ts" in v for v in generic_hits))
        self.assertEqual(len(explicit_hits), 1)
        self.assertIn("dist/bundle.ts", explicit_hits[0])
        self.assertEqual(wildcard_hits, [])
        self.assertEqual(res["totalWarnings"], 0)

    def test_empty_glob_warnings_and_allow_empty(self) -> None:
        (self.repo / "target.txt").write_text("ok\n", encoding="utf-8")
        run_cli("init", cwd=self.repo)
        warn_rule = self.repo / "warn-rule.json"
        warn_rule.write_text(json.dumps({
            "id": "rule-empty-warn",
            "name": "Empty glob warning",
            "description": "Warns on empty globs unless allowEmpty is true",
            "preconditions": [],
            "action": "block",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "file_regex",
                    "filePattern": "nonexistent/*.ts",
                    "pattern": "BAD",
                    "violationMessage": "No ts files",
                },
                {
                    "type": "cross_ref",
                    "sourcePattern": "missing/*.ts",
                    "sourceRegex": r"key\('([^']+)'\)",
                    "targetPath": "target.txt",
                    "targetMode": "text",
                    "violationMessage": "No source files",
                },
                {
                    "type": "file_must_match",
                    "filePattern": "optional/*.ts",
                    "pattern": "export",
                    "allowEmpty": True,
                    "violationMessage": "Allowed empty",
                },
            ],
        }), encoding="utf-8")
        code, prom = run_cli("promote", "--file", str(warn_rule), cwd=self.repo)
        self.assertEqual(code, 0, prom)

        code, res = run_cli("validate", "--root", str(self.repo), "--record-stats", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(res["ok"])
        self.assertFalse(res["blocked"])
        self.assertEqual(res["totalWarnings"], 2)
        self.assertEqual(len(res["results"][0]["warnings"]), 2)
        self.assertTrue(res["results"][0]["passed"])
        data = json.loads((self.repo / "docs/project/debug-protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(data["rules"][0]["preventionCount"], 0)

        for bad_allow in ("yes", 1):
            bad_rule = self.repo / f"bad-allow-{bad_allow}.json"
            bad_rule.write_text(json.dumps({
                "id": f"r-allow-{bad_allow}",
                "name": "Bad allowEmpty",
                "checks": [
                    {
                        "type": "file_regex",
                        "filePattern": "*.ts",
                        "pattern": "x",
                        "allowEmpty": bad_allow,
                        "violationMessage": "m",
                    }
                ],
            }), encoding="utf-8")
            code, err = run_cli("promote", "--file", str(bad_rule), cwd=self.repo)
            self.assertEqual(code, 1)
            self.assertFalse(err["ok"])

    def test_promote_rejects_unsafe_paths_for_all_check_types(self) -> None:
        run_cli("init", cwd=self.repo)
        unsafe_checks = [
            {"type": "file_regex", "filePattern": "/etc/*.conf", "pattern": "x", "violationMessage": "m"},
            {"type": "file_must_match", "filePattern": "C:\\temp\\*.ts", "pattern": "x", "violationMessage": "m"},
            {
                "type": "cross_ref",
                "sourcePattern": "../src/*.ts",
                "sourceRegex": "x",
                "targetPath": "ok.txt",
                "targetMode": "text",
                "violationMessage": "m",
            },
            {
                "type": "cross_ref",
                "sourcePattern": "src/*.ts",
                "sourceRegex": "x",
                "targetPath": "/abs/target.txt",
                "targetMode": "text",
                "violationMessage": "m",
            },
            {"type": "json_keys", "filePath": "../secret.json", "requiredKeys": ["a"], "violationMessage": "m"},
            {"type": "command", "command": "echo 1", "cwd": "../outside", "violationMessage": "m"},
        ]
        for idx, check in enumerate(unsafe_checks):
            p = self.repo / f"unsafe-{idx}.json"
            p.write_text(json.dumps({
                "id": f"rule-unsafe-{idx}",
                "name": "Unsafe",
                "checks": [check],
            }), encoding="utf-8")
            code, err = run_cli("promote", "--file", str(p), cwd=self.repo)
            self.assertEqual(code, 1, f"expected promote failure for {check}")
            self.assertFalse(err["ok"])

    def test_mixed_rule_no_exec_skipped_semantics(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "src/ok.ts").write_text("export const x = 1;\n", encoding="utf-8")
        run_cli("init", cwd=self.repo)
        mixed_rule = self.repo / "mixed.json"
        mixed_rule.write_text(json.dumps({
            "id": "rule-mixed",
            "name": "Mixed static and command",
            "description": "Mixed rule under --no-exec",
            "preconditions": [],
            "action": "block",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "file_regex",
                    "filePattern": "src/*.ts",
                    "pattern": "FORBIDDEN",
                    "violationMessage": "Forbidden token",
                },
                {
                    "type": "command",
                    "command": f'"{sys.executable}" -c "import sys; sys.exit(1)"',
                    "violationMessage": "Failing cmd",
                },
            ],
        }), encoding="utf-8")
        run_cli("promote", "--file", str(mixed_rule), cwd=self.repo)

        code, res = run_cli("validate", "--root", str(self.repo), "--no-exec", cwd=self.repo)
        self.assertEqual(code, 0)
        r = res["results"][0]
        self.assertTrue(r["passed"])
        self.assertFalse(r["skipped"])
        self.assertEqual(r["executedChecks"], 1)
        self.assertEqual(r["skippedChecks"], 1)

    def test_direct_cmd_validate_with_relative_root(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "src/use.ts").write_text("key('a');\n// BAD\n", encoding="utf-8")
        (self.repo / "src/defs.txt").write_text("a\n", encoding="utf-8")
        proto_dir = self.repo / "docs/project"
        proto = load_protocol()
        proto.cmd_init(proto_dir)
        rule_path = self.repo / "rel-rule.json"
        rule_path.write_text(json.dumps({
            "id": "rule-rel",
            "name": "Relative root test",
            "description": "Works with Path('.')",
            "preconditions": [],
            "action": "flag",
            "derivedFrom": [],
            "checks": [
                {
                    "type": "file_regex",
                    "filePattern": "src/*.ts",
                    "pattern": "BAD",
                    "violationMessage": "Bad line",
                },
                {
                    "type": "cross_ref",
                    "sourcePattern": "src/*.ts",
                    "sourceRegex": r"key\('([^']+)'\)",
                    "targetPath": "src/defs.txt",
                    "targetMode": "text",
                    "violationMessage": "Missing key",
                },
            ],
        }), encoding="utf-8")
        proto.cmd_promote(proto_dir, rule_path)

        prev_cwd = Path.cwd()
        os.chdir(self.repo)
        try:
            code, payload = proto.cmd_validate(Path("docs/project"), Path("."))
        finally:
            os.chdir(prev_cwd)
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["results"][0]["violations"]), 1)
        self.assertIn("src/use.ts", payload["results"][0]["violations"][0])

    def test_concurrent_record_calls_preserve_exact_count(self) -> None:
        run_cli("init", cwd=self.repo)
        workers = 8

        def worker(_idx: int) -> tuple[int, dict]:
            return run_cli(
                "record",
                "--stage", "build",
                "--code", "CONC_ERR",
                "--pattern", "concurrent failure",
                "--cause", "race condition",
                "--fix", "use file lock",
                cwd=self.repo,
            )

        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(worker, range(workers)))

        for code, res in outcomes:
            self.assertEqual(code, 0, res)
            self.assertTrue(res["ok"])

        data = json.loads((self.repo / "docs/project/debug-protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["entries"]), 1)
        self.assertEqual(data["entries"][0]["occurrences"], workers)

    def test_mutating_commands_on_uninitialized_dir_do_not_create_lock_or_dir(self) -> None:
        missing_dir = self.repo / "uninit/protocol"
        for argv in (
            ("remove-rule", "--id", "r1", "--dir", str(missing_dir)),
            ("remove-entry", "--id", "e1", "--dir", str(missing_dir)),
            ("set-action", "--id", "r1", "--action", "block", "--dir", str(missing_dir)),
        ):
            code, err = run_cli(*argv, cwd=self.repo)
            self.assertNotEqual(code, 0)
            self.assertFalse(err["ok"])
            self.assertFalse(missing_dir.exists())

        code, res = run_cli("validate", "--dir", str(missing_dir), "--root", str(self.repo), "--record-stats", cwd=self.repo)
        self.assertEqual(code, 0, res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["totalRules"], 0)
        self.assertFalse(missing_dir.exists())


if __name__ == "__main__":
    unittest.main()
