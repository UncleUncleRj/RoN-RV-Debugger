"""Tests for tools/pull_lessons.py, which pulls the workspace's lessons and tips into agent\\.

    python -P -E tests/build/test_pull_lessons.py

The merge cases in notes_merge_cases.json are shared with the host's NotesMergeTests (C#), which runs the same merge
into the workspace at program start.
"""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / 'tools' / 'pull_lessons.py'
CASES = Path(__file__).resolve().parent / 'notes_merge_cases.json'

spec = importlib.util.spec_from_file_location('pull_lessons', SCRIPT)
pull_lessons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pull_lessons)

TEMPLATE = ('# ronplay\r\nRead before a match.\r\n\r\n## build\r\n- one Tower per city\r\n\r\n'
            '## the person\'s lessons (newest last)\r\n')


def crlf(lines):
    return ''.join(line + '\r\n' for line in lines)


class MergeCases(unittest.TestCase):
    def test_shared_cases(self):
        cases = json.loads(CASES.read_text(encoding='utf-8'))['cases']
        self.assertGreaterEqual(len(cases), 10)
        for case in cases:
            with self.subTest(case['name']):
                base = None if case['base'] is None else crlf(case['base'])
                merged, _ = pull_lessons.merge(crlf(case['target']), crlf(case['workspace']), base, case['skip'])
                self.assertEqual(crlf(case['expected']), merged)

    def test_line_endings_and_the_last_newline_are_the_targets(self):
        merged, added = pull_lessons.merge('## a\n- x', '## a\r\n- x\r\n- y\r\n')
        self.assertEqual('## a\n- x\n- y', merged)
        self.assertEqual([('## a', '- y')], added)

    def test_nothing_added_returns_the_target_unchanged(self):
        target = '## a\r\n- x  \r\n'
        self.assertEqual((target, []), pull_lessons.merge(target, '## a\r\n- x\r\n'))


class Pull(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.template, self.ws = root / 'agent', root / 'ws'
        self.template.mkdir()
        self.ws.mkdir()
        (self.template / 'manifest.json').write_text(json.dumps({'version': '1', 'owned': [], 'seeded': [],
                                                                 'merged': ['ronplay.md']}), encoding='utf-8')
        (self.template / 'ronplay.md').write_bytes(TEMPLATE.encode('utf-8'))
        self.workspace_file(TEMPLATE.replace('- one Tower per city\r\n',
                                             '- one Tower per city\r\n- Wire: idle Scholars -> stop endless\r\n')
                            + '- ! correction: fight to the last man\r\n- learn: Market early\r\n')

    def tearDown(self):
        self.tmp.cleanup()

    def workspace_file(self, text):
        (self.ws / 'ronplay.md').write_bytes(text.encode('utf-8'))

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pull_lessons.main(['--workspace', str(self.ws), '--template', str(self.template), *args])
        return code, out.getvalue()

    def read(self, path):
        return path.read_bytes().decode('utf-8')

    def test_pull_puts_each_line_in_its_section_and_records_it(self):
        code, out = self.run_main()
        self.assertEqual(0, code, out)
        self.assertIn('pulled 3 (build 1, the person\'s lessons 2)', out)
        text = self.read(self.template / 'ronplay.md')
        self.assertIn('- one Tower per city\r\n- Wire: idle Scholars -> stop endless\r\n\r\n## the', text)
        self.assertTrue(text.endswith('(newest last)\r\n- ! correction: fight to the last man\r\n- learn: Market early\r\n'))
        pulled = self.read(self.ws / '.rvdbg' / 'pulled' / 'ronplay.md.txt').splitlines()
        self.assertEqual(3, len(pulled))

        code, out = self.run_main()     # a second pull finds nothing new
        self.assertEqual(0, code)
        self.assertIn('pulled 0', out)
        self.assertEqual(text, self.read(self.template / 'ronplay.md'))

    def test_check_writes_nothing_and_exits_1(self):
        before = self.read(self.template / 'ronplay.md')
        code, out = self.run_main('--check')
        self.assertEqual(1, code)
        self.assertIn('3 to pull', out)
        self.assertEqual(before, self.read(self.template / 'ronplay.md'))
        self.assertFalse((self.ws / '.rvdbg').exists())

        self.run_main()
        code, out = self.run_main('--check')
        self.assertEqual(0, code, out)

    def test_a_line_deleted_in_the_template_leaves_the_workspace(self):
        self.run_main()
        tpl = self.template / 'ronplay.md'
        tpl.write_bytes(self.read(tpl).replace('- learn: Market early\r\n', '').encode('utf-8'))

        code, out = self.run_main()
        self.assertEqual(0, code, out)
        self.assertIn('removed 1 from the workspace', out)
        self.assertNotIn('Market early', self.read(tpl), 'a deleted line is never pulled back')
        self.assertNotIn('Market early', self.read(self.ws / 'ronplay.md'))
        self.assertIn('fight to the last man', self.read(self.ws / 'ronplay.md'))
        self.assertIn('- learn: Market early', self.read(self.ws / '.rvdbg' / 'removed' / 'ronplay.md.txt'))
        self.assertNotIn('Market early', self.read(self.ws / '.rvdbg' / 'pulled' / 'ronplay.md.txt'))

    def test_old_template_lines_in_the_base_are_not_pulled(self):
        base = self.ws / '.rvdbg' / 'base' / 'ronplay.md'
        base.parent.mkdir(parents=True)
        base.write_bytes(TEMPLATE.replace('- one Tower per city', '- an old tip').encode('utf-8'))
        self.workspace_file(self.read(self.ws / 'ronplay.md').replace('- one Tower per city', '- an old tip'))

        self.run_main()
        text = self.read(self.template / 'ronplay.md')
        self.assertNotIn('an old tip', text)
        self.assertIn('Market early', text)

    def test_a_template_line_edited_after_the_first_pull_is_not_pulled_back(self):
        self.run_main()     # no base yet: the pull keeps the template as it stood
        tpl = self.template / 'ronplay.md'
        tpl.write_bytes(self.read(tpl).replace('Read before a match.', 'Read before every match.').encode('utf-8'))

        code, out = self.run_main('--check')
        self.assertEqual(0, code, out)
        self.assertNotIn('Read before a match.', self.read(tpl))

    def test_no_workspace_is_nothing_to_pull(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pull_lessons.main(['--workspace', str(self.ws / 'none'), '--template', str(self.template)])
        self.assertEqual(0, code)
        self.assertIn('nothing to pull', out.getvalue())

    def test_the_real_manifest_lists_ronplay_as_merged(self):
        self.assertIn('ronplay.md', pull_lessons.merged_files(REPO / 'agent'))


if __name__ == '__main__':
    unittest.main()
