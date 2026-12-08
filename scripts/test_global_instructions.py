"""Exercise global initialization against isolated user homes."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'plugins/wukong/skills/wukong-init/scripts/global_instructions.py'


def full_rules(legacy=False):
    text = (ROOT / 'plugins/wukong/AGENTS.md').read_text(encoding='utf-8')
    text = text[text.index('收到任务后，在读文件、跑命令、提问或作答之前：'):]
    if legacy:
        # Reproduce the existing user configuration: plain names, no patent rows.
        text = '\n'.join(line for line in text.splitlines() if 'patent-disclosure' not in line and 'patent-application' not in line)
        text = text.replace('`', '')
    return text


class GlobalInstructionsTest(unittest.TestCase):
    def test_real_pre_rename_unmarked_rules_migrate_without_duplication(self):
        old = (ROOT / 'scripts/fixtures/global-instructions-before-wukong.txt').read_text(encoding='utf-8').strip()
        self.assertIn('s-router', old)
        self.assertIn('s-review', old)
        short = '收到任务后，在读文件、跑命令、提问或作答之前，先看当前可用的技能，用对得上的那一个。拿不准该用哪个，先用 s-router。只改文案、注释、样式数值或配置值时直接改，不跑测试；其他改动测试跑多少按 s-router 的「验证分档」，跑过的不重跑。'
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        for template in (old, short):
            with self.subTest(template=template[:40]):
                original = 'before\n' + template + '\nafter\n'
                path.write_text(original, encoding='utf-8')
                self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
                self.assertEqual(path.read_text(encoding='utf-8'), original)
                self.module.sync_global('codex', home=self.home, apply=True)
                self.assertEqual(path.read_text(encoding='utf-8'), 'before\n' + self.module.managed_block() + '\nafter\n')
                self.assertFalse(self.module.sync_global('codex', home=self.home, apply=True)['changed'])

    def test_previous_plugin_block_is_migrated_in_place(self):
        original = 'prefix\n<!-- s-wukong:instructions:start -->\nold\n<!-- s-wukong:instructions:end -->\nsuffix\n'
        merged = self.module.merge_instructions(original)
        self.assertTrue(merged.startswith('prefix\n' + self.module.START))
        self.assertTrue(merged.endswith(self.module.END + '\nsuffix\n'))
        self.assertNotIn('s-wukong:instructions:', merged)
        self.assertEqual(self.module.merge_instructions(merged), merged)
        with self.assertRaises(self.module.ConfigurationError):
            self.module.merge_instructions(original + self.module.managed_block())

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('global_instructions', SCRIPT)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)

    def test_template_follows_current_full_rules(self):
        self.assertEqual(self.module.load_template(), full_rules().strip())

    def test_plugin_upgrade_marks_block_outdated_without_writing(self):
        path = self.home / '.codex/AGENTS.md'
        self.module.sync_global('codex', home=self.home, apply=True)
        original = path.read_bytes()
        with patch.object(self.module, 'plugin_version', return_value='99.0.0'):
            result = self.module.sync_global('codex', home=self.home)
            self.assertEqual(result['status'], 'outdated')
            self.assertEqual(path.read_bytes(), original)
            self.module.sync_global('codex', home=self.home, apply=True)
            self.assertIn('99.0.0', path.read_text(encoding='utf-8'))
            self.assertFalse(self.module.sync_global('codex', home=self.home, apply=True)['changed'])

    def test_old_full_rules_are_migrated_in_place(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        old = (SCRIPT.parent.parent / 'references/full-instructions-v1.txt').read_text(encoding='utf-8').strip()
        original = ('用户前缀\n' + old + '\n用户后缀\n').encode('utf-8')
        path.write_bytes(original)
        self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
        self.assertEqual(path.read_bytes(), original)
        self.module.sync_global('codex', home=self.home, apply=True)
        result = path.read_text(encoding='utf-8')
        self.assertEqual(result, '用户前缀\n' + self.module.managed_block() + '\n用户后缀\n')
        self.assertEqual(path.with_name(path.name + '.wukong.bak').read_bytes(), original)

    def test_previous_plugin_markers_are_replaced(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        old = '<!-- s-atlas:instructions:start -->\n## s-atlas 全局技能规则\n\nold rules\n<!-- s-atlas:instructions:end -->'
        path.write_text('前缀\n' + old + '\n后缀\n', encoding='utf-8')
        self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
        self.module.sync_global('codex', home=self.home, apply=True)
        text = path.read_text(encoding='utf-8')
        self.assertEqual(text, '前缀\n' + self.module.managed_block() + '\n后缀\n')
        self.assertNotIn('s-atlas:instructions', text)

    def test_pre_rename_unmarked_rules_migrate(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        old = (SCRIPT.parent.parent / 'references/full-instructions-v7.txt').read_text(encoding='utf-8').strip()
        path.write_text('前缀\n' + old + '\n后缀\n', encoding='utf-8')
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_text(encoding='utf-8'), '前缀\n' + self.module.managed_block() + '\n后缀\n')

    def test_recent_frozen_unmarked_rules_migrate_in_place(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        for version in ('v9', 'v10', 'v11', 'v12', 'v13'):
            old = (SCRIPT.parent.parent / f'references/full-instructions-{version}.txt').read_text(encoding='utf-8').strip()
            path.write_text('前缀\n' + old + '\n后缀\n', encoding='utf-8')
            self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated', version)
            self.module.sync_global('codex', home=self.home, apply=True)
            self.assertEqual(path.read_text(encoding='utf-8'), '前缀\n' + self.module.managed_block() + '\n后缀\n', version)

    def test_rule_change_with_same_version_is_detected(self):
        self.module.sync_global('claude-code', home=self.home, apply=True)
        with patch.object(self.module, 'load_template', return_value='New canonical rules'):
            self.assertEqual(self.module.sync_global('claude-code', home=self.home)['status'], 'outdated')
            self.module.sync_global('claude-code', home=self.home, apply=True)
            self.assertEqual(self.module.sync_global('claude-code', home=self.home)['status'], 'configured')

    def test_legacy_short_rules_migrate_without_duplicate(self):
        source = (ROOT / 'plugins/wukong/AGENTS-snippet.md').read_text(encoding='utf-8')
        short = source.split('```text\n', 1)[1].split('\n```', 1)[0]
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        path.write_text('before\n' + short + '\nafter', encoding='utf-8')
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_text(encoding='utf-8'), 'before\n' + self.module.managed_block() + '\nafter')

    def test_duplicate_unmarked_blocks_do_not_write(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = (full_rules() + '\n' + full_rules()).encode('utf-8')
        path.write_bytes(original)
        with self.assertRaises(self.module.ConfigurationError):
            self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), original)

    def test_pre_self_review_rules_upgrade_in_place(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        old = (SCRIPT.parent.parent / 'references/full-instructions-v2.txt').read_text(encoding='utf-8').strip()
        original = ('prefix\n' + old + '\nsuffix\n').encode('utf-8')
        path.write_bytes(original)
        self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
        self.assertEqual(path.read_bytes(), original)
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_text(encoding='utf-8'), 'prefix\n' + self.module.managed_block() + '\nsuffix\n')
        self.assertIn('代码交付前自审', path.read_text(encoding='utf-8'))
        self.assertFalse(self.module.sync_global('codex', home=self.home, apply=True)['changed'])

    def test_check_missing_does_not_create_files(self):
        result = self.module.sync_global('codex', home=self.home)
        self.assertEqual(result['status'], 'missing')
        self.assertFalse(result['changed'])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_create_global_codex_and_repeat_without_changes(self):
        result = self.module.sync_global('codex', home=self.home, apply=True)
        path = self.home / '.codex/AGENTS.md'
        self.assertTrue(result['changed'])
        first = path.read_bytes()
        self.assertIn('wukong 全局技能规则', first.decode('utf-8'))
        result = self.module.sync_global('codex', home=self.home, apply=True)
        self.assertFalse(result['changed'])
        self.assertEqual(first, path.read_bytes())

    def test_preserve_existing_unicode_crlf_and_backup(self):
        path = self.home / '.claude/CLAUDE.md'
        path.parent.mkdir()
        original = '用户自己的偏好\r\n不要改已有规则。\r\n'.encode('utf-8')
        path.write_bytes(original)
        self.module.sync_global('claude-code', home=self.home, apply=True)
        self.assertTrue(path.read_bytes().startswith(original))
        self.assertEqual(path.with_name(path.name + '.wukong.bak').read_bytes(), original)
        first = path.read_bytes()
        self.module.sync_global('claude-code', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), first)

    def test_existing_unmarked_template_is_migrated_once(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = ('User rules\n\n' + self.module.load_template() + '\n').encode('utf-8')
        path.write_bytes(original)
        self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
        result = self.module.sync_global('codex', home=self.home, apply=True)
        self.assertTrue(result['changed'])
        self.assertEqual(path.read_text(encoding='utf-8'), 'User rules\n\n' + self.module.managed_block() + '\n')
        self.assertFalse(self.module.sync_global('codex', home=self.home, apply=True)['changed'])

    def test_complete_full_rules_migrate_preserving_bom_crlf_and_user_content(self):
        for host, relative in (('codex', '.codex/AGENTS.md'), ('claude-code', '.claude/CLAUDE.md')):
            for legacy in (False, True):
                with self.subTest(host=host, legacy=legacy):
                    path = self.home / relative
                    path.parent.mkdir(exist_ok=True)
                    original = ('\ufeff用户偏好\r\n\r\n' + full_rules(legacy).strip().replace('\n', '\r\n') + '\r\n其他配置\r\n').encode('utf-8')
                    path.write_bytes(original)
                    self.assertEqual(self.module.sync_global(host, home=self.home)['status'], 'outdated')
                    self.assertEqual(path.read_bytes(), original)
                    self.module.sync_global(host, home=self.home, apply=True)
                    expected = ('\ufeff用户偏好\r\n\r\n' + self.module.managed_block().replace('\n', '\r\n') + '\r\n其他配置\r\n').encode('utf-8')
                    self.assertEqual(path.read_bytes(), expected)
                    self.assertFalse(self.module.sync_global(host, home=self.home, apply=True)['changed'])
                    self.assertTrue(path.with_name(path.name + '.wukong.bak').exists())

    def test_cli_migrates_existing_legacy_full_rules_for_both_hosts(self):
        for host, relative in (('codex', '.codex/AGENTS.md'), ('claude-code', '.claude/CLAUDE.md')):
            with self.subTest(host=host):
                path = self.home / relative
                path.parent.mkdir()
                original = full_rules(legacy=True).encode('utf-8')
                path.write_bytes(original)
                code, result = self.run_cli(host)
                self.assertEqual((code, result['status'], result['changed']), (2, 'outdated', False))
                self.assertEqual(path.read_bytes(), original)
                for changed in (True, False):
                    code, result = self.run_cli(host, apply=True)
                    self.assertEqual((code, result['status'], result['changed']), (0, 'configured', changed))
                self.assertEqual(path.with_name(path.name + '.wukong.bak').read_bytes(), original)

    def test_previous_how_route_is_replaced_with_current_policy(self):
        current = '| 教我、这块代码怎么工作 | 点名 how 时加载；未点名时直接讲解，保持显式调用政策 |'
        previous = '| 教我、这块代码怎么工作 | how |'
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                text = (SCRIPT.parent.parent / 'references/full-instructions-v2.txt').read_text(encoding='utf-8')
                if legacy:
                    text = '\n'.join(line for line in text.splitlines() if 'patent-disclosure' not in line and 'patent-application' not in line)
                text = text.replace('`', '')
                self.assertIn(current, text)
                path = self.home / '.codex/AGENTS.md'
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(text.replace(current, previous).encode('utf-8'))
                self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
                self.module.sync_global('codex', home=self.home, apply=True)
                self.assertIn(current, path.read_text(encoding='utf-8').replace('`', ''))
                self.assertFalse(self.module.sync_global('codex', home=self.home, apply=True)['changed'])

    def test_incomplete_or_changed_full_rules_are_not_treated_as_configured(self):
        complete = full_rules(legacy=True)
        incomplete = [
            '先用 wukong-router，按需加载技能，测试按验证分档。',
            complete.replace('只是沾边的不加载；', ''),
            complete.replace('| 新功能、加接口、改行为 | spec，定下设计后 write-plan |', '| 新功能、加接口、改行为 | docx |'),
            complete[:complete.index('改动按性质分档')],
        ]
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        for text in incomplete:
            with self.subTest(text=text[:50]):
                original = text.encode('utf-8')
                path.write_bytes(original)
                result = self.module.sync_global('codex', home=self.home)
                self.assertEqual(result['status'], 'missing')
                self.assertEqual(path.read_bytes(), original)

    def test_full_rules_do_not_hide_an_outdated_owned_block(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = full_rules() + '\n' + self.module.START + '\nold\n' + self.module.END + '\n'
        path.write_bytes(original.encode('utf-8'))
        self.assertEqual(self.module.sync_global('codex', home=self.home)['status'], 'outdated')
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertTrue(path.read_text(encoding='utf-8').startswith(full_rules()))
        self.assertEqual(path.read_text(encoding='utf-8').count(self.module.START), 1)

    def test_full_rules_do_not_hide_malformed_markers(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = (full_rules() + '\n' + self.module.START + '\nunclosed').encode('utf-8')
        path.write_bytes(original)
        with self.assertRaises(self.module.ConfigurationError):
            self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), original)

    def test_nonempty_override_is_the_effective_codex_target(self):
        home = self.home / 'custom-codex'
        home.mkdir()
        base = home / 'AGENTS.md'
        override = home / 'AGENTS.override.md'
        base.write_text('base remains', encoding='utf-8')
        override.write_text('override remains\n', encoding='utf-8')
        result = self.module.sync_global('codex', home=self.home, codex_home=home, apply=True)
        self.assertEqual(Path(result['target']), override)
        self.assertEqual(base.read_text(encoding='utf-8'), 'base remains')
        self.assertTrue(override.read_text(encoding='utf-8').startswith('override remains\n'))

    def test_empty_override_does_not_hide_base_configuration(self):
        home = self.home / '.codex'
        home.mkdir()
        (home / 'AGENTS.override.md').write_text(' \n', encoding='utf-8')
        result = self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(Path(result['target']), home / 'AGENTS.md')

    def test_update_only_owned_block(self):
        path = self.home / '.claude/CLAUDE.md'
        path.parent.mkdir()
        original = 'before\n' + self.module.START + '\nold rules\n' + self.module.END + '\nafter\n'
        path.write_text(original, encoding='utf-8')
        check = self.module.sync_global('claude-code', home=self.home)
        self.assertEqual(check['status'], 'outdated')
        self.assertEqual(path.read_text(encoding='utf-8'), original)
        self.module.sync_global('claude-code', home=self.home, apply=True)
        final = path.read_text(encoding='utf-8')
        self.assertTrue(final.startswith('before\n'))
        self.assertTrue(final.endswith('\nafter\n'))
        self.assertNotIn('old rules', final)

    def test_malformed_markers_do_not_modify_existing_file(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = ('user\n' + self.module.START + '\nunclosed\n').encode('utf-8')
        path.write_bytes(original)
        with self.assertRaises(self.module.ConfigurationError):
            self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), original)

    def test_utf8_bom_is_preserved(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = b'\xef\xbb\xbf' + '偏好\n'.encode('utf-8')
        path.write_bytes(original)
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertTrue(path.read_bytes().startswith(original))

    def test_duplicate_or_inline_markers_cannot_overwrite_user_content(self):
        path = self.home / '.claude/CLAUDE.md'
        path.parent.mkdir()
        start, end = self.module.START, self.module.END
        for original in (f'{start}\n{start}\n{end}\n', f'user {start}\nrules\n{end}', f'{start}\nrules{end}'):
            path.write_bytes(original.encode('utf-8'))
            with self.assertRaises(self.module.ConfigurationError):
                self.module.sync_global('claude-code', home=self.home, apply=True)
            self.assertEqual(path.read_bytes(), original.encode('utf-8'))
        self.assertFalse(path.with_name(path.name + '.wukong.bak').exists())

    def test_cli_reports_missing_apply_configured_without_writing_globals(self):
        environment = dict(os.environ)
        environment.pop('CODEX_HOME', None)
        command = [sys.executable, '-X', 'utf8', str(SCRIPT), '--home', str(self.home)]
        def run(*arguments):
            result = subprocess.run(command + list(arguments), capture_output=True, encoding='utf-8', env=environment)
            return result.returncode, json.loads(result.stdout)
        code, result = run('--host', 'codex')
        self.assertEqual((code, result['status']), (2, 'missing'))
        self.assertEqual(list(self.home.iterdir()), [])
        code, result = run('--host', 'codex', '--apply')
        self.assertEqual((code, result['changed']), (0, True))
        code, result = run('--host', 'codex', '--apply')
        self.assertEqual((code, result['changed']), (0, False))
        code, result = run('--host', 'codex')
        self.assertEqual((code, result['status']), (0, 'configured'))

    def test_unsupported_host_cannot_write(self):
        for host in ('other', 'cursor', 'workbuddy'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                self.module.sync_global(host, home=self.home, apply=True)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_antigravity_uses_plugin_rules_without_duplicating_and_syncs_personal(self):
        code, result = self.run_cli('antigravity')
        self.assertEqual(code, 0)
        self.assertEqual(result['status'], 'configured')
        self.assertTrue(result['bundled_by_plugin'])
        self.assertFalse(result['changed'])
        self.assertEqual(list(self.home.iterdir()), [])

        code_apply, result_apply = self.run_cli('antigravity', apply=True)
        self.assertEqual(code_apply, 0)
        self.assertFalse(result_apply['changed'])
        self.assertEqual(list(self.home.iterdir()), [])

        personal = self.module.sync_personal('antigravity', '## 我的偏好\n- 简洁回答', home=self.home, apply=True)
        self.assertTrue(personal['changed'])
        target = self.home / '.gemini/config/AGENTS.md'
        self.assertTrue(target.is_file())
        self.assertIn(self.module.PERSONAL_START, target.read_text(encoding='utf-8'))

    def test_daily_links_resolve_and_new_skill_is_explicit(self):
        skills = ROOT / 'plugins/wukong/skills'
        guide = skills / 'wukong-init/references/daily-check.md'
        self.assertTrue(guide.is_file())
        for path in skills.glob('*/SKILL.md'):
            if path.parent.name == 'wukong-init':
                self.assertIn('disable-model-invocation: true', path.read_text(encoding='utf-8'))
                self.assertIn('allow_implicit_invocation: false', (path.parent/'agents/openai.yaml').read_text(encoding='utf-8'))
            else:
                self.assertIn('../wukong-init/references/daily-check.md', path.read_text(encoding='utf-8'), str(path))

    def run_cli(self, host, *, environment=None, apply=False):
        variables = dict(os.environ)
        for key in ('CODEX_HOME', 'CLAUDE_CONFIG_DIR'):
            variables.pop(key, None)
        variables.update(environment or {})
        command = [sys.executable, '-X', 'utf8', str(SCRIPT), '--host', host, '--home', str(self.home)]
        if apply:
            command.append('--apply')
        result = subprocess.run(command, cwd=self.home, capture_output=True, encoding='utf-8', env=variables)
        return result.returncode, json.loads(result.stdout)

    def test_owned_block_at_bom_start_is_configured_and_can_be_updated(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = b'\xef\xbb\xbf' + self.module.managed_block().encode('utf-8') + b'\nuser suffix\n'
        path.write_bytes(original)
        result = self.module.sync_global('codex', home=self.home, apply=True)
        self.assertFalse(result['changed'])
        self.assertEqual(path.read_bytes(), original)
        outdated = b'\xef\xbb\xbf' + (self.module.START + '\nold\n' + self.module.END).encode('utf-8') + b'\nuser suffix\n'
        path.write_bytes(outdated)
        self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), original)

    def test_cli_honors_custom_global_directories_for_both_file_hosts(self):
        for host, key, filename in (('codex', 'CODEX_HOME', 'AGENTS.md'), ('claude-code', 'CLAUDE_CONFIG_DIR', 'CLAUDE.md')):
            with self.subTest(host=host):
                directory = self.home / (host + '-custom')
                code, result = self.run_cli(host, environment={key: str(directory)}, apply=True)
                self.assertEqual(code, 0)
                self.assertEqual(Path(result['target']), directory / filename)
                self.assertTrue((directory / filename).is_file())
        self.assertFalse((self.home / '.codex').exists())
        self.assertFalse((self.home / '.claude').exists())

    def test_empty_codex_home_environment_uses_home_default(self):
        code, result = self.run_cli('codex', environment={'CODEX_HOME': ''}, apply=True)
        self.assertEqual(code, 0)
        self.assertEqual(Path(result['target']), self.home / '.codex/AGENTS.md')
        self.assertFalse((self.home / 'AGENTS.md').exists())

    def test_readonly_check_preserves_outdated_file_and_creates_no_backup(self):
        path = self.home / '.claude/CLAUDE.md'
        path.parent.mkdir()
        original = ('prefix\r\n' + self.module.START + '\r\nold\r\n' + self.module.END + '\r\nsuffix\r\n').encode('utf-8')
        path.write_bytes(original)
        result = self.module.sync_global('claude-code', home=self.home)
        self.assertEqual(result['status'], 'outdated')
        self.assertFalse(result['changed'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_updates_preserve_crlf_suffix_and_first_backup(self):
        path = self.home / '.claude/CLAUDE.md'
        path.parent.mkdir()
        original = 'user original\r\n'.encode('utf-8')
        path.write_bytes(original)
        self.module.sync_global('claude-code', home=self.home, apply=True)
        outdated = ('prefix\r\n' + self.module.START + '\r\nold\r\n' + self.module.END + '\r\nsuffix\r\n').encode('utf-8')
        path.write_bytes(outdated)
        self.module.sync_global('claude-code', home=self.home, apply=True)
        updated = path.read_bytes()
        self.assertTrue(updated.startswith(b'prefix\r\n'))
        self.assertTrue(updated.endswith(b'\r\nsuffix\r\n'))
        self.assertNotIn(b'\n', updated.replace(b'\r\n', b''))
        self.assertEqual(path.with_name(path.name + '.wukong.bak').read_bytes(), original)
        self.assertFalse(self.module.sync_global('claude-code', home=self.home, apply=True)['changed'])

    def test_unreadable_encoding_is_reported_without_modification(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = 'user rules'.encode('utf-16')
        path.write_bytes(original)
        code, result = self.run_cli('codex', apply=True)
        self.assertEqual((code, result['status']), (1, 'error'))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_atomic_replace_failure_preserves_original_and_cleans_temporary_file(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        original = b'user original\n'
        path.write_bytes(original)
        with patch.object(self.module.os, 'replace', side_effect=PermissionError('blocked')):
            with self.assertRaises(PermissionError):
                self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(path.read_bytes(), original)
        backup = path.with_name(path.name + '.wukong.bak')
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(set(path.parent.iterdir()), {path, backup})

    def test_concurrent_edit_is_not_replaced_by_stale_read(self):
        path = self.home / '.codex/AGENTS.md'
        path.parent.mkdir()
        path.write_bytes(b'user changed this meanwhile\n')
        with self.assertRaises(self.module.ConfigurationError):
            self.module.write_preserving(path, b'stale read\n', b'generated replacement\n')
        self.assertEqual(path.read_bytes(), b'user changed this meanwhile\n')
        self.assertFalse(any(p.name.startswith('AGENTS.md.') and p.suffix != '.bak' for p in path.parent.iterdir()))

    def test_cli_json_supports_unicode_paths_on_legacy_windows_console(self):
        home = self.home / '用户😀'
        environment = dict(os.environ, PYTHONIOENCODING='gbk')
        environment.pop('CODEX_HOME', None)
        command = [sys.executable, str(SCRIPT), '--host', 'codex', '--home', str(home), '--apply']
        result = subprocess.run(command, capture_output=True, encoding='utf-8', env=environment)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(json.loads(result.stdout)['target']), home / '.codex/AGENTS.md')

    def test_merge_owned_rejects_corrupted_library_marker_boundaries(self):
        broken = f'{self.module.START}\nrules\n{self.module.END} trailing\n'
        with self.assertRaises(self.module.ConfigurationError):
            self.module.merge_personal(broken, '## 我的偏好\n- 简短')
        reversed_markers = f'{self.module.END}\nrules\n{self.module.START}\n'
        with self.assertRaises(self.module.ConfigurationError):
            self.module.merge_personal(reversed_markers, '## 我的偏好\n- 简短')

    def test_legacy_models_block_is_preserved_without_error(self):
        codex_dir = self.home / '.codex'
        codex_dir.mkdir()
        legacy_models = '<!-- wukong:models:start -->\n## wukong 子代理模型\n检索: haiku\n<!-- wukong:models:end -->\n'
        (codex_dir / 'AGENTS.md').write_text(legacy_models, encoding='utf-8')
        result = self.module.sync_global('codex', home=self.home, apply=True)
        self.assertEqual(result['status'], 'configured')
        self.module.sync_personal('codex', '## 我的偏好\n- 简短', home=self.home, apply=True)
        content = (codex_dir / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertIn(legacy_models.strip(), content)
        self.assertIn(self.module.START, content)
        self.assertIn(self.module.PERSONAL_START, content)

    def test_sync_personal_codex_inactive_broken_marker_aborts_before_writing_active(self):
        codex_dir = self.home / '.codex'
        codex_dir.mkdir()
        agents = codex_dir / 'AGENTS.md'
        override = codex_dir / 'AGENTS.override.md'
        agents.write_text(f'base\n{self.module.PERSONAL_START}\nunclosed\n', encoding='utf-8')
        original_override = 'custom override\n'
        override.write_text(original_override, encoding='utf-8')
        with self.assertRaises(self.module.ConfigurationError):
            self.module.sync_personal('codex', '## 我的偏好\n- 简短', home=self.home, apply=True)
        self.assertEqual(override.read_text(encoding='utf-8'), original_override)


if __name__ == '__main__':
    unittest.main()
