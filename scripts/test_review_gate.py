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


class ReviewGateTest(unittest.TestCase):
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

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True)

    def decide(self, entries, **extra):
        self.transcript.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in entries) + '\n', encoding='utf-8')
        return gate.decide(dict({'transcript_path': str(self.transcript), 'cwd': str(self.repo)}, **extra))

    def add_feature(self):
        (self.repo / 'cart.js').write_text(
            'export function total(items) {\n  return 0;\n}\n\nexport function discount(sum) {\n  return sum >= 100 ? 10 : 0;\n}\n',
            encoding='utf-8')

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


if __name__ == '__main__':
    unittest.main()
