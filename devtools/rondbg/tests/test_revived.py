"""The RoN: Revived switch (docs/revived-switch.md): RON Revived on or off in <game>\\plugins\\load-order.txt, the
switch's state, and the goodbye's chat lines."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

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
                                                    'plugin': None, 'on': None, 'version': None})

    def test_state_without_loader(self):
        self.install(loader=False)
        st = revived.state(self.game)
        self.assertEqual((st['installed'], st['available'], st['plugin']), (True, False, 'RON Revived'))
        self.assertEqual(st['reason'], 'The plugin loader (shfolder.dll) is not installed')
        self.assertEqual(st['version'], '2026.12.08')

    def test_state_winmm_build(self):
        (self.game / 'winmm.dll').write_bytes(b'MZ')
        (self.game / 'ron_camera.ini').write_text('[qol]\n', encoding='utf-8')
        st = revived.state(self.game)
        self.assertEqual((st['installed'], st['available']), (True, False))
        self.assertEqual(st['reason'], 'The older RON Revived build (winmm.dll) has no on/off switch')
        self.assertIsNone(st['version'])                    # no version resource in this DLL

    def test_state_plugin_with_loader(self):
        self.install()
        self.order.write_text('# h\nOther\n-RON Revived\n', encoding='utf-8')
        self.assertEqual(revived.state(self.game), {'installed': True, 'available': True, 'reason': None,
                                                    'plugin': 'RON Revived', 'on': False, 'version': '2026.12.08'})
        self.order.write_text('# h\nOther\n', encoding='utf-8')
        self.assertTrue(revived.state(self.game)['on'])     # not listed: the loader appends it, turned on

    def test_state_version_from_the_plugins_own_ini(self):
        # the window shows it on the switch while no game runs (the plugins pill needs a running game)
        self.install(stem='Revived2', ini='[Plugin]\nName=RON Revived\nVersion=  2026.12.09  \n')
        self.assertEqual(revived.state(self.game)['version'], '2026.12.09')
        (self.plugins / 'Revived2.ini').write_text('[Plugin]\nName=RON Revived\n', encoding='utf-8')
        self.assertIsNone(revived.state(self.game)['version'])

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


class FakeRpc:
    def __init__(self, st):
        self.st = st

    def status(self):
        return dict(self.st)


class FakeGame:
    def __init__(self, st):
        self.rpc = FakeRpc(st)
        self.run = Path('run-1')

    def alive(self):
        return True

    def needs_stop(self):
        return True


SINGLE = {'playing': True, 'mp': False, 'gameType': 1, 'frame': 10}
MULTI = {'playing': True, 'mp': True, 'gameType': 2, 'frame': 10}
LOBBY = {'playing': False, 'mp': False, 'gameType': 2, 'frame': 0}


class DaemonSwitch(GameFolder):
    """Daemon.set_revived / revived_status with a fake game; the restart and the chat are stood in for."""
    S = P = None

    @classmethod
    def setUpClass(cls):
        from common import MAP, PDB
        from pdbtypes import PdbTypes
        from symbols import Symbols
        cls.S, cls.P = Symbols.load(MAP), PdbTypes.load(PDB)

    def setUp(self):
        super().setUp()
        import common
        from daemon import Daemon
        self.install()
        (self.plugins / 'load-order.txt').write_text('# h\nRON Revived\n', encoding='utf-8')
        self.patches = [mock.patch.object(common, 'GAME', self.game),
                        mock.patch.object(revived, 'GOODBYE_GAP_S', 0),
                        mock.patch.object(revived, 'GOODBYE_RETRY_S', 0.3)]
        for p in self.patches:
            p.start()
        self.d = Daemon(sym=self.S, types=self.P)
        self.calls = []
        self.d.op_restart = lambda: self.calls.append(('restart',)) or {'lines': ['restarted']}
        self.d.op_menu = lambda **kw: self.calls.append(('menu', kw)) or {'lines': ['menu']}
        self.d.op_chat = lambda text, to='all': self.calls.append(('keys', text)) or {'sent': True, 'lines': []}
        self.d._chat_command = lambda g, text, to: self.calls.append(('command', text)) or 'said'

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        super().tearDown()

    def wait(self):
        for t in [t for t in threading.enumerate() if t.name == 'viewer-revived']:
            t.join(10)

    def messages(self):
        return [m['text'] for m in self.d.inbox.take() if m.get('kind') == 'revived']

    def on_disk(self):
        return revived.state(self.game)['on']

    def test_write_without_game(self):
        got = self.d.set_revived(False, 'write')
        self.assertEqual((got['on'], got['changed'], got['action']), (False, True, 'write'))
        self.assertFalse(self.on_disk())
        self.assertEqual(self.messages(), ['The person turned RoN: Revived off for the next start '
                                           '(plugins\\load-order.txt).'])

    def test_write_with_game_says_it_keeps_running(self):
        self.d.game = FakeGame(SINGLE)
        self.d.set_revived(False, 'write')
        self.assertEqual(self.messages(), ['The person turned RoN: Revived off for the next start '
                                           '(plugins\\load-order.txt). The running game is unchanged until it '
                                           'restarts.'])
        self.assertEqual(self.calls, [])

    def test_restart_needs_game(self):
        with self.assertRaises(ValueError):
            self.d.set_revived(False, 'restart')
        self.assertTrue(self.on_disk())

    def test_bad_action(self):
        with self.assertRaises(ValueError):
            self.d.set_revived(False, 'later')

    def test_restart_busy_refused(self):
        self.d.game = FakeGame(SINGLE)
        self.d.busy = 'restart'
        with self.assertRaises(RuntimeError):
            self.d.set_revived(False, 'restart')
        self.assertTrue(self.on_disk())

    def test_restart_single_player(self):
        self.d.game = FakeGame(SINGLE)
        self.d.last_start = {'autostart': True}
        got = self.d.set_revived(False, 'restart', goodbye='never sent offline')
        self.assertEqual(got['started'], 'revived')
        self.wait()
        self.assertFalse(self.on_disk())
        self.assertEqual(self.calls, [('restart',)])
        self.assertIsNone(self.d.busy)
        self.assertEqual(self.messages(), ['Pressed Apply & Restart: RoN: Revived is turned off and the game '
                                           'restarts. Wait for it (rvdbg status), then carry on.'])

    def test_restart_multiplayer_says_goodbye_then_restarts(self):
        self.d.game = FakeGame(MULTI)
        self.d.last_start = {'menu': True}
        self.d.set_revived(False, 'restart', goodbye=revived.GOODBYE)
        self.wait()
        self.assertEqual(self.calls, [('command', revived.goodbye_lines(revived.GOODBYE)[0]),
                                      ('command', revived.goodbye_lines(revived.GOODBYE)[1]), ('restart',)])
        self.assertIn('after a goodbye in the chat', self.messages()[0])

    def test_goodbye_in_match_guards_chat_prefix(self):
        # a line starting with a chat mode or command character (: @ * ! ; /) would go to another audience or be
        # read as a command: a leading space, as op_chat adds
        self.d.game = FakeGame(MULTI)
        self.d.last_start = {'menu': True}
        self.d.set_revived(False, 'restart', goodbye=':) Sorry all')
        self.wait()
        self.assertEqual(self.calls, [('command', ' :) Sorry all'), ('restart',)])

    def test_goodbye_in_match_recorded(self):
        # each line said in a match is in the action log, as op_chat's lines are
        self.d.game = FakeGame(MULTI)
        self.d.last_start = {'menu': True}
        rec = []
        self.d._record = lambda kind, args, result, t0, frame: rec.append((kind, args))
        self.d._frame_now = lambda: 7
        self.d.set_revived(False, 'restart', goodbye='Bye all!')
        self.wait()
        self.assertEqual([r for r in rec if r[0] == 'chat_send'],
                         [('chat_send', {'text': 'Bye all!', 'to': 'all', 'how': 'command'})])

    def test_goodbye_in_the_room_typed(self):
        self.d.game = FakeGame(LOBBY)
        self.d.online = True
        self.d.last_start = {'online': True}
        with mock.patch('ctw.modal_window', return_value=('SetupWin', 1)):
            self.d.set_revived(True, 'restart', goodbye='Bye all!')
            self.wait()
        self.assertEqual(self.calls, [('keys', 'Bye all!'), ('restart',)])

    def test_goodbye_outside_room_skipped(self):
        self.d.game = FakeGame(LOBBY)
        self.d.online = True
        self.d.last_start = {'online': True}
        with mock.patch('ctw.modal_window', return_value=('TopMenu', 1)):
            self.d.set_revived(False, 'restart', goodbye='Bye all!')
            self.wait()
        self.assertEqual(self.calls, [('restart',)])
        self.assertTrue(any('not in the game\'s setup room' in m for m in self.messages()))

    def test_goodbye_flood_retried_then_given_up(self):
        self.d.game = FakeGame(MULTI)
        self.d.last_start = {'menu': True}
        tries = []

        def refuse(g, text, to):
            tries.append(text)
            raise RuntimeError('chat refused: the game did not send it (its flood check: wait a few seconds)')
        self.d._chat_command = refuse
        self.d.set_revived(False, 'restart', goodbye='One line.')
        self.wait()
        self.assertGreater(len(tries), 1)
        self.assertEqual(self.calls, [('restart',)])
        self.assertTrue(any(m.startswith('Apply & Restart: the goodbye') for m in self.messages()))

    def test_no_last_start_opens_the_menu(self):
        self.d.game = FakeGame(SINGLE)
        self.d.player = 'you'
        self.d.set_revived(False, 'restart')
        self.wait()
        self.assertEqual(self.calls, [('menu', {'player': 'you'})])

    def test_restart_failure_clears_busy(self):
        self.d.game = FakeGame(SINGLE)
        self.d.last_start = {'autostart': True}

        def boom():
            raise RuntimeError('the game did not start')
        self.d.op_restart = boom
        self.d.set_revived(False, 'restart')
        self.wait()
        self.assertIsNone(self.d.busy)
        self.assertFalse(self.on_disk())
        self.assertIn('Apply & Restart: the game did not start', self.messages())

    def test_status(self):
        st = self.d.revived_status()
        self.assertEqual((st['available'], st['on'], st['loaded'], st['pending'], st['multiplayer']),
                         (True, True, None, False, False))
        self.assertEqual(st['goodbye'], revived.GOODBYE)
        mods_info = {'plugins': [{'name': 'RON Revived'}]}
        self.d.set_revived(False, 'write')
        st = self.d.revived_status(SINGLE, mods_info)
        self.assertEqual((st['on'], st['loaded'], st['pending']), (False, True, True))
        self.assertTrue(self.d.revived_status(MULTI, {'plugins': []})['multiplayer'])


if __name__ == '__main__':
    unittest.main()
