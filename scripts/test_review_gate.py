"""review_gate：改了代码却没派评审时，结束前拦一次。"""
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
GATE = ROOT / 'plugins/wukong/hooks/review_gate.py'
spec = importlib.util.spec_from_file_location('review_gate', GATE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def user(text):
    return {'type': 'user', 'message': {'role': 'user', 'content': text}}


def tool_result():
    return {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'x', 'content': 'ok'}]}}


def call(name, sidechain=False, **args):
    return {'type': 'assistant', 'isSidechain': sidechain,
            'message': {'content': [{'type': 'tool_use', 'id': 'x', 'name': name, 'input': args}]}}


class GateCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / 'repo'
        self.repo.mkdir()
        self.git('init', '-q')
        (self.repo / 'cart.js').write_text('export function total(items) {\n  return 0;\n}\n', encoding='utf-8')
        self.git('add', '-A')
        self.git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'init')
        self.transcript = Path(tmp.name) / 't.jsonl'
        env = mock.patch.dict(os.environ, {'WUKONG_REVIEW_GATE': '1'})
        env.start()
        self.addCleanup(env.stop)

    @property

    def reason(self):
        return gate.REASON.format(role=gate.review_role())

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True)

    def decide(self, entries, **extra):
        self.transcript.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in entries) + '\n', encoding='utf-8')
        return gate.decide(dict({'transcript_path': str(self.transcript), 'cwd': str(self.repo)}, **extra))

    def add_feature(self):
        (self.repo / 'cart.js').write_text(
            'export function total(items) {\n  return 0;\n}\n\nexport function discount(sum) {\n  return sum >= 100 ? 10 : 0;\n}\n',
            encoding='utf-8')


