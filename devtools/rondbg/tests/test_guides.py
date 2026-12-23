import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import guides  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
AGENT = ENGINE.parents[1] / 'agent'         # the real files, only read

PLAY = '''# ronplay
top line
## start
- first
## keys (row names; `key`)
- V trains
- oil key
## defend
- ring the alarm
## the person's lessons (their words; newest last)
- old lesson

'''
STRATEGY = '''## opening
- farms
## defend
- towers
## nation Romans
- Oil wells
'''


class FolderCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.write('ronplay.md', PLAY)
        self.write('strategy.md', STRATEGY)

    def write(self, name, text, end='\r\n'):
        (Path(self.dir) / name).write_bytes(text.replace('\n', end).encode('utf-8'))

    def raw(self):
        return (Path(self.dir) / 'ronplay.md').read_bytes()


class FolderTest(FolderCase):
    def folder(self, cwd, env=None):
        with mock.patch.dict(os.environ):
            os.environ.pop('RVDBG_GUIDES', None)
            if env:
                os.environ['RVDBG_GUIDES'] = env
            return guides.folder(cwd)

    def test_the_setting_then_the_callers_folder_then_the_repo(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(self.folder(empty, env=self.dir), self.dir)
            self.assertEqual(self.folder(self.dir, env=empty), self.dir)
            self.assertEqual(Path(self.folder(empty)), AGENT)

    def test_never_the_engines_own_ronplay(self):
        self.assertTrue((ENGINE / 'ronplay.md').is_file())
        self.assertEqual(Path(self.folder(str(ENGINE))), AGENT)

    def test_none_is_quiet(self):
        self.assertIsNone(guides.section(None, 'opening'))
        self.assertEqual((guides.sections(None), guides.lessons(None), guides.find(None, 'oil')), ({}, '', []))
        with self.assertRaisesRegex(ValueError, '^no ronplay.md found$'):
            guides.add_lesson(None, 'x')


class SectionTest(FolderCase):
    def test_start_of_the_heading_before_a_part_of_it(self):
        self.assertEqual(guides.section(self.dir, 'KEYS'), '- V trains\n- oil key')
        self.assertEqual(guides.section(self.dir, 'romans'), '- Oil wells')
        self.assertIsNone(guides.section(self.dir, 'nation Greeks'))
        self.assertIsNone(guides.section(self.dir, ' '))

    def test_the_file_before_the_heading(self):
        self.assertEqual(guides.section(self.dir, 'defend'), '- ring the alarm')
        self.assertEqual(guides.section(self.dir, 'strategy.md > defend'), '- towers')
        self.assertEqual(guides.section(self.dir, 'Strategy>defend'), '- towers')
        self.assertEqual(guides.places(self.dir, 'defend'), ['ronplay.md > defend', 'strategy.md > defend'])

    def test_a_files_head(self):
        self.assertEqual(guides.section(self.dir, 'ronplay.md'), '# ronplay\ntop line')

    def test_cut_at_a_line_end(self):
        self.assertEqual(guides.section(self.dir, 'keys', cap=15),
                         '- V trains\n(cut: 10 more characters; find narrows it)')

    def test_sections(self):
        self.assertEqual(guides.sections(self.dir), {
            'ronplay.md': ['start', 'keys', 'defend', "the person's lessons"],
            'strategy.md': ['opening', 'defend', 'nation Romans']})

    def test_find(self):
        self.assertEqual(guides.find(self.dir, 'OIL'),
                         ['ronplay.md > keys: - oil key', 'strategy.md > nation Romans: - Oil wells'])
        self.assertEqual(guides.find(self.dir, '^top|farms$'),
                         ['ronplay.md: top line', 'strategy.md > opening: - farms'])
        self.assertEqual(guides.find(self.dir, 'words; newest last)'),        # not a regular expression
                         ["ronplay.md > the person's lessons: ## the person's lessons (their words; newest last)"])
        self.assertEqual(guides.find(self.dir, 'oil', cap=40), ['ronplay.md > keys: - oil key', '(1 more)'])
        self.assertEqual(guides.find(self.dir, 'oil', cap=20), ['ronplay.md > keys...', '(1 more)'])
        self.assertEqual((guides.find(self.dir, 'zebra'), guides.find(self.dir, '')), ([], []))


class RealFilesTest(unittest.TestCase):
    def test_the_sections_a_match_asks_for(self):
        for name, words in (('nation Americans', 'powers:'), ('opening', 'Citizens'), ('keys', 'VILLAGE_PEASANT')):
            self.assertIn(words, guides.section(AGENT, name), name)
        self.assertGreater(len(guides.lessons(AGENT)), 1000)
        self.assertTrue(any('Oil' in line for line in guides.find(AGENT, 'oil')))
        self.assertEqual(list(guides.sections(AGENT)), list(guides.FILES))

    def test_every_heading_is_reached(self):
        for file, heads in guides.sections(AGENT).items():
            for head in heads:
                self.assertEqual(guides.places(AGENT, '%s > %s' % (file, head))[0], '%s > %s' % (file, head))


class LessonTest(FolderCase):
    def test_the_last_line_of_the_section(self):
        self.assertEqual(guides.lessons(self.dir), '- old lesson')
        self.assertEqual(guides.add_lesson(self.dir, '  never  sell\nmetal é '), '- never sell metal é')
        self.assertEqual(self.raw(), PLAY.replace('- old lesson\n', '- old lesson\n- never sell metal é\n')
                         .replace('\n', '\r\n').encode('utf-8'))
        self.assertEqual(guides.lessons(self.dir), '- old lesson\n- never sell metal é')

    def test_sections_after_it_stay(self):
        self.write('ronplay.md', PLAY + '## more\n- x\n', end='\n')
        guides.add_lesson(self.dir, 'new')
        self.assertEqual(self.raw().decode(), PLAY.replace('- old lesson\n', '- old lesson\n- new\n') + '## more\n- x\n')

    def test_a_file_without_a_last_line_end(self):
        self.write('ronplay.md', PLAY.rstrip())
        guides.add_lesson(self.dir, 'new')
        self.assertTrue(self.raw().endswith(b'\r\n- old lesson\r\n- new\r\n'))

    def test_the_section_is_made(self):
        for text in ('# ronplay\n', '# ronplay'):
            self.write('ronplay.md', text + '\n## start\n- a')
            guides.add_lesson(self.dir, 'new')
            self.assertTrue(self.raw().endswith(b"- a\r\n\r\n## the person's lessons\r\n- new\r\n"), self.raw())

    def test_one_line_of_300_characters_written_once(self):
        line = guides.add_lesson(self.dir, 'x' * 400)
        self.assertEqual(len(line), 300)
        self.assertEqual(guides.add_lesson(self.dir, '- old lesson'), '- old lesson')
        self.assertEqual(self.raw().count(b'- old lesson'), 1)
        with self.assertRaisesRegex(ValueError, 'empty'):
            guides.add_lesson(self.dir, ' \n')

    def test_a_file_that_cannot_be_written_is_a_reason(self):
        with mock.patch.object(guides, '_write_atomic', side_effect=PermissionError(13, 'Permission denied')):
            with self.assertRaisesRegex(ValueError, 'cannot be written: Permission denied'):
                guides.add_lesson(self.dir, 'new')


if __name__ == '__main__':
    unittest.main()
