"""Exercise Codex hook upgrade checks without touching the real user profile."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugins/wukong'
SCRIPT = PLUGIN / 'skills/wukong-init/scripts/codex_hooks.py'
RELATIVE = 'skills/prompt-sharpen/scripts/improve_hook.py'


class CodexHooksTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.target = self.home / '.codex/hooks.json'
        self.target.parent.mkdir()

    def run_cli(self, *args):
        env = dict(os.environ)
        env.pop('CODEX_HOME', None)
        result = subprocess.run([sys.executable, str(SCRIPT), '--home', str(self.home), *args],
                                env=env, capture_output=True, timeout=15)
        self.assertTrue(result.stdout, result.stderr.decode(errors='replace'))
        return result.returncode, json.loads(result.stdout)

    def fixture(self, name='s-atlas'):
        path = str(self.home / 'repo/plugins' / name / RELATIVE)
        return {'hooks': {'UserPromptSubmit': [{'matcher': '', 'hooks': [
            {'type': 'command', 'command': f'python3 "{path}" || python "{path}"',
             'commandWindows': f'python "{path}" || python3 "{path}"', 'timeout': 5}]}],
            'Stop': [{'hooks': [{'type': 'command', 'command': 'third-party stop'}]}]},
            'user-setting': {'keep': True}}

    def test_legacy_hook_is_detected_without_writing_then_migrated_idempotently(self):
        original = b'\xef\xbb\xbf' + json.dumps(self.fixture(), ensure_ascii=False, indent=2).replace('\n', '\r\n').encode()
        self.target.write_bytes(original)
        code, checked = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(checked['status'], 'outdated')
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(self.target.with_name('hooks.json.wukong.bak').exists())
        code, applied = self.run_cli('--apply')
        self.assertEqual(code, 0)
        self.assertTrue(applied['changed'])
        migrated = json.loads(self.target.read_text(encoding='utf-8-sig'))
        hook = migrated['hooks']['UserPromptSubmit'][0]['hooks'][0]
        shim = (self.home / '.codex/wukong-hooks/improve_hook.py').as_posix()
        self.assertEqual(hook['command'], f'python3 "{shim}" || python "{shim}"')
        self.assertTrue((self.home / '.codex/wukong-hooks/improve_hook.py').is_file())
        self.assertEqual(migrated['hooks']['Stop'], self.fixture()['hooks']['Stop'])
        self.assertTrue(migrated['user-setting']['keep'])
        self.assertEqual(self.target.with_name('hooks.json.wukong.bak').read_bytes(), original)
        self.assertTrue(self.target.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertNotIn(b'\n', self.target.read_bytes().replace(b'\r\n', b''))
        before = self.target.read_bytes()
        self.assertFalse(self.run_cli('--apply')[1]['changed'])
        self.assertEqual(self.target.read_bytes(), before)

    def test_other_legacy_name_and_windows_separators_are_migrated(self):
        value = self.fixture('s-wukong')
        hook = value['hooks']['UserPromptSubmit'][0]['hooks'][0]
        hook['commandWindows'] = hook['commandWindows'].replace('/', '\\')
        self.target.write_text(json.dumps(value), encoding='utf8')
        self.assertEqual(self.run_cli('--apply')[0], 0)
        self.assertNotIn('s-wukong', self.target.read_text(encoding='utf8'))

    def test_missing_hooks_are_reported_but_not_installed(self):
        code, result = self.run_cli('--apply')
        self.assertEqual(code, 2)
        self.assertEqual(result['status'], 'missing')
        self.assertFalse(self.target.exists())

    def test_custom_commands_and_third_party_hooks_are_not_rewritten(self):
        value = self.fixture()
        hook = value['hooks']['UserPromptSubmit'][0]['hooks'][0]
        hook['command'] = 'echo ' + hook['command']
        hook.pop('commandWindows')
        self.target.write_text(json.dumps(value), encoding='utf8')
        before = self.target.read_bytes()
        code, result = self.run_cli('--apply')
        self.assertEqual(code, 2)
        self.assertEqual(result['status'], 'manual_review')
        self.assertEqual(self.target.read_bytes(), before)

    def test_malformed_json_and_symlink_do_not_overwrite(self):
        self.target.write_bytes(b'{broken')
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(self.target.read_bytes(), b'{broken')
        self.target.unlink()
        other = self.home / 'real.json'
        other.write_text(json.dumps(self.fixture()), encoding='utf8')
        try:
            self.target.symlink_to(other)
        except OSError:
            self.skipTest('Symlink creation unavailable')
        before = other.read_bytes()
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(other.read_bytes(), before)

    def test_custom_codex_home_is_respected(self):
        custom = self.home / 'custom-codex'
        custom.mkdir()
        target = custom / 'hooks.json'
        target.write_text(json.dumps(self.fixture()), encoding='utf8')
        result = self.run_cli('--codex-home', str(custom), '--apply')
        self.assertEqual(result[0], 0)
        self.assertEqual(Path(result[1]['target']), target)
        self.assertFalse(self.target.exists())

    def test_global_upgrade_check_reports_hooks_without_migrating_them(self):
        self.target.write_text(json.dumps(self.fixture()), encoding='utf8')
        before = self.target.read_bytes()
        result = subprocess.run([sys.executable, str(SCRIPT.with_name('global_instructions.py')),
                                 '--host', 'codex', '--home', str(self.home), '--codex-home',
                                 str(self.target.parent), '--apply'], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(value['status'], 'configured')
        self.assertEqual(value['hooks']['status'], 'outdated')
        self.assertEqual(self.target.read_bytes(), before)

    def test_duplicate_json_keys_are_rejected_without_writing(self):
        before = b'{"hooks":{},"hooks":{}}'
        self.target.write_bytes(before)
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(self.target.read_bytes(), before)

    def test_old_cache_version_is_migrated_but_trust_state_is_not_changed(self):
        value = self.fixture('wukong/1.0.16')
        self.target.write_text(json.dumps(value), encoding='utf8')
        trust = self.target.parent / 'config.toml'
        trust.write_bytes(b'[hooks.state]\ntrusted_hash="keep-existing-approval"\n')
        before = trust.read_bytes()
        self.assertEqual(self.run_cli('--apply')[0], 0)
        self.assertNotIn('1.0.16', self.target.read_text(encoding='utf8'))
        self.assertEqual(trust.read_bytes(), before)

    def test_unquoted_old_script_requires_manual_review(self):
        for name in ('s-atlas', 'wukong/1.0.42'):
            value = self.fixture(name)
            hook = value['hooks']['UserPromptSubmit'][0]['hooks'][0]
            hook['command'] = hook['command'].replace('"', '')
            self.target.write_text(json.dumps(value), encoding='utf8')
            before = self.target.read_bytes()
            self.assertEqual(self.run_cli('--apply')[1]['status'], 'manual_review', name)
            self.assertEqual(self.target.read_bytes(), before, name)

    def _load_codex_hooks_module(self):
        import importlib.util
        script_dir = str(SCRIPT.parent)
        sys.path.insert(0, script_dir)
        try:
            spec = importlib.util.spec_from_file_location('codex_hooks_mod', SCRIPT)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        finally:
            if script_dir in sys.path:
                sys.path.remove(script_dir)

    def test_stable_shim_resolves_highest_semver_cache_and_exits_quietly_when_uninstalled(self):
        mod = self._load_codex_hooks_module()

        codex_dir = self.home / '.codex'
        shim_dir = codex_dir / 'wukong-hooks'
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim = shim_dir / 'improve_hook.py'

        # Only exact SemVer dirs under plugins/cache/s-skills/wukong omit fallback.
        cache_plugin = codex_dir / 'plugins/cache/s-skills/wukong/1.0.9'
        non_semver_cache = codex_dir / 'plugins/cache/s-skills/wukong/dev-sha'
        other_market_cache = codex_dir / 'plugins/cache/other-market/wukong/1.0.9'
        self.assertEqual(mod.fallback_plugin_for(codex_dir, cache_plugin), '')
        self.assertEqual(mod.fallback_plugin_for(codex_dir, non_semver_cache), non_semver_cache.resolve().as_posix())
        self.assertEqual(mod.fallback_plugin_for(codex_dir, other_market_cache), other_market_cache.resolve().as_posix())

        # Create a stale fallback plugin outside cache: cache must take precedence over fallback.
        fallback_root = self.home / 'old-checkout'
        fallback_target = fallback_root / RELATIVE
        fallback_target.parent.mkdir(parents=True, exist_ok=True)
        fallback_target.write_text('print(\'{"ver": "fallback"}\')\n', encoding='utf-8')
        shim.write_text(mod.render_shim(RELATIVE, fallback_root.resolve().as_posix()), encoding='utf-8')

        # Create 1.0.9, 1.0.10, an empty higher 1.0.11 dir, and non-semver dirs.
        for ver in ('1.0.9', '1.0.10'):
            target = codex_dir / 'plugins/cache/s-skills/wukong' / ver / RELATIVE
            target.parent.mkdir(parents=True, exist_ok=True)
            real_journal = codex_dir / 'plugins/cache/s-skills/wukong' / ver / 'hooks/journal.py'
            real_journal.parent.mkdir(parents=True, exist_ok=True)
            real_journal.write_text('ORIGIN = "real-plugin"\n', encoding='utf-8')
            target.write_text(
                f'import json, sys\n'
                f'from pathlib import Path\n'
                f'sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "hooks"))\n'
                f'import journal\n'
                f'data = json.loads(sys.stdin.buffer.read().decode("utf-8"))\n'
                f'print(json.dumps({{"ver": "{ver}", "prompt": data.get("prompt"), "argv0": sys.argv[0], '
                f'"journal": journal.ORIGIN, "has_shim_dir": {json.dumps(str(shim_dir.resolve()))} in sys.path}}))\n',
                encoding='utf-8',
            )
        (codex_dir / 'plugins/cache/s-skills/wukong/1.0.11').mkdir(parents=True, exist_ok=True)
        (codex_dir / 'plugins/cache/s-skills/wukong/1.0.12-beta').mkdir(parents=True, exist_ok=True)
        (codex_dir / 'plugins/cache/s-skills/wukong/tmp').mkdir(parents=True, exist_ok=True)
        # Decoy journal.py in wukong-hooks must never be imported or left on sys.path.
        (shim_dir / 'journal.py').write_text('raise RuntimeError("must not shadow")\n', encoding='utf-8')

        payload = json.dumps({'hook_event_name': 'UserPromptSubmit', 'prompt': '把登录页改一下'}).encode('utf-8')
        res = subprocess.run([sys.executable, str(shim)], input=payload, capture_output=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors='replace'))
        out = json.loads(res.stdout.decode('utf-8'))
        self.assertEqual(out['ver'], '1.0.10')
        self.assertEqual(out['prompt'], '把登录页改一下')
        self.assertEqual(out['journal'], 'real-plugin')
        self.assertFalse(out['has_shim_dir'])
        self.assertIn('1.0.10', out['argv0'])

        # Remove cache: falls back to FALLBACK_PLUGIN.
        import shutil
        shutil.rmtree(codex_dir / 'plugins')
        res_fallback = subprocess.run([sys.executable, str(shim)], input=payload, capture_output=True, timeout=15)
        self.assertEqual(res_fallback.returncode, 0)
        self.assertEqual(json.loads(res_fallback.stdout.decode('utf-8'))['ver'], 'fallback')

        # Remove fallback too (plugin completely uninstalled): shim exits 0 silently.
        shutil.rmtree(fallback_root)
        res_empty = subprocess.run([sys.executable, str(shim)], input=payload, capture_output=True, timeout=15)
        self.assertEqual((res_empty.returncode, res_empty.stdout, res_empty.stderr), (0, b'', b''))

    def test_migrated_shims_run_real_improve_hook_and_git_guard_end_to_end(self):
        value = self.fixture('wukong/1.0.42')
        guard_path = str(self.home / 'repo/plugins/wukong/1.0.42/hooks/git_guard.py')
        value['hooks']['PreToolUse'] = [{'matcher': 'Bash', 'hooks': [
            {'type': 'command', 'command': f'python3 "{guard_path}" || python "{guard_path}"', 'timeout': 5}
        ]}]
        self.target.write_text(json.dumps(value), encoding='utf-8')
        code, applied = self.run_cli('--apply')
        self.assertEqual(code, 0)
        self.assertTrue(applied['approval_required'])

        shim_improve = self.home / '.codex/wukong-hooks/improve_hook.py'
        env = dict(os.environ, WUKONG_HOME=str(self.home / '.wukong'), WUKONG_JOURNAL='0', WUKONG_HOOK_LOG='0')
        payload = json.dumps({'hook_event_name': 'UserPromptSubmit', 'prompt': '把登录页改一下'}).encode('utf-8')
        res = subprocess.run([sys.executable, str(shim_improve)], input=payload, capture_output=True, timeout=15, env=env)
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors='replace'))
        parsed = json.loads(res.stdout.decode('utf-8'))
        self.assertIn('wukong:prompt-sharpen', parsed['hookSpecificOutput']['additionalContext'])

        shim_guard = self.home / '.codex/wukong-hooks/git_guard.py'
        guard_payload = json.dumps({
            'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
            'tool_input': {'command': 'git push --force origin main'},
        }).encode('utf-8')
        res_guard = subprocess.run([sys.executable, str(shim_guard)], input=guard_payload, capture_output=True, timeout=15, env=env)
        self.assertEqual(res_guard.returncode, 0, res_guard.stderr.decode(errors='replace'))
        parsed_guard = json.loads(res_guard.stdout.decode('utf-8'))
        self.assertEqual(parsed_guard['hookSpecificOutput']['permissionDecision'], 'ask')

    def test_shim_only_repair_and_corrupt_shim_do_not_touch_hooks_json_or_require_approval(self):
        self.target.write_text(json.dumps(self.fixture('wukong/1.0.42')), encoding='utf-8')
        self.assertEqual(self.run_cli('--apply')[0], 0)
        bak = self.target.with_name('hooks.json.wukong.bak')
        bak.unlink()
        before_hooks = self.target.read_bytes()

        # Corrupt shim with non-UTF-8 bytes: inspect marks outdated, --apply repairs shim without rewriting hooks.json.
        shim = self.home / '.codex/wukong-hooks/improve_hook.py'
        shim.write_bytes(b'\xff\xfeinvalid-binary')
        code, preview = self.run_cli()
        self.assertEqual(code, 2)
        self.assertEqual(preview['status'], 'outdated')
        self.assertEqual(preview['changes'], [])
        self.assertEqual(len(preview['shim_changes']), 1)

        code, repaired = self.run_cli('--apply')
        self.assertEqual(code, 0)
        self.assertTrue(repaired['changed'])
        self.assertFalse(repaired['approval_required'])
        self.assertEqual(self.target.read_bytes(), before_hooks)
        self.assertFalse(bak.exists())

    def test_relocated_codex_home_spaces_and_relative_path_are_normalized(self):
        spaced = self.home / 'my codex home'
        spaced.mkdir()
        target = spaced / 'hooks.json'
        old_shim = str(self.home / 'old-codex/wukong-hooks/improve_hook.py')
        target.write_text(json.dumps({'hooks': {'UserPromptSubmit': [{'matcher': '', 'hooks': [
            {'type': 'command', 'command': f'python3 "{old_shim}" || python "{old_shim}"', 'timeout': 5}
        ]}]}}), encoding='utf-8')
        env = dict(os.environ)
        env.pop('CODEX_HOME', None)
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), '--codex-home', 'my codex home', '--apply'],
            cwd=self.home, env=env, capture_output=True, timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors='replace'))
        migrated = json.loads(target.read_text(encoding='utf-8'))
        cmd = migrated['hooks']['UserPromptSubmit'][0]['hooks'][0]['command']
        expected = (spaced / 'wukong-hooks/improve_hook.py').as_posix()
        self.assertTrue(Path(expected).is_absolute())
        self.assertEqual(cmd, f'python3 "{expected}" || python "{expected}"')

    def test_cache_upgrade_keeps_shim_configured_without_edits(self):
        mod = self._load_codex_hooks_module()
        codex_dir = self.home / '.codex'
        shim_dir = codex_dir / 'wukong-hooks'
        shim_dir.mkdir(parents=True, exist_ok=True)
        shim_path = shim_dir / 'improve_hook.py'
        shim_path.write_text(mod.render_shim(RELATIVE, ''), encoding='utf-8')
        shim_str = shim_path.as_posix()
        value = {'hooks': {'UserPromptSubmit': [{'matcher': '', 'hooks': [
            {'type': 'command', 'command': f'python3 "{shim_str}" || python "{shim_str}"', 'timeout': 5}
        ]}]}}
        # Simulating upgrade from 1.0.45 -> 1.0.46 inside cache: both yield fallback '' and status configured.
        fb46 = mod.fallback_plugin_for(codex_dir, codex_dir / 'plugins/cache/s-skills/wukong/1.0.46')
        self.assertEqual(fb46, '')
        _, preview = mod.inspect_hooks(value, shim_dir=shim_dir, fallback_plugin=fb46)
        self.assertEqual(preview['status'], 'configured')
        self.assertEqual(preview['changes'], [])
        self.assertEqual(preview['shim_changes'], [])

    def test_shim_symlink_and_non_dir_collisions_are_rejected_without_writing(self):
        value = self.fixture('wukong/1.0.42')
        self.target.write_text(json.dumps(value), encoding='utf-8')
        shim_dir = self.home / '.codex/wukong-hooks'
        # File blocking shim_dir creation
        shim_dir.write_text('not-a-dir', encoding='utf-8')
        before = self.target.read_bytes()
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(self.target.read_bytes(), before)
        shim_dir.unlink()

        # Directory symlink
        outside = self.home / 'outside-dir'
        outside.mkdir()
        try:
            shim_dir.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest('Symlink creation unavailable')
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(list(outside.iterdir()), [])
        shim_dir.unlink()

        # Individual shim file symlink
        shim_dir.mkdir()
        outside_file = outside / 'victim.py'
        outside_file.write_text('keep', encoding='utf-8')
        (shim_dir / 'improve_hook.py').symlink_to(outside_file)
        self.assertEqual(self.run_cli('--apply')[0], 1)
        self.assertEqual(outside_file.read_text(encoding='utf-8'), 'keep')


if __name__ == '__main__':
    unittest.main()