class ReviewGateTest(GateCase):
    def test_reason_names_the_review_role(self):
        self.assertIn('general-purpose', self.reason)
        with mock.patch.object(gate, 'MODELS', Path('/nonexistent/models.py')):
            self.assertNotIn('model 传', gate.REASON.format(role=gate.review_role()))

    def test_test_files_do_not_count_toward_size(self):
        (self.repo / 'cart.js').write_text('export function total(items) {\n  return 1;\n}\n', encoding='utf-8')
        (self.repo / 'test').mkdir()
        (self.repo / 'test' / 'cart.test.js').write_text(''.join(f'test{i}();\n' for i in range(30)), encoding='utf-8')
        self.assertIsNone(self.decide([user('修一下'), call('Edit', file_path='cart.js'), call('Write', file_path='test/cart.test.js')]))
        for path in ('tests/a.py', 'pkg/foo_test.go', 'test_x.py', 'src/a.spec.ts'):
            self.assertTrue(gate.is_test(path), path)
        self.assertFalse(gate.is_test('src/latest.js'))

    def test_untracked_non_code_files_do_not_count(self):
        (self.repo / 'cart.js').write_text('export function total(items) {\n  return 1;\n}\n', encoding='utf-8')
        (self.repo / '.wk').mkdir()
        (self.repo / '.wk' / 'journal.db').write_bytes(b'x\n' * 500)
        (self.repo / 'data.csv').write_text('a\n' * 50, encoding='utf-8')
        self.assertIsNone(self.decide([user('修一下'), call('Edit', file_path='cart.js')]))

    def test_background_notification_is_not_a_new_turn(self):
        self.add_feature()
        notice = {'type': 'user', 'message': {'role': 'user', 'content': '<task-notification>\n<task-id>x</task-id>done</task-notification>'}}
        turn = [user('加满减'), call('Edit', file_path='cart.js'), call('Agent', description='只读评审', prompt=''),
                notice, call('Edit', file_path='cart.js')]
        self.assertIsNone(self.decide(turn))
        listed = {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': '<task-notification>done'}]}}
        self.assertIsNone(self.decide(turn[:3] + [listed, call('Edit', file_path='cart.js')]))

    def test_new_export_without_review_is_blocked_once(self):
        self.add_feature()
        turn = [user('加满减'), call('Edit', file_path=str(self.repo / 'cart.js')), tool_result()]
        self.assertEqual(self.decide(turn), self.reason)
        self.assertIsNone(self.decide(turn, stop_hook_active=True))

    def test_dispatched_review_passes(self):
        self.add_feature()
        turn = [user('加满减'), call('Edit', file_path='cart.js'), tool_result(),
                call('Agent', subagent_type='general-purpose', description='只读评审满减改动', prompt='...'), tool_result()]
        self.assertIsNone(self.decide(turn))

    def test_tiny_fix_and_docs_only_pass(self):
        (self.repo / 'cart.js').write_text('export function total(items) {\n  return 1;\n}\n', encoding='utf-8')
        self.assertIsNone(self.decide([user('修一下'), call('Edit', file_path='cart.js')]))
        (self.repo / 'README.md').write_text('\n'.join(['标题'] * 30), encoding='utf-8')
        self.assertIsNone(self.decide([user('改文档'), call('Write', file_path='README.md')]))

    def test_large_change_written_through_bash_is_blocked(self):
        (self.repo / 'util.js').write_text(''.join(f'const a{i} = {i};\n' for i in range(12)), encoding='utf-8')
        self.assertEqual(self.decide([user('加工具'), call('Bash', command="cat > util.js <<'EOF'\n...\nEOF")]), self.reason)

    def test_only_the_current_turn_counts(self):
        self.add_feature()
        earlier = [user('加满减'), call('Edit', file_path='cart.js'), call('Agent', description='评审', prompt='')]
        # 上一轮派过评审不算这一轮；这一轮没动代码也不拦。
        self.assertIsNone(self.decide(earlier + [user('解释一下'), call('Read', file_path='cart.js')]))
        self.assertEqual(self.decide(earlier + [user('再改改'), call('Edit', file_path='cart.js')]), self.reason)
        # 子代理自己的编辑不算主线程改了代码。
        self.assertIsNone(self.decide([user('看看'), call('Edit', sidechain=True, file_path='cart.js')]))

    def test_without_git_counts_edits(self):
        with tempfile.TemporaryDirectory() as plain:
            entries = [user('改'), call('Edit', file_path='a.py')]
            self.transcript.write_text('\n'.join(json.dumps(e) for e in entries), encoding='utf-8')
            data = {'transcript_path': str(self.transcript), 'cwd': plain}
            self.assertIsNone(gate.decide(data))
            entries.append(call('Write', file_path='b.py'))
            self.transcript.write_text('\n'.join(json.dumps(e) for e in entries), encoding='utf-8')
            self.assertEqual(gate.decide(data), self.reason)

    def test_switch_and_bad_input_are_silent(self):
        self.add_feature()
        turn = [user('加满减'), call('Edit', file_path='cart.js')]
        with mock.patch.dict(os.environ, {'WUKONG_REVIEW_GATE': '0'}):
            self.assertIsNone(self.decide(turn))
        self.assertIsNone(gate.decide({'transcript_path': '/nonexistent'}))
        for raw in (b'', b'not json', b'[]'):
            result = subprocess.run([sys.executable, '-I', str(GATE)], input=raw, capture_output=True, timeout=20)
            self.assertEqual((result.returncode, result.stdout), (0, b''))

    def test_script_prints_block_json(self):
        self.add_feature()
        self.transcript.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in
                                             [user('加满减'), call('Edit', file_path='cart.js')]), encoding='utf-8')
        payload = {'hook_event_name': 'Stop', 'transcript_path': str(self.transcript), 'cwd': str(self.repo),
                   'stop_hook_active': False}
        result = subprocess.run([sys.executable, '-I', str(GATE)], input=json.dumps(payload).encode('utf-8'),
                                capture_output=True, timeout=20, env=dict(os.environ, WUKONG_REVIEW_GATE='1'))
        self.assertEqual(json.loads(result.stdout), {'decision': 'block', 'reason': self.reason})


