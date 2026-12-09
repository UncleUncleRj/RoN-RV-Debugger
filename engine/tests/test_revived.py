"""The RoN: Revived switch (docs/revived-switch.md): RON Revived on or off in <game>\\plugins\\load-order.txt, the
switch's state, and the goodbye's chat lines."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

import revived  # noqa: E402

REVIVED_INI = '[Plugin]\nName=RON Revived\nVersion=2026.12.08\nFolder=RON Revived\n'


class EditOrder(unittest.TestCase):
    def test_edit_off_keeps_the_rest(self):
        t = '﻿# Load order\r\nOther\r\nron revived\r\n-Spare'
        self.assertEqual(revived.edit_order(t, 'RON Revived', False),
                         '﻿# Load order\r\nOther\r\n-ron revived\r\n-Spare')

    def test_edit_on_and_duplicates(self):
        self.assertEqual(revived.edit_order('-RON Revived\n-RON Revived\n', 'RON Revived', True),
                         'RON Revived\n-RON Revived\n')

    def test_edit_missing_line(self):
        self.assertEqual(revived.edit_order('# h\r\nOther', 'RON Revived', False), '# h\r\nOther\r\n-RON Revived\r\n')
        self.assertEqual(revived.edit_order('# h\r\nOther', 'RON Revived', True), '# h\r\nOther')

    def test_edit_lf_file_stays_lf(self):
        self.assertEqual(revived.edit_order('# h\nRON Revived\nOther\n', 'RON Revived', False),
                         '# h\n-RON Revived\nOther\n')

    def test_edit_comment_naming_the_plugin_is_left(self):
        self.assertEqual(revived.edit_order('# RON Revived\nRON Revived\n', 'RON Revived', False),
                         '# RON Revived\n-RON Revived\n')

    def test_edit_already_as_asked(self):
        t = '# h\r\n-RON Revived\r\n'
        self.assertEqual(revived.edit_order(t, 'RON Revived', False), t)


class GameFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name) / 'Rise of Nations'
        self.plugins = self.game / 'plugins'
        self.plugins.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def install(self, stem='RON Revived', ini=REVIVED_INI, loader=True):
        (self.plugins / (stem + '.dll')).write_bytes(b'MZ')
        if ini is not None:
            (self.plugins / (stem + '.ini')).write_text(ini, encoding='utf-8')
        if loader:
            (self.game / 'shfolder.dll').write_bytes(b'MZ')

    @property
    def order(self):
        return self.plugins / 'load-order.txt'


class SetOn(GameFolder):
    def test_set_on_without_file(self):
        self.install()
        got = revived.set_on(self.game, True)
        self.assertEqual(got, {'plugin': 'RON Revived', 'on': True, 'changed': False})
        self.assertFalse(self.order.exists())
        got = revived.set_on(self.game, False)
        self.assertEqual(got, {'plugin': 'RON Revived', 'on': False, 'changed': True})
        self.assertEqual(self.order.read_bytes(), (revived.HEADER + '\r\n-RON Revived\r\n').encode('utf-8'))

    def test_set_on_unchanged(self):
        self.install()
        data = b'# h\nRON Revived\n'
        self.order.write_bytes(data)
        os.utime(self.order, (1_000_000_000, 1_000_000_000))
        got = revived.set_on(self.game, True)
        self.assertFalse(got['changed'])
        self.assertEqual(self.order.read_bytes(), data)
        self.assertEqual(self.order.stat().st_mtime, 1_000_000_000)

    def test_set_on_keeps_bom_and_crlf(self):
        self.install()
        self.order.write_bytes(b'\xef\xbb\xbf# h\r\nOther\r\nRON Revived\r\n')
        revived.set_on(self.game, False)
        self.assertEqual(self.order.read_bytes(), b'\xef\xbb\xbf# h\r\nOther\r\n-RON Revived\r\n')
        self.assertFalse((self.plugins / 'load-order.txt.tmp').exists())

    def test_set_on_refused_without_loader(self):
        self.install(loader=False)
        with self.assertRaises(RuntimeError) as cm:
            revived.set_on(self.game, False)
        self.assertIn('shfolder.dll', str(cm.exception))
        self.assertFalse(self.order.exists())


class State(GameFolder):
    def test_state_nothing_installed(self):
        self.assertEqual(revived.state(self.game), {'installed': False, 'available': False, 'reason': None,
                                                    'plugin': None, 'on': None})

    def test_state_without_loader(self):
        self.install(loader=False)
        st = revived.state(self.game)
        self.assertEqual((st['installed'], st['available'], st['plugin']), (True, False, 'RON Revived'))
        self.assertEqual(st['reason'], 'The plugin loader (shfolder.dll) is not installed')

    def test_state_winmm_build(self):
        (self.game / 'winmm.dll').write_bytes(b'MZ')
        (self.game / 'ron_camera.ini').write_text('[qol]\n', encoding='utf-8')
        st = revived.state(self.game)
        self.assertEqual((st['installed'], st['available']), (True, False))
        self.assertEqual(st['reason'], 'The older RON Revived build (winmm.dll) has no on/off switch')

    def test_state_plugin_with_loader(self):
        self.install()
        self.order.write_text('# h\nOther\n-RON Revived\n', encoding='utf-8')
        self.assertEqual(revived.state(self.game), {'installed': True, 'available': True, 'reason': None,
                                                    'plugin': 'RON Revived', 'on': False})
        self.order.write_text('# h\nOther\n', encoding='utf-8')
        self.assertTrue(revived.state(self.game)['on'])     # not listed: the loader appends it, turned on

    def test_plugin_id_by_ini_name(self):
        self.install(stem='Revived2', ini='[Plugin]\nName=ron revived\n')
        (self.plugins / 'Other.dll').write_bytes(b'MZ')
        (self.plugins / 'Other.ini').write_text('[Plugin]\nName=Other\n', encoding='utf-8')
        self.assertEqual(revived.plugin_id(self.game), 'Revived2')

    def test_plugin_id_none(self):
        self.assertIsNone(revived.plugin_id(self.game))


class Goodbye(unittest.TestCase):
    def test_goodbye_default(self):
        self.assertEqual(revived.goodbye_lines(revived.GOODBYE), [
            'RoN: Revived Debugger - Sorry! I had to force exit the game.',
            'This could be to change a setting, to fix a bug, or some other reason. A human likely chose to do '
            'this. Take care!'])

    def test_goodbye_short_stays_one_line(self):
        self.assertEqual(revived.goodbye_lines('  Bye   all!  '), ['Bye all!'])

    def test_goodbye_blank(self):
        self.assertEqual(revived.goodbye_lines('  \n '), [])
        self.assertEqual(revived.goodbye_lines(None), [])

    def test_goodbye_long_sentence_and_long_word(self):
        words = ' '.join(['word%02d' % i for i in range(60)])     # 419 characters, no sentence end
        lines = revived.goodbye_lines(words)
        self.assertTrue(all(len(x) <= 128 for x in lines), lines)
        self.assertEqual(' '.join(lines), words)
        lines = revived.goodbye_lines('x' * 300)
        self.assertEqual([len(x) for x in lines], [128, 128, 44])


if __name__ == '__main__':
    unittest.main()
