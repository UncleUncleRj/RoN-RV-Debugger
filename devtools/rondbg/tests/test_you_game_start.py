"""You play, one level below the daemon: Game.start and Game.stop for the person's own game (and the agent's), on a
temporary user folder and a fake process: the settings it writes and puts back, the run folder, the forced
recording's cfg, and the You hooks' route to the Recorder (docs/you-play.md). The daemon's start ops, which call
Game.start, are tested in test_you_start.py."""
import contextlib
import json
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402
from settings import get_ini  # noqa: E402
from _you_fixtures import P, S  # noqa: E402


# The person's three ini files before a start: rise2.ini, rise.ini, autostart.ini.
RISE2 = b'[RISE OF NATIONS]\r\nFullscreen=1\r\nWindowed Width=2560\r\nSound Enabled=1\r\nSkipIntroMovies=0\r\n'


RISE = b'[RISE OF NATIONS]\r\nAllowLogs=0\r\nSomething=else\r\n'


AUTO = b'[CONTROL]\r\nUSEAUTOSTART=0\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\nmapsizes=Tiny\r\n'


# -- Game.start against a temporary user folder and a fake process ------------------------------------------------
class AgentRpc:
    """The agent's rpc as Game.start calls it: records the early opts, the installed cfg and the jobs."""
    def __init__(self):
        self.early_opts = None
        self.cfg = None

    def early(self, opts):
        self.early_opts = opts
        return {'base': '0x400000', 'size': 1, 'quiet': opts.get('quiet')}

    def install(self, cfg):
        self.cfg = cfg
        return {'base': '0x400000', 'size': 0x1000}

    def status(self):
        return {'frame': 0, 'playing': 0, 'flips': 0}

    def job(self, kind, args, deadline_ms):
        self.jobs = getattr(self, 'jobs', []) + [kind]
        return {'closed': True}


class FakeDev:
    """Frida's local device: spawn records the arguments and gives a fake pid; resume does nothing."""
    def spawn(self, exe, argv=None, cwd=None):
        self.argv = argv
        return 4321

    def resume(self, pid):
        pass


class GameHarness:
    """Game.start/stop with the user folder, the state and the run folders in a temp dir; no process, no Frida."""
    def __init__(self, tc):
        self.root = Path(tempfile.mkdtemp(prefix='you-start-'))
        tc.addCleanup(shutil.rmtree, str(self.root), True)
        self.user = self.root / 'user'
        self.user.mkdir()
        (self.user / 'rise2.ini').write_bytes(RISE2)
        (self.user / 'rise.ini').write_bytes(RISE)
        (self.user / 'autostart.ini').write_bytes(AUTO)
        self.alive = {'on': True}
        state = self.root / 'state'
        state.mkdir()
        stack = contextlib.ExitStack()
        tc.addCleanup(stack.close)
        for name, value in (('USER_DIR', self.user), ('BACKUP_DIR', state / 'backup'), ('MARKER', state / 'restore.json'),
                            ('runs_root', lambda: self.root / 'runs'), ('coexistence_guard', lambda foreign=True: None),
                            ('current_variant', lambda: ('0' * 64, 'stock')), ('cap_dll', lambda: None)):
            stack.enter_context(mock.patch.object(game, name, value))
        stack.enter_context(mock.patch.object(game.frida, 'get_local_device', FakeDev))
        for name, fn in (('alive', lambda pid: self.alive['on']), ('main_window', lambda pid: None),
                         ('kill', lambda pid: self.alive.update(on=False)), ('wait_exit', lambda pid, s=0: True),
                         ('game_running', lambda pid: False), ('post_close', lambda w: None)):
            stack.enter_context(mock.patch.object(game.winproc, name, fn))
        self.rpc = AgentRpc()

        def load_agent(g, pid):
            g.rpc = self.rpc
        stack.enter_context(mock.patch.object(game.Game, '_load_agent', load_agent))
        stack.enter_context(mock.patch.object(game.Game, '_watch_start', lambda g, pid, t0, dl: ('ok', 0.1)))

    def game(self):
        return game.Game(S, lambda: P)


