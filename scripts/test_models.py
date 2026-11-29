"""wukong-init 的子代理模型块：只动自己的标记段，可重复执行。"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'plugins/wukong/skills/wukong-init/scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('wukong_models', SCRIPTS / 'models.py')
models = importlib.util.module_from_spec(spec)
spec.loader.exec_module(models)
gi = models.sys.modules['global_instructions']

CHOICES = {'检索': 'haiku', '规划': 'opus', '审查': 'opus', '测试': 'sonnet'}


class ModelBlockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / '.claude/CLAUDE.md'
        self.path.parent.mkdir(parents=True)

    def sync(self, choices=CHOICES, apply=True):
        return models.sync_models('claude-code', choices, home=self.home, apply=apply)

    def test_render_requires_all_four_roles(self):
        with self.assertRaises(models.ConfigurationError):
            models.render('claude-code', {'检索': 'haiku'})
        with self.assertRaises(models.ConfigurationError):
            models.render('claude-code', {**CHOICES, '提交': 'haiku'})
        with self.assertRaises(models.ConfigurationError):
            models.render('claude-code', {**CHOICES, '审查': 'a\nb'})

    def test_implementation_role_is_optional(self):
        body = models.render('claude-code', CHOICES)
        self.assertNotIn('实施', body)
        self.assertIn('实施: sonnet', models.render('claude-code', {**CHOICES, '实施': 'sonnet'}))
        self.sync()
        env = {k: v for k, v in os.environ.items() if k not in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME')}
        out = subprocess.run([sys.executable, str(SCRIPTS / 'models.py'), '--host', 'claude-code', '--show', '--home', str(self.home)],
                             capture_output=True, text=True, timeout=30, env=env)
        data = json.loads(out.stdout)
        self.assertEqual((out.returncode, data['status']), (0, 'configured'))
        self.assertEqual(data['resolved']['实施'], {'model': None, 'effort': None})

    def test_host_default_table_parsing_edges(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(models, 'REFERENCES', Path(tmp)):
            (Path(tmp) / 'codex-tools.md').write_text('## 别的\n\n| 检索 | `x` |\n', encoding='utf-8')
            with self.assertRaises(models.ConfigurationError):
                models.host_defaults('codex')
            (Path(tmp) / 'codex-tools.md').write_text(
                '## 角色默认模型\n\n说明\n\n## 下一节\n\n| 检索 | `wrong` |\n', encoding='utf-8')
            self.assertEqual(models.host_defaults('codex'), {})
            (Path(tmp) / 'codex-tools.md').write_text(
                '### 角色默认模型\n\n| 角色 | 默认模型 |\n|---|---|\n| 检索 | `a`（不可用时 `b`） |\n| 实施 | 继承 |\n\n| 审查 | `late` |\n',
                encoding='utf-8')
            self.assertEqual(models.host_defaults('codex'), {'检索': 'a', '实施': '继承'})
        with mock.patch.object(models, 'REFERENCES', Path('/nonexistent')):
            self.assertEqual(models.resolve(None, 'codex')['检索'], {'model': None, 'effort': 'medium'})

    def test_inherit_values_and_hosts_without_effort(self):
        for value in ('继承', 'inherit'):
            self.assertEqual(models.resolve({**CHOICES, '实施': value}, 'claude-code')['实施'], {'model': None, 'effort': None})
        self.assertEqual(models.resolve({**CHOICES, '实施': 'sonnet（high）'}, 'claude-code')['实施'], {'model': 'sonnet', 'effort': 'high'})
        for role, entry in models.resolve(None, 'antigravity').items():
            self.assertIsNone(entry['effort'], role)

    def test_adding_implementation_row_to_an_existing_block(self):
        self.sync()
        self.sync({**CHOICES, '实施': 'sonnet'})
        self.assertEqual(models.read_models('claude-code', home=self.home)['实施'], 'sonnet')
        self.assertEqual(self.path.read_text(encoding='utf-8').count(models.MODELS_START), 1)

    def test_host_default_tables_fill_missing_rows(self):
        self.assertEqual(models.host_defaults('claude-code'),
                         {'检索': 'haiku', '规划': 'opus', '审查': 'opus', '测试': 'sonnet', '实施': '继承'})
        self.assertTrue(all(v == '继承' for v in models.host_defaults('codex').values()))
        self.assertEqual(models.host_defaults('antigravity')['检索'], 'flash_lite')
        resolved = models.resolve(None, 'claude-code')
        self.assertEqual(resolved['检索'], {'model': 'haiku', 'effort': 'medium'})
        self.assertEqual(resolved['实施'], {'model': None, 'effort': None})
        self.assertEqual(models.resolve(None, 'antigravity')['实施'], {'model': None, 'effort': None})
        # 模型块里的行优先于默认表，缺的行才落到默认表。
        mixed = models.resolve({'审查': 'sonnet（xhigh）'}, 'claude-code')
        self.assertEqual(mixed['审查'], {'model': 'sonnet', 'effort': 'xhigh'})
        self.assertEqual(mixed['规划'], {'model': 'opus', 'effort': 'high'})

    def test_effort_is_optional_and_validated(self):
        self.assertEqual(models.split_value('opus（xhigh）'), ('opus', 'xhigh'))
        self.assertEqual(models.split_value('opus(high)'), ('opus', 'high'))
        self.assertEqual(models.split_value('继承（high）'), ('继承', 'high'))
        self.assertEqual(models.split_value('sonnet'), ('sonnet', None))
        for bad in ('opus（turbo）', 'opus（high', 'a b', ''):
            with self.assertRaises(models.ConfigurationError, msg=bad):
                models.split_value(bad)
        body = models.render('claude-code', {**CHOICES, '审查': 'opus(xhigh)'})
        self.assertIn('审查: opus（xhigh）', body)

    def test_resolve_fills_role_default_efforts(self):
        resolved = models.resolve({**CHOICES, '审查': 'opus（xhigh）', '测试': '继承'})
        self.assertEqual(resolved['检索'], {'model': 'haiku', 'effort': 'medium'})
        self.assertEqual(resolved['规划'], {'model': 'opus', 'effort': 'high'})
        self.assertEqual(resolved['审查'], {'model': 'opus', 'effort': 'xhigh'})
        self.assertEqual(resolved['测试'], {'model': None, 'effort': 'medium'})
        self.assertEqual(models.resolve(None)['审查'], {'model': None, 'effort': 'high'})

    def test_check_without_apply_writes_nothing(self):
        result = self.sync(apply=False)
        self.assertEqual(result['status'], 'missing')
        self.assertFalse(self.path.exists())

    def test_apply_is_idempotent_and_readable(self):
        self.assertTrue(self.sync()['changed'])
        self.assertFalse(self.sync()['changed'])
        self.assertEqual(models.read_models('claude-code', home=self.home), CHOICES)
        changed = {**CHOICES, '测试': models.INHERIT}
        self.assertEqual(self.sync(changed, apply=False)['status'], 'outdated')
        self.sync(changed)
        self.assertEqual(models.read_models('claude-code', home=self.home)['测试'], '继承')

    def test_block_sits_after_library_block_and_keeps_other_content(self):
        library = f'{gi.START}\nrules\n{gi.END}'
        personal = f'{gi.PERSONAL_START}\nme\n{gi.PERSONAL_END}'
        self.path.write_text(f'mine\n\n{library}\n\n{personal}\n', encoding='utf-8')
        self.sync()
        text = self.path.read_text(encoding='utf-8')
        self.assertTrue(text.startswith('mine\n'))
        self.assertLess(text.index(gi.END), text.index(models.MODELS_START))
        self.assertLess(text.index(models.MODELS_END), text.index(gi.PERSONAL_START))
        self.assertTrue(self.path.with_name('CLAUDE.md.wukong.bak').exists())

    def test_library_update_leaves_model_block_alone(self):
        self.path.write_text(f'{gi.START}\nold rules\n{gi.END}\n', encoding='utf-8')
        self.sync()
        before = models.read_models('claude-code', home=self.home)
        gi.sync_global('claude-code', home=self.home, apply=True)
        self.assertEqual(models.read_models('claude-code', home=self.home), before)
        self.assertEqual(gi.sync_global('claude-code', home=self.home)['status'], 'configured')

    def test_retired_hosts_are_rejected(self):
        for host in ('cursor', 'workbuddy'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                models.sync_models(host, CHOICES, home=self.home, apply=True)

    def test_cli_round_trip(self):
        command = [sys.executable, str(SCRIPTS / 'models.py'), '--host', 'claude-code', '--home', str(self.home)]
        sets = [arg for role, model in CHOICES.items() for arg in ('--set', f'{role}={model}')]
        first = subprocess.run(command + sets, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(first.returncode, 2, first.stdout + first.stderr)
        applied = subprocess.run(command + sets + ['--apply'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        shown = subprocess.run(command + ['--show'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        self.assertEqual(json.loads(shown.stdout)['roles'], CHOICES)

    def test_show_reports_outdated_for_partial_or_empty_model_block(self):
        command = [sys.executable, str(SCRIPTS / 'models.py'), '--host', 'claude-code', '--home', str(self.home), '--show']
        # Partial block (missing 审查, 测试)
        self.path.write_text(f'{models.MODELS_START}\n## wukong 子代理模型\n检索: haiku\n规划: opus\n{models.MODELS_END}\n', encoding='utf-8')
        partial = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(partial.returncode, 2, partial.stdout + partial.stderr)
        data = json.loads(partial.stdout)
        self.assertEqual(data['status'], 'outdated')
        self.assertEqual(data['missing'], ['审查', '测试'])

        # Empty block (markers exist, 0 roles)
        self.path.write_text(f'{models.MODELS_START}\n## wukong 子代理模型\n{models.MODELS_END}\n', encoding='utf-8')
        empty = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(empty.returncode, 2, empty.stdout + empty.stderr)
        data_empty = json.loads(empty.stdout)
        self.assertEqual(data_empty['status'], 'outdated')
        self.assertEqual(data_empty['missing'], list(models.REQUIRED_ROLES))

    def test_duplicate_set_role_is_rejected(self):
        command = [sys.executable, str(SCRIPTS / 'models.py'), '--host', 'claude-code', '--home', str(self.home)]
        sets = [arg for role, model in CHOICES.items() for arg in ('--set', f'{role}={model}')]
        dup = subprocess.run(command + sets + ['--set', '检索=sonnet'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(dup.returncode, 1, dup.stdout + dup.stderr)
        self.assertEqual(json.loads(dup.stdout)['status'], 'error')

    def test_codex_clears_stale_model_block_on_inactive_file(self):
        codex_dir = self.home / '.codex'
        codex_dir.mkdir()
        agents = codex_dir / 'AGENTS.md'
        override = codex_dir / 'AGENTS.override.md'
        # Initially write to AGENTS.md
        models.sync_models('codex', CHOICES, home=self.home, apply=True)
        self.assertIn(models.MODELS_START, agents.read_text(encoding='utf-8'))
        # Now create non-empty AGENTS.override.md; preview must not modify either file.
        override.write_text('custom override\n', encoding='utf-8')
        preview = models.sync_models('codex', CHOICES, home=self.home, apply=False)
        self.assertEqual(preview['status'], 'missing')
        self.assertIn(models.MODELS_START, agents.read_text(encoding='utf-8'))
        # Applying writes to override and removes the stale block from AGENTS.md.
        applied = models.sync_models('codex', CHOICES, home=self.home, apply=True)
        self.assertTrue(applied['changed'])
        self.assertIn(models.MODELS_START, override.read_text(encoding='utf-8'))
        self.assertNotIn(models.MODELS_START, agents.read_text(encoding='utf-8'))

    def test_preserves_crlf_and_utf8_bom_and_rejects_broken_markers(self):
        self.path.write_bytes(b'\xef\xbb\xbfkeep\r\n')
        self.sync()
        raw = self.path.read_bytes()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        self.assertIn(b'\r\n', raw)
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))

        self.path.write_text(f'{models.MODELS_START}\n检索: haiku\n', encoding='utf-8')
        with self.assertRaises(models.ConfigurationError):
            models.read_models('claude-code', home=self.home)
        with self.assertRaises(models.ConfigurationError):
            self.sync()

    def test_symlink_is_rejected_on_read_and_sync(self):
        real = self.home / 'real.md'
        real.write_text('keep\n', encoding='utf-8')
        try:
            self.path.symlink_to(real)
        except OSError:
            self.skipTest('symlinks need extra rights on Windows')
        with self.assertRaises(models.ConfigurationError):
            models.read_models('claude-code', home=self.home)
        with self.assertRaises(models.ConfigurationError):
            self.sync()

    def test_antigravity_writes_and_reads_gemini_config_agents_md(self):
        agy_choices = {'检索': 'flash_lite', '规划': 'pro', '审查': 'pro', '测试': 'flash'}
        command = [sys.executable, str(SCRIPTS / 'models.py'), '--host', 'antigravity', '--home', str(self.home)]
        sets = [arg for role, model in agy_choices.items() for arg in ('--set', f'{role}={model}')]
        applied = subprocess.run(command + sets + ['--apply'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        target = self.home / '.gemini/config/AGENTS.md'
        self.assertTrue(target.is_file())
        self.assertIn('宿主: antigravity', target.read_text(encoding='utf-8'))
        shown = subprocess.run(command + ['--show'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        shown_data = json.loads(shown.stdout)
        self.assertEqual(shown_data['roles'], agy_choices)
        self.assertEqual(Path(shown_data['target']), target)

    def test_antigravity_models_and_personal_blocks_coexist(self):
        agy_choices = {'检索': 'flash_lite', '规划': 'pro', '审查': 'pro', '测试': 'flash'}
        models.sync_models('antigravity', agy_choices, home=self.home, apply=True)
        gi.sync_personal('antigravity', '## 我的偏好\n- 回复精简', home=self.home, apply=True)
        target = self.home / '.gemini/config/AGENTS.md'
        text = target.read_text(encoding='utf-8')
        self.assertIn(models.MODELS_START, text)
        self.assertIn(gi.PERSONAL_START, text)
        self.assertEqual(models.read_models('antigravity', home=self.home), agy_choices)
        # Updating models preserves personal block, and removing personal preserves models.
        models.sync_models('antigravity', {**agy_choices, '测试': '继承'}, home=self.home, apply=True)
        self.assertIn('回复精简', target.read_text(encoding='utf-8'))
        gi.sync_personal('antigravity', '', home=self.home, apply=True)
        self.assertNotIn(gi.PERSONAL_START, target.read_text(encoding='utf-8'))
        self.assertEqual(models.read_models('antigravity', home=self.home)['测试'], '继承')

    def test_show_reports_error_on_invalid_model_value_and_includes_target(self):
        command = [sys.executable, str(SCRIPTS / 'models.py'), '--host', 'claude-code', '--home', str(self.home), '--show']
        missing = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(missing.returncode, 2)
        self.assertIn('不是故障', json.loads(missing.stdout)['note'])
        self.assertEqual(Path(json.loads(missing.stdout)['target']), self.path)

        self.path.write_text(f'{models.MODELS_START}\n## wukong 子代理模型\n检索: haiku\n规划: opus\n审查: opus（turbo）\n测试: sonnet\n{models.MODELS_END}\n', encoding='utf-8')
        bad = subprocess.run(command, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertEqual(json.loads(bad.stdout)['status'], 'error')

    def test_codex_inactive_broken_marker_aborts_before_mutating_active_file(self):
        codex_dir = self.home / '.codex'
        codex_dir.mkdir()
        agents = codex_dir / 'AGENTS.md'
        override = codex_dir / 'AGENTS.override.md'
        agents.write_text(f'base\n{models.MODELS_START}\n检索: haiku\n', encoding='utf-8')
        original_override = 'custom override\n'
        override.write_text(original_override, encoding='utf-8')
        with self.assertRaises(models.ConfigurationError):
            models.sync_models('codex', CHOICES, home=self.home, apply=True)
        self.assertEqual(override.read_text(encoding='utf-8'), original_override)



class RoleConsistencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import check_marketplace
        cls.check = check_marketplace

    def test_model_names_in_skills_are_flagged(self):
        self.assertEqual(self.check.model_name_problems('x.md', '讲解用 `opus`，探索用 `haiku（low）`。'),
                         ["x.md:1: model name 'opus' outside the role default tables; name the role instead",
                          "x.md:1: model name 'haiku' outside the role default tables; name the role instead"])
        self.assertEqual([p.split("'")[1] for p in self.check.model_name_problems('x.md', 'model: "Opus" · `pro`（high）· `flash`')],
                         ['Opus', 'pro', 'flash'])
        self.assertEqual(self.check.model_name_problems('x.md', 'inheritance · `profile` · pro 版 · flash 存储 · opusculum'), [])

    def test_role_table_matches_models(self):
        text = (ROOT / 'plugins/wukong/skills/run-plan/references/subagents.md').read_text(encoding='utf-8')
        self.assertEqual(self.check.role_table(text), list(models.ROLES))
        self.assertEqual(self.check.role_table('| 角色 | 适用的子代理 | 档 |\n|---|---|---|\n| 甲 | x | y |\n\n| 乙 | z |'), ['甲'])
        self.assertEqual(self.check.role_table('  | 角色 | 适用的子代理 | 档 |\n  | :-- | --- | --: |\n  | 甲 | x | y |'), ['甲'])

    def test_repository_passes_the_role_checks(self):
        problems = self.check.Problems()
        self.check.check_subagent_models(problems)
        self.assertTrue(problems.ok(), problems.items)


class InstructionFreezeTest(unittest.TestCase):
    def test_changed_rules_need_the_old_body_frozen(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        import check_marketplace as c
        intro = c.FULL_INTRO
        old, new = intro + '\n旧规则', intro + '\n新规则'
        self.assertIsNone(c.freeze_problem(new, old, [old + '\n']))
        self.assertIsNone(c.freeze_problem(new, new, []))
        self.assertIsNone(c.freeze_problem(new, None, []))
        self.assertIn('not frozen', c.freeze_problem(new, old, ['别的']))
        self.assertEqual(c.instruction_body('# 标题\n\n' + old + '\n'), old)
        self.assertIsNone(c.instruction_body('没有引导句'))

if __name__ == '__main__':
    unittest.main()