class ReviewGateEdgeTest(GateCase):
    """评审意见里的误拦、漏拦与格式边界。"""

    def commit(self, message='c'):
        self.git('add', '-A')
        self.git('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', message)

    def test_changes_from_before_the_turn_do_not_count(self):
        (self.repo / 'old.py').write_text(''.join(f'x{i} = {i}\n' for i in range(20)), encoding='utf-8')
        (self.repo / 'cart.js').write_text('export function total(items) {\n  return 1;\n}\n', encoding='utf-8')
        self.assertIsNone(self.decide([user('改一行'), call('Edit', file_path='cart.js')]))

    def test_bash_without_code_targets_is_not_a_write(self):
        self.add_feature()
        for command in ('command -v node >/dev/null', 'node --test 2>&1 | tail -3', 'ls > files.txt'):
            self.assertIsNone(self.decide([user('看看'), call('Bash', command=command)]), command)

    def test_changed_signature_is_not_a_new_definition(self):
        (self.repo / 'cart.js').write_text('export function total(items, rate) {\n  return 0;\n}\n', encoding='utf-8')
        self.assertIsNone(self.decide([user('改签名'), call('Edit', file_path='cart.js')]))

    def test_reminder_is_not_repeated_after_a_notification(self):
        self.add_feature()
        feedback = {'type': 'user', 'isMeta': True, 'message': {'role': 'user', 'content': 'Stop hook feedback:\n' + gate.MARK + '：…'}}
        notice = {'type': 'user', 'origin': {'kind': 'task-notification'}, 'message': {'role': 'user', 'content': 'done'}}
        turn = [user('加满减'), call('Edit', file_path='cart.js'), feedback, notice, call('Edit', file_path='cart.js')]
        self.assertIsNone(self.decide(turn))
        # 下一次真正的提问重新计算。
        self.assertEqual(self.decide(turn + [user('再加一个'), call('Edit', file_path='cart.js')]), self.reason)

    def test_commit_inside_the_turn_still_counts(self):
        import time
        started = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() + 1))
        time.sleep(2)
        self.add_feature()
        self.commit('feature')
        entry = dict(user('加满减并提交'), timestamp=started)
        turn = [entry, call('Edit', file_path='cart.js'), call('Bash', command='git add -A && git commit -m feat')]
        self.assertEqual(self.decide(turn), self.reason)

    def test_non_ascii_names_and_subdirectory_cwd(self):
        (self.repo / 'src').mkdir()
        target = self.repo / 'src' / '购物车.js'
        target.write_text(''.join(f'const a{i} = {i};\n' for i in range(12)), encoding='utf-8')
        self.commit()
        target.write_text(''.join(f'const b{i} = {i};\n' for i in range(12)), encoding='utf-8')
        self.transcript.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in
                                             [user('改'), call('Edit', file_path=str(target))]), encoding='utf-8')
        data = {'transcript_path': str(self.transcript), 'cwd': str(self.repo / 'src')}
        self.assertEqual(gate.decide(data), self.reason)

    def test_task_tool_name_counts_and_explore_does_not(self):
        self.add_feature()
        self.assertIsNone(self.decide([user('加'), call('Edit', file_path='cart.js'), call('Task', description='代码评审', prompt='')]))
        self.assertEqual(self.decide([user('加'), call('Edit', file_path='cart.js'),
                                      call('Agent', subagent_type='Explore', description='find', prompt='review the existing code')]),
                         self.reason)

    def test_slash_command_starts_a_turn_and_bad_bytes_are_tolerated(self):
        self.add_feature()
        earlier = [user('加'), call('Edit', file_path='cart.js'), call('Agent', description='评审', prompt='')]
        slash = user('<command-name>/deslop</command-name>')
        self.assertEqual(self.decide(earlier + [slash, call('Edit', file_path='cart.js')]), self.reason)
        raw = ('\n'.join(json.dumps(e, ensure_ascii=False) for e in [user('加'), call('Edit', file_path='cart.js')])).encode('utf-8')
        self.transcript.write_bytes(b'\xff\xfe broken\n' + raw)
        self.assertEqual(gate.decide({'transcript_path': str(self.transcript), 'cwd': str(self.repo)}), self.reason)

    def test_review_role_reads_a_fixed_config(self):
        with tempfile.TemporaryDirectory() as home:
            config = Path(home) / '.claude'
            config.mkdir()
            (config / 'CLAUDE.md').write_text('<!-- wukong:models:start -->\n## wukong 子代理模型\n宿主: claude-code\n'
                                              '检索: haiku\n规划: opus\n审查: sonnet（xhigh）\n测试: sonnet\n<!-- wukong:models:end -->\n',
                                              encoding='utf-8')
            with mock.patch.dict(os.environ, {'HOME': home}), mock.patch.object(Path, 'home', return_value=Path(home)):
                os.environ.pop('CLAUDE_CONFIG_DIR', None)
                self.assertEqual(gate.review_role(), '，model 传 sonnet，effort 传 xhigh')
                (config / 'CLAUDE.md').unlink()
                (config / 'CLAUDE.md').symlink_to(config / 'missing')
                self.assertEqual(gate.review_role(), '，model 传 opus，effort 传 high')

if __name__ == '__main__':
    unittest.main()