class YouGameStartTest(unittest.TestCase):
    """Game.start and Game.stop on GameHarness, for the person's game and the agent's."""
    def test_you_start_writes_person_settings(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, overrides={'mapsizes': 'Small'}, player='you', recording=True)
        self.assertEqual((h.user / 'rise2.ini').read_bytes(), RISE2)        # their display and sound settings
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'AllowLogs'), '1')
        rec_dir = g.run / 'recording'
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'), str(rec_dir))
        self.assertTrue(rec_dir.is_dir())
        o = h.rpc.early_opts
        self.assertEqual((o['headless'], o['quiet'], o['you']), (False, False, True))
        self.assertFalse(g.headless['on'])
        self.assertFalse(g.mute_host)
        self.assertEqual((g.info['player'], g.info['recording']), ('you', True))
        self.assertTrue(g.info['logs'])
        self.assertIn('you', h.rpc.cfg)

    def test_you_start_restores_settings(self):
        h = GameHarness(self)
        g = h.game()
        ended = []
        g.on_end = ended.append
        g.start(autostart_on=True, player='you')
        self.assertNotEqual((h.user / 'rise.ini').read_bytes(), RISE)
        g.stop()
        for name, data in (('rise.ini', RISE), ('rise2.ini', RISE2), ('autostart.ini', AUTO)):
            self.assertEqual((h.user / name).read_bytes(), data, name)
        self.assertEqual(ended, ['stop'])                       # the daemon's Recorder finishes once
        g.stop()
        self.assertEqual(ended, ['stop'])
        info = json.loads((g.run / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(info['player'], 'you')

    def test_the_persons_own_changes_stay(self):
        # options they change in their own game (the game writes them) are theirs: only the start's keys go back
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, player='you')
        r2 = b'[RISE OF NATIONS]\r\nFullscreen=0\r\nWindowed Width=1280\r\n'
        (h.user / 'rise2.ini').write_bytes(r2)
        (h.user / 'rise.ini').write_bytes((h.user / 'rise.ini').read_bytes() + b'Volume=3\r\n')
        g.stop()
        self.assertEqual((h.user / 'rise2.ini').read_bytes(), r2)
        self.assertEqual((h.user / 'rise.ini').read_bytes(), RISE + b'Volume=3\r\n')
        self.assertEqual((h.user / 'autostart.ini').read_bytes(), AUTO)

    def test_reveal_rise2_goes_back(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, player='you', reveal=True)
        g.stop()
        self.assertEqual((h.user / 'rise2.ini').read_bytes(), RISE2)

    def test_a_run_path_the_code_page_cannot_hold(self):
        h = GameHarness(self)
        g = h.game()

        def no_bytes(text):
            raise UnicodeEncodeError('mbcs', text, 0, 1, 'no bytes for it')
        with mock.patch.object(game, 'ini_value', no_bytes), \
                mock.patch.object(game.winproc, 'short_path', lambda p: None):
            g.start(autostart_on=True, player='you', recording=True)
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'AllowLogs'), '1')
        self.assertIsNone(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'))
        self.assertFalse((g.run / 'recording').exists())
        self.assertNotIn('record_dir', g.info)
        self.assertIn('Recorded Games folder', g.info['record_dir_note'])

    def test_the_short_path_when_the_long_one_cannot_be_written(self):
        h = GameHarness(self)
        g = h.game()
        real = game.ini_value

        def short_only(text):
            if text != 'C:\\RUNS~1\\RECORD~1':
                raise UnicodeEncodeError('mbcs', text, 0, 1, 'no bytes for it')
            return real(text)
        with mock.patch.object(game, 'ini_value', short_only), \
                mock.patch.object(game.winproc, 'short_path', lambda p: 'C:\\RUNS~1\\RECORD~1'):
            g.start(autostart_on=True, player='you', recording=True)
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'), 'C:\\RUNS~1\\RECORD~1')
        self.assertTrue((g.run / 'recording').is_dir())

    def test_stop_closes_the_recording_first(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, player='you')
        order = []
        h.rpc.job = lambda kind, args, ms: (order.append((kind, h.alive['on'])), {'closed': True})[1]
        g.stop()
        self.assertEqual(order, [('you_record_close', True)])       # while the game still runs, before the kill
        self.assertEqual(g.info['recording_closed'], {'closed': True})

    def test_agent_stop_closes_a_recorded_game(self):
        # the Recording switch applies to every start (docs/debug-sessions.md): the agent's recorded game is closed
        # first too; without Recording nothing is asked
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, recording=False)
        g.stop()
        self.assertEqual(getattr(h.rpc, 'jobs', []), [])
        h.alive['on'] = True                                    # the next game's process
        g = h.game()
        g.start(autostart_on=True)
        g.stop()
        self.assertEqual(h.rpc.jobs, ['you_record_close'])

    def test_agent_start_logs_on(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True)
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'AllowLogs'), '1')
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'), str(g.run / 'recording'))
        self.assertEqual((g.info['logs'], g.info['recording'], g.info['player']), (True, True, 'agent'))
        (h.user / 'rise.ini').write_bytes(ri + b'Volume=3\r\n')     # an option the game writes stays, as for You
        g.stop()
        self.assertEqual((h.user / 'rise.ini').read_bytes(), RISE + b'Volume=3\r\n')
        g = h.game()
        g.start(autostart_on=True, recording=False)
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'AllowLogs'), '1')
        self.assertIsNone(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'))
        g.stop()

    def test_message_boxes_one_replacement(self):
        # hooks/headless.js: one replacement of the message boxes for every start (boxHooks): a headless game's is on
        # from early (every box answered), a visible game's from youInstall (answered during a match, shown at the
        # menus)
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True)
        you = h.rpc.cfg['you']
        self.assertEqual((you['player'], you['headless'], you['recordForce']), ('agent', True, True))
        g.stop()
        g = h.game()
        g.start(autostart_on=True, headless=False)
        self.assertEqual((h.rpc.cfg['you']['player'], h.rpc.cfg['you']['headless']), ('agent', False))
        g.stop()
        g = h.game()
        g.start(autostart_on=True, player='you')
        self.assertEqual((h.rpc.cfg['you']['player'], h.rpc.cfg['you']['headless']), ('you', False))
        g.stop()
        src = game.AGENT_SRC
        body = src[src.index('function youInstall(c)'):src.index('// ---- end of You play')]
        self.assertIn('out.msgbox = boxHooks(!!c.headless);', body)
        self.assertNotIn('youMsgboxes', src)
        box = src[src.index('function boxHooks(headless)'):src.index('function headlessWindowHooks(opts)')]
        self.assertEqual(box.count('Interceptor.replace('), 2)
        self.assertEqual(box.count('if (boxHidden()) return popup('), 2)       # in a match: answered, not shown
        self.assertEqual(box.count('popupNote(c, t, null, true);'), 2)         # at the menus: shown, still sent
        self.assertIn('function boxHidden() { return bx.headless || playing() !== 0; }', src)
        hl = src[src.index('function headlessWindowHooks(opts)'):src.index('function headlessInputHooks()')]
        self.assertIn('boxHooks(true);', hl)

    def test_recording_off_writes_no_record_dir(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, player='you', recording=False)
        ri = (h.user / 'rise.ini').read_bytes()
        self.assertEqual(get_ini(ri, 'RISE OF NATIONS', 'AllowLogs'), '1')
        self.assertIsNone(get_ini(ri, 'RISE OF NATIONS', 'RecordGameDirectory'))
        self.assertFalse((g.run / 'recording').exists())
        self.assertFalse(h.rpc.cfg['you']['recordForce'])

    def test_reveal_is_the_only_rise2_write(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True, player='you', reveal=True)
        r2 = (h.user / 'rise2.ini').read_bytes()
        self.assertEqual(get_ini(r2, 'RISE OF NATIONS', 'StartReveal'), '1')
        self.assertEqual(get_ini(r2, 'RISE OF NATIONS', 'SkipIntroMovies'), '0')
        self.assertEqual(get_ini(r2, 'RISE OF NATIONS', 'Fullscreen'), '1')

    def test_agent_start_unchanged(self):
        h = GameHarness(self)
        g = h.game()
        g.start(autostart_on=True)
        r2 = (h.user / 'rise2.ini').read_bytes()
        self.assertEqual(get_ini(r2, 'RISE OF NATIONS', 'Fullscreen'), '0')
        self.assertEqual(get_ini(r2, 'RISE OF NATIONS', 'SkipIntroMovies'), '1')
        o = h.rpc.early_opts
        self.assertEqual((o['headless'], o['quiet'], o['you']), (True, True, False))
        self.assertEqual(h.rpc.cfg['you']['player'], 'agent')          # the session's hooks, every start

    def test_bad_player(self):
        with self.assertRaises(ValueError):
            GameHarness(self).game().start(player='robot')

    def test_run_json_steam_signed_in(self):
        # what SteamAPI_Init returned (rpc early attaches its onLeave when Steam is on; status reads it)
        h = GameHarness(self)
        h.rpc.status = lambda: {'frame': 0, 'playing': 0, 'flips': 0, 'steamInit': True}
        g = h.game()
        g.start(autostart_on=True, steam=True)
        self.assertFalse(h.rpc.early_opts['nosteam'])
        info = json.loads((g.run / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual((info['steam'], info['steam_signed_in']), (True, True))
        g.stop()
        h2 = GameHarness(self)
        g2 = h2.game()
        g2.start(autostart_on=True, steam=True)              # not called yet: not known, then known later
        self.assertIsNone(g2.info['steam_signed_in'])
        h2.rpc.status = lambda: {'frame': 0, 'playing': 0, 'flips': 0, 'steamInit': False}
        g2.status()
        info = json.loads((g2.run / 'run.json').read_text(encoding='utf-8'))
        self.assertIs(info['steam_signed_in'], False)
        g2.stop()
        h3 = GameHarness(self)
        g3 = h3.game()
        g3.start(autostart_on=True, steam=False)
        self.assertTrue(h3.rpc.early_opts['nosteam'])
        self.assertIsNone(g3.info['steam_signed_in'])

    def test_cfg_carries_record_force(self):
        g = game.Game.__new__(game.Game)
        g.sym, g._types_fn, g.mute_host, g.audio_hooks = S, (lambda: P), True, False
        g.player, g.recording, g.owned = 'you', True, True
        you = g.agent_cfg()['you']
        self.assertTrue(you['recordForce'])
        self.assertEqual((you['recordTest'], you['prefs'], you['recordBit']), (0x0058473A, 0x00ECD064, 0x1000000))
        self.assertEqual((you['process'], you['report']), (0x0094A700, 0x00A2E550))
        g.recording = False
        self.assertFalse(g.agent_cfg()['you']['recordForce'])
        g.player, g.owned = 'agent', False
        self.assertNotIn('you', g.agent_cfg())                  # an attached game: no session
        g.owned, g.headless = True, {'on': True}
        self.assertEqual((g.agent_cfg()['you']['player'], g.agent_cfg()['you']['headless']), ('agent', True))

    def test_on_you_routes_messages(self):
        g = game.Game.__new__(game.Game)
        g.events = __import__('collections').deque()
        g.cond = threading.Condition()
        g._init_messages()
        d = Path(tempfile.mkdtemp(prefix='you-ev-'))
        self.addCleanup(shutil.rmtree, str(d), True)
        g._events_file = d / 'events.jsonl'
        got = []
        g.on_you = got.append
        g._on_message({'type': 'send', 'payload': {'type': 'you', 'kind': 'cmd', 'frame': 9, 'hex': '00'}}, None)
        g._on_message({'type': 'send', 'payload': {'type': 'log', 'src': 'A', 'text': 'hi', 'frame': 9}}, None)
        self.assertTrue(g.drain())
        self.assertEqual([e['type'] for e in got], ['you', 'log'])
        self.assertEqual([e['type'] for e in g.events], ['log'])         # the agent's ring never holds them
        lines = [json.loads(x) for x in g._events_file.read_text(encoding='utf-8').splitlines()]
        self.assertEqual([e['type'] for e in lines], ['you', 'log'])
        g.on_you = None
        g._on_message({'type': 'send', 'payload': {'type': 'you', 'kind': 'match', 'on': True}}, None)   # no Recorder
        self.assertTrue(g.drain())


if __name__ == '__main__':
    unittest.main()
