"""You play: starting the person's own game, the Main Menu start, the forced recording's cfg, the You hooks' route
to the Recorder, and the daemon's wiring of the Recorder (docs/you-play.md; plan Tasks 2-4, 6)."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import common  # noqa: E402
import ctw  # noqa: E402
import controlops  # noqa: E402
import daemon as daemon_mod  # noqa: E402
import eventops  # noqa: E402
import game  # noqa: E402
import recorderops  # noqa: E402
import startops  # noqa: E402
from common import MAP, PDB  # noqa: E402
from controlops import you_start_text  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from rules import PLAY_LOCK_REASON  # noqa: E402
from settings import get_ini  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)

RISE2 = b'[RISE OF NATIONS]\r\nFullscreen=1\r\nWindowed Width=2560\r\nSound Enabled=1\r\nSkipIntroMovies=0\r\n'
RISE = b'[RISE OF NATIONS]\r\nAllowLogs=0\r\nSomething=else\r\n'
AUTO = b'[CONTROL]\r\nUSEAUTOSTART=0\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\nmapsizes=Tiny\r\n'


# -- Game.start against a temporary user folder and a fake process ------------------------------------------------
class AgentRpc:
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


# -- the daemon's starts ------------------------------------------------------------------------------------------
class StartGame:
    """A game that starts at once and records what it was given."""
    def __init__(self, root, playing=False):
        self.kw = None
        self.pid = 7
        self.run = None
        self.root = root
        self.info = {}
        self.altered = []
        self.owned = True
        self.stopped = False
        self.on_end = None
        self.rpc = types.SimpleNamespace(status=lambda: {'playing': playing, 'mp': False, 'frame': 0},
                                         events_on=lambda on, cfg=None: {}, events_drain=lambda: {})

    def start(self, **kw):
        self.kw = kw
        self.run = Path(tempfile.mkdtemp(dir=self.root))
        return {'pid': 7, 'attempts': [], 'run': str(self.run)}

    def needs_stop(self):
        return not self.stopped

    def alive(self):
        return not self.stopped

    def stop(self, why='stop'):
        self.stopped = True
        if self.on_end:
            self.on_end(why)
        return {'run': self.run.name if self.run else None}


class YouDaemonTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='you-d-')
        self.addCleanup(shutil.rmtree, self.root, True)
        self.games = []

    def daemon(self, playing=False):
        d = Daemon(sym=S, types=P)

        def new_game():
            g = StartGame(self.root, playing)
            g.on_end = lambda why, g=g: d._you_game_ended(g, why)
            self.games.append(g)
            return g
        d.new_game = new_game
        self.begun = []
        d._you_begin = lambda text: self.begun.append(text)
        return d

    def patched_battle(self):
        import battle
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(battle, 'catalog', lambda *a: {}))
        stack.enter_context(mock.patch.object(battle, 'overrides', lambda setup, cat: (
            ['mapsizes=Small'], {'solo': False, 'agent': {'play': 'wire', 'sight': 'engine'}, 'text': 'Small map'})))
        return stack

    def test_you_battle_has_no_automation_no_unpause_no_agent_name(self):
        d = self.daemon()
        with self.patched_battle():
            rep = d.handle({'op': 'battle', 'args': {'setup': {}, 'player': 'you', 'recording': False,
                                                     '_source': 'viewer'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kw = self.games[-1].kw
        self.assertEqual(kw['player'], 'you')
        self.assertFalse(kw['recording'])
        self.assertNotIn('-automation', kw['switches'] or [])
        self.assertNotIn('PLAYER0_NAME', kw['overrides'])
        self.assertTrue(kw['autostart_on'])
        self.assertFalse(d.last_start['unpause'])
        self.assertEqual((d.player, d.recording, d.last_start['player']), ('you', False, 'you'))
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
        self.assertEqual(self.begun, ['new battle: Small map'])
        self.assertEqual(d.last_start['you_setup'], 'new battle: Small map')
        # the agent's battle: as before
        with self.patched_battle():
            rep = d.handle({'op': 'battle', 'args': {'setup': {}, '_source': 'viewer'}})
        kw = self.games[-1].kw
        self.assertIn('-automation', kw['switches'])
        self.assertEqual(kw['overrides']['PLAYER0_NAME'], startops.AGENT_NAME)
        self.assertEqual(d.player, 'agent')

    def test_ctw_you_waits_for_setup_screen_without_clicks(self):
        d = self.daemon()
        d.op_click = mock.Mock(side_effect=AssertionError('clicked'))
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 0x1234)) as wm:
            out = d.op_ctw(player='you', timeout=5)
        self.assertEqual(out['lines'][0], 'Conquer the World: handed over at the campaign screen')
        self.assertEqual(wm.call_args[0][1], ('ConquestSetupWin', 'TopMenu'))
        kw = self.games[-1].kw
        self.assertEqual((kw['next_game'], kw['autostart_on'], kw['player']), (ctw.GAME_TYPE_CTW, False, 'you'))
        self.assertEqual(kw['size'], '1920x1080')           # op_start's default; unused for You (no quiet keys)
        self.assertEqual(len(self.begun), 1)
        self.assertIn('campaign screen', self.begun[0])
        self.assertEqual(d.last_start, {'ctw': None, 'player': 'you', 'recording': True, 'steam': True})

    def test_ctw_you_falls_back_to_main_menu(self):
        d = self.daemon()
        d.op_click = mock.Mock(side_effect=AssertionError('clicked'))
        with mock.patch.object(ctw, 'wait_modal', return_value=('TopMenu', 0x10)):
            out = d.op_ctw(player='you', timeout=5)
        self.assertEqual(out['lines'][0],
                         'Conquer the World: handed over at the main menu (the campaign screen did not open)')
        with mock.patch.object(ctw, 'wait_modal', side_effect=RuntimeError('waited 5 s')):
            out = d.op_ctw(player='you', timeout=5)
        self.assertIn('did not open: waited 5 s', out['lines'][0])
        self.assertEqual(len(self.begun), 2)

    def marker(self, text):
        """A game folder whose plugin loader left plugins\\.start-marker reading `text`; common.GAME points at it."""
        game_dir = Path(tempfile.mkdtemp(dir=self.root))
        (game_dir / 'plugins').mkdir()
        m = game_dir / 'plugins' / '.start-marker'
        m.write_bytes(text)
        self.enterContext(mock.patch.object(common, 'GAME', game_dir))
        return m

    def test_ctw_you_at_a_screen_clears_the_loaders_start_marker(self):
        d = self.daemon()
        d.op_click = mock.Mock(side_effect=AssertionError('clicked'))
        for screen in ('ConquestSetupWin', 'TopMenu'):
            m = self.marker(b'loaded\r\n')
            with mock.patch.object(ctw, 'wait_modal', return_value=(screen, 1)):
                d.op_ctw(player='you', timeout=5)
            self.assertFalse(m.exists(), screen)

    def test_ctw_you_without_a_screen_keeps_the_start_marker(self):
        d = self.daemon()
        m = self.marker(b'loaded\r\n')
        with mock.patch.object(ctw, 'wait_modal', side_effect=RuntimeError('waited 5 s')):
            d.op_ctw(player='you', timeout=5)
        self.assertTrue(m.exists())

    def test_ctw_agent_at_the_setup_screen_clears_the_start_marker(self):
        d = self.daemon()
        made = d.new_game

        def new_game():
            g = made()
            g.job = lambda *a, **kw: None
            g.sym = types.SimpleNamespace(addr=lambda name: 0)
            g.rpc.ctwskip = mock.Mock(side_effect=RuntimeError('stop here'))
            return g
        d.new_game = new_game
        m = self.marker(b'loaded\r\n')
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)), \
                mock.patch.object(ctw, 'nation_tribe', return_value=(20, 'Americans')):
            with self.assertRaisesRegex(RuntimeError, 'stop here'):
                d.op_ctw(nation='Americans', timeout=5)
        self.assertFalse(m.exists())

    def test_ctw_you_game_closed_before_the_screen_still_recorded(self):
        d = self.daemon()

        def closes(g, *a, **kw):
            self.games[-1].stopped = True
            raise RuntimeError('the game closed')
        with mock.patch.object(ctw, 'wait_modal', side_effect=closes):
            out = d.op_ctw(player='you', timeout=5)
        self.assertEqual(out['lines'][0], 'Conquer the World: the game closed before the campaign screen')
        self.assertIsNone(out['handed_over'])
        self.assertEqual(len(self.begun), 1)                # its timeline and summary all the same

    def test_how_it_ended_names_restart_and_new_starts(self):
        d = self.daemon()
        first = {}                      # game -> its first "how it ended" (on_end and op_stop; not op_start's own call)
        d._you_end = lambda how='ended': how != 'ended' and first.setdefault(id(d.game), how)
        with self.patched_battle():
            d.handle({'op': 'battle', 'args': {'setup': {}, 'player': 'you', '_source': 'viewer'}})
            d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
            d.handle({'op': 'battle', 'args': {'setup': {}, 'player': 'you', '_source': 'viewer'}})
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)):
            d.handle({'op': 'ctw', 'args': {'player': 'you', '_source': 'viewer'}})
            d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        d.handle({'op': 'stop', 'args': {'_source': 'viewer'}})
        self.assertEqual(len(self.games), 7)
        self.assertEqual(list(first.values()), [
            'Restart pressed', 'Start new game pressed', 'Start new game pressed', 'Restart pressed',
            'Start new game pressed', 'Restart pressed', 'End pressed'])

    def test_menu_start_locks_play_for_agent(self):
        d = self.daemon(playing=False)
        out = d.handle({'op': 'menu'})
        self.assertTrue(out['ok'], out.get('error'))
        kw = self.games[-1].kw
        self.assertFalse(kw['autostart_on'])
        self.assertEqual(kw['player'], 'agent')
        self.assertEqual((d.play_mode, d.menu_start), ('lmh', True))
        self.assertTrue(d.last_start['menu'])
        self.assertTrue(d.play_locked())
        with self.assertRaises(RuntimeError) as cm:
            d.set_play_mode('wire')
        self.assertEqual(str(cm.exception), PLAY_LOCK_REASON)
        self.assertEqual(self.begun, ['the game at its main menu (Start the Game (Main Menu))'])   # a session too
        # the person's Main Menu start: theirs from the main menu, no lock
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        self.assertEqual(self.games[-1].kw['player'], 'you')
        self.assertFalse(d.play_locked())
        self.assertEqual(len(self.begun), 2)

    def test_restart_keeps_player_and_menu(self):
        d = self.daemon()
        with self.patched_battle():
            d.handle({'op': 'battle', 'args': {'setup': {}, 'player': 'you', 'recording': False, '_source': 'viewer'}})
            rep = d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        kw = self.games[-1].kw
        self.assertEqual((kw['player'], kw['recording']), ('you', False))
        self.assertTrue(self.games[-2].stopped)
        self.assertEqual(self.begun[-1], 'new battle: Small map')     # the Recorder's setup line again
        d.handle({'op': 'menu', 'args': {'_source': 'viewer'}})     # the person's window (a You game still runs)
        d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        self.assertTrue(d.last_start['menu'])
        self.assertEqual((self.games[-1].kw['player'], d.play_mode, d.menu_start), ('agent', 'lmh', True))
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)):
            d.op_ctw(player='you')
            d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        kw = self.games[-1].kw
        self.assertEqual((kw['player'], kw['next_game']), ('you', ctw.GAME_TYPE_CTW))

    def run_button(self, d, *a, **kw):
        d.viewer_button(*a, **kw)
        for t in threading.enumerate():
            if t.name.startswith('viewer-'):
                t.join(10)

    def test_viewer_button_menu_and_player_messages(self):
        d = self.daemon()
        self.run_button(d, 'menu')
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(msgs[0]['kind'], 'menu')
        self.assertIn('at the main menu; Play-by-LMH until a battle starts.', msgs[0]['text'])
        seen_busy = []
        real_menu = d.op_menu
        d.op_menu = lambda **kw: seen_busy.append((d.busy, kw)) or real_menu(**kw)
        self.run_button(d, 'menu', player='you', recording=False)
        self.assertEqual(seen_busy, [('menu', {'player': 'you', 'recording': False, 'steam': True})])
        self.assertFalse(self.games[-1].kw['recording'])
        d.op_menu = real_menu
        d.handle({'op': 'inbox'})
        self.run_button(d, 'menu', player='you', recording=True)
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual([m['kind'] for m in msgs], ['you'])
        run = self.games[-1].run
        self.assertEqual(msgs[0]['text'], you_start_text('the game at its main menu', run, True))
        self.assertTrue(msgs[0]['text'].startswith('The person started the game at its main menu and is playing it '
                                                   'themselves (You play). Hands off: do not act in the game; read '
                                                   'only if they ask. Recording to '))
        with self.patched_battle():
            self.run_button(d, 'battle', setup={}, player='you', recording=False)
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertIn('a new battle (Small map)', msgs[-1]['text'])
        self.assertIn("the game's own recording is off", msgs[-1]['text'])
        with self.assertRaises(ValueError):
            d.viewer_button('menu', player='robot')
        self.assertEqual(controlops.BUTTON_NAMES['menu'], 'Start the Game (Main Menu)')

    # -- Steam on for every start (docs/debug-sessions.md "Steam") -----------------------------------------------
    def every_start(self, d, **extra):
        """Each start op once, for the agent and for the person; -> [(name, the Game.start kw)]."""
        got = []
        with self.patched_battle():
            for player in ('agent', 'you'):
                d.handle({'op': 'start', 'args': dict(extra, autostart=True, player=player)})
                got.append(('start ' + player, self.games[-1].kw))
                d.handle({'op': 'battle', 'args': dict(extra, setup={}, player=player, _source='viewer')})
                got.append(('battle ' + player, self.games[-1].kw))
                d.handle({'op': 'quick_match', 'args': dict(extra, seed=7, player=player, _source='viewer')})
                got.append(('quick ' + player, self.games[-1].kw))
                d.handle({'op': 'menu', 'args': dict(extra, player=player, _source='viewer')})
                got.append(('menu ' + player, self.games[-1].kw))
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)):
            d.handle({'op': 'ctw', 'args': dict(extra, player='you', _source='viewer')})
            got.append(('ctw you', self.games[-1].kw))
            n = len(self.games)
            d.handle({'op': 'ctw', 'args': dict(extra, _source='viewer')})     # the clicks fail on the fake game
            self.assertEqual(len(self.games), n + 1)
            got.append(('ctw agent', self.games[-1].kw))
        return got

    def test_starts_default_steam_on(self):
        d = self.daemon()
        for name, kw in self.every_start(d):
            self.assertIs(kw['steam'], True, name)

    def test_steam_off_passes_through(self):
        d = self.daemon()
        for name, kw in self.every_start(d, steam=False):
            self.assertIs(kw['steam'], False, name)
        # the viewer's buttons carry the window's Start with Steam setting
        for which, kw in (('menu', {}), ('quick', {}), ('ctw', {'nation': 'Americans'})):
            for player in ('agent', 'you'):
                with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)):
                    self.run_button(d, which, player=player, steam=False, **kw)
                self.assertIs(self.games[-1].kw['steam'], False, '%s %s' % (which, player))
        with self.patched_battle():
            self.run_button(d, 'battle', setup={}, steam=False)
        self.assertIs(self.games[-1].kw['steam'], False, 'battle button')
        self.run_button(d, 'menu')
        self.assertIs(self.games[-1].kw['steam'], True, 'the button default')

    def test_online_forces_steam(self):
        d = self.daemon()
        rep = d.handle({'op': 'start', 'args': {'online': True, 'steam': False}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIs(self.games[-1].kw['steam'], True)
        self.assertIs(d.last_start['steam'], True)

    def test_restart_keeps_steam(self):
        d = self.daemon()
        with self.patched_battle():
            for player in ('agent', 'you'):
                d.handle({'op': 'battle', 'args': {'setup': {}, 'player': player, 'steam': False, '_source': 'viewer'}})
                d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
                self.assertIs(self.games[-1].kw['steam'], False, 'battle ' + player)
        d.handle({'op': 'menu', 'args': {'steam': False, '_source': 'viewer'}})
        d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        self.assertIs(self.games[-1].kw['steam'], False, 'menu')
        with mock.patch.object(ctw, 'wait_modal', return_value=('ConquestSetupWin', 1)):
            d.handle({'op': 'ctw', 'args': {'player': 'you', 'steam': False, '_source': 'viewer'}})
            d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
            self.assertIs(self.games[-1].kw['steam'], False, 'ctw you')
            d.handle({'op': 'ctw', 'args': {'steam': False, '_source': 'viewer'}})
            d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
            self.assertIs(self.games[-1].kw['steam'], False, 'ctw agent')
        d.handle({'op': 'menu', 'args': {'_source': 'viewer'}})
        d.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
        self.assertIs(self.games[-1].kw['steam'], True, 'menu, Steam on')

    def test_status_names_steam(self):
        line = Daemon._steam_line
        self.assertEqual(line({'steam': False}, {}), 'steam: off')
        self.assertEqual(line({'steam': True}, {'steamInit': True}), 'steam: on (signed in)')
        self.assertEqual(line({'steam': True}, {'steamInit': False}), 'steam: on (not signed in)')
        self.assertEqual(line({'steam': True}, {}), 'steam: on (sign-in not known yet)')


# -- the Recorder's wiring ----------------------------------------------------------------------------------------
def until(cond, timeout=3.0):
    """Wait for the Recorder's feed thread (RecorderOps._you_feed_loop, recorderops.py)."""
    end = threading.Event()
    for _ in range(int(timeout / 0.01)):
        try:
            if cond():
                return True
        except IndexError:
            pass
        end.wait(0.01)
    raise AssertionError('not reached in %g s' % timeout)


class FakeRecorder:
    made = []

    def __init__(self, run, **kw):
        self.run, self.kw = run, kw
        self.events, self.marks, self.finished, self.started, self.ticks = [], [], [], None, 0
        FakeRecorder.made.append(self)

    def start(self, text):
        self.started = text

    def adopt_early(self):
        self.adopted = True

    def on_event(self, ev):
        self.events.append(ev)

    def mark(self, source='key'):
        self.marks.append(source)
        return 'shot shots\\00012-mark.png'

    def tick(self):
        self.ticks += 1

    def finish(self, how):
        if not self.finished:
            self.finished.append(how)
        return self.run / 'summary.txt'

    def run_info(self):
        return {'player': self.kw.get('player', 'you'), 'recording': self.kw.get('recording'),
                'how_ended': (self.finished or [None])[0]}

    def card(self):
        return {'ended': (self.finished or [None])[0], 'lines': len(self.events), 'run': str(self.run)}


def fake_modules():
    import youplay as real                  # the real LineGate: the daemon's message log throttle
    yp = types.ModuleType('youplay')
    yp.Recorder = FakeRecorder
    yp.LineGate = real.LineGate
    yp.default_plugin_logs = lambda g: {'ron_camera.log': Path(g) / 'x.log'}
    yp.crash_dir = lambda g: Path(g) / 'crash'
    yp.func_namer = lambda sym: (lambda va: None)
    cm = types.ModuleType('commands')
    cm.Decoder = lambda: 'decoder'
    return mock.patch.dict(sys.modules, {'youplay': yp, 'commands': cm})


class WiringTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='you-w-')
        self.addCleanup(shutil.rmtree, self.root, True)
        FakeRecorder.made = []
        p = fake_modules()
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(recorderops, 'YOU_TICK_S', 0.02)
        q.start()
        self.addCleanup(q.stop)

    def daemon(self):
        d = Daemon(sym=S, types=P)
        self.games = []

        def new_game():
            g = StartGame(self.root)
            g.on_you = lambda ev, g=g: d._on_you(g, ev)
            g.on_end = lambda why, g=g: d._you_game_ended(g, why)
            self.games.append(g)

            def start(**kw):
                out = StartGame.start(g, **kw)
                g.on_you({'type': 'you', 'kind': 'match', 'on': False})     # sent before the Recorder exists
                return out
            g.start = start
            return g
        d.new_game = new_game
        d.frames = lambda need=True: None
        return d

    def test_recorder_made_after_you_start_and_fed(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        self.assertEqual(len(FakeRecorder.made), 1)
        rec = FakeRecorder.made[0]
        self.assertIs(d.recorder, rec)
        self.assertEqual(rec.started, 'the game at its main menu (Start the Game (Main Menu))')
        self.assertEqual(rec.run, self.games[-1].run)
        until(lambda: rec.events)
        self.assertEqual(rec.events[0]['kind'], 'match')           # kept until the Recorder existed
        self.assertTrue(rec.kw['recording'])
        self.assertTrue(rec.kw['background'])
        self.games[-1].on_you({'type': 'log', 'text': 'x'})
        until(lambda: rec.events[-1]['type'] == 'log')
        self.assertEqual(rec.events[-1]['type'], 'log')
        for _ in range(200):
            if rec.ticks:
                break
            threading.Event().wait(0.01)
        self.assertGreater(rec.ticks, 0)                         # the 1 s tick thread
        d.op_stop()

    def test_installed_txt_written_at_session_start(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'agent', '_source': 'viewer'}})
        path = self.games[-1].run / 'installed.txt'
        self.assertTrue(path.exists())                          # docs/debug-sessions.md: once, at the start
        data = path.read_bytes()
        self.assertTrue(data.startswith(b'Plugins\r\n'))
        self.assertNotIn(b'\n', data.replace(b'\r\n', b''))     # CRLF only
        self.assertIn(b'Game mods (loaded)', data)
        d.op_stop()

    def test_recorder_gets_the_severe_callbacks(self):
        # docs/debug-sessions.md "Severe problems": the incident's match.txt and installed.txt come from the daemon's
        # readers; _on_severe adds the dump (test_crash, test_dumpwriter: here the game has no process) and tells the
        # agent
        import incident
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'agent', '_source': 'viewer'}})
        kw = d.recorder.kw
        self.assertEqual(kw['on_severe'], d._on_severe)
        self.assertEqual((kw['match_text'], kw['installed_text']), (d.match_text, d.installed_text))
        self.assertEqual(kw['game_log'].parts[-2:], ('Logs', 'gamelog.txt'))
        self.assertEqual(kw['post_line'], d._post_line)          # the message log line (errors on screen)
        self.assertIsNotNone(d._line_gate)
        # the session's Book: the one a crash before the Recorder opened its incident in (test_crash), named at once
        self.assertIs(kw['book'], d._book)
        self.assertEqual(kw['book'].run, self.games[-1].run)
        self.assertTrue(getattr(d.recorder, 'adopted', False))
        book = incident.Book(self.games[-1].run, clock=lambda: 1_800_000_000.0, free_bytes=lambda p: 1 << 40, player='agent')
        inc = book.open('error', 'Something broke', frame=30, game_time='00:02')
        told = []
        d._tell_severe = told.append
        with mock.patch.object(daemon_mod.winproc, 'alive', lambda pid: False):
            d._on_severe(inc)
        self.assertEqual(told, [inc])
        text = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'dump\.txt +not made \(the game had ended\)')
        self.assertRegex(text, r'game\.dmp +not made \(the game had ended\)')
        d.op_stop()

    def test_the_games_thread_never_waits_for_the_recorder(self):
        # Game calls on_you on Frida's message thread, which also delivers RPC replies: a Recorder that reads game
        # memory there waited forever and took the engine with it (live check 2026-12-07)
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rec = d.recorder
        until(lambda: rec.events)
        gate = threading.Event()
        rec.on_event = lambda ev, keep=rec.on_event: (gate.wait(5), keep(ev))
        done = threading.Event()
        threading.Thread(target=lambda: (self.games[-1].on_you({'type': 'log', 'text': 'cmd'}), done.set()),
                         daemon=True).start()
        self.assertTrue(done.wait(1))                              # handed over, not recorded on the caller's thread
        self.assertNotEqual(rec.events[-1].get('text'), 'cmd')
        gate.set()
        until(lambda: rec.events[-1].get('text') == 'cmd')
        d.op_stop()

    def test_the_end_records_what_was_sent_first(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rec = d.recorder
        order = []
        rec.on_event = lambda ev, keep=rec.on_event: (order.append('event'), keep(ev))
        rec.finish = lambda how, keep=rec.finish: (order.append('finish'), keep(how))[1]
        self.games[-1].on_you({'type': 'log', 'text': 'last words'})
        d.handle({'op': 'stop', 'args': {'_source': 'viewer'}})
        self.assertEqual(order[-1], 'finish')
        self.assertIn('last words', [e.get('text') for e in rec.events])

    def test_agent_start_gets_recorder(self):
        import battle
        d = self.daemon()
        with mock.patch.object(battle, 'catalog', lambda *a: {}), \
                mock.patch.object(battle, 'overrides', lambda setup, cat: (
                    ['mapsizes=Small'], {'solo': False, 'agent': None, 'text': 'Small map'})):
            rep = d.handle({'op': 'battle', 'args': {'setup': {}, 'player': 'agent', 'recording': False,
                                                     '_source': 'viewer'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        rec = d.recorder
        self.assertIsNotNone(rec)
        self.assertEqual((rec.kw['player'], rec.kw['recording']), ('agent', False))
        self.assertEqual(self.games[-1].kw['recording'], False)        # the Recording switch, for the agent too
        self.assertEqual(rec.started, 'new battle: Small map')
        until(lambda: rec.events)
        self.assertEqual(rec.events[0]['kind'], 'match')           # kept until the Recorder existed
        d.handle({'op': 'menu', 'args': {'_source': 'viewer'}})
        self.assertEqual(rec.finished, ['Start new game pressed'])
        self.assertEqual(d.recorder.kw['player'], 'agent')
        self.assertEqual(d.recorder.started, 'the game at its main menu (Start the Game (Main Menu))')
        d.op_stop()

    def test_mark_in_agent_game(self):
        d = self.daemon()
        rep = d.handle({'op': 'mark'})
        self.assertEqual(rep['error'], 'no game is being recorded')
        d.handle({'op': 'menu'})
        rep = d.handle({'op': 'mark'})
        self.assertTrue(rep['ok'], rep.get('error'))
        d.handle({'op': 'mark', 'args': {'_source': 'viewer'}})
        self.assertEqual(d.recorder.marks, ['agent', 'button'])
        d.op_stop()
        rep = d.handle({'op': 'mark'})
        self.assertEqual(rep['error'], 'no game is being recorded')

    def test_you_refusals_unchanged_for_agent_player(self):
        d = self.daemon()
        d.handle({'op': 'menu'})                                   # the agent's game, recorded
        self.assertIsNotNone(d.recorder)
        self.assertFalse(d.you_playing())
        rep = d.handle({'op': 'key', 'args': {'key': 'a'}})
        self.assertNotIn('You play', rep.get('error') or '')
        self.assertEqual(d.set_sight('insight')['sight'], 'insight')     # the person's switches still work
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        self.assertTrue(d.you_playing())
        rep = d.handle({'op': 'key', 'args': {'key': 'a'}})
        self.assertIn('You play', rep['error'])
        with self.assertRaises(RuntimeError):
            d.set_sight('engine')
        d.op_stop()

    def test_you_card_only_for_you(self):
        from viewer import ViewerServer
        d = self.daemon()
        d.handle({'op': 'menu'})
        self.assertIsNone(ViewerServer._you_card(d))
        d.op_stop()
        self.assertIsNone(ViewerServer._you_card(d))               # nor once the agent's game ended
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        self.assertIsNotNone(ViewerServer._you_card(d))
        d.op_stop()

    def test_finish_on_end_once(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rec = d.recorder
        rep = d.handle({'op': 'stop', 'args': {'_source': 'viewer'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rec.finished, ['End pressed'])
        self.assertEqual(self.games[-1].info['how_ended'], 'End pressed')
        d.op_shutdown()
        self.assertEqual(rec.finished, ['End pressed'])
        self.assertEqual(d.recorder.card()['ended'], 'End pressed')    # the You card keeps the end

    def test_finish_when_the_game_exits(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rec = d.recorder
        g = self.games[-1]
        g.stopped = True
        g.on_end('game exited: process-terminated')              # Game.finalize from the detach thread
        self.assertEqual(rec.finished, ['the game closed'])
        rep = d.handle({'op': 'battle', 'args': {'setup': {}}})  # the agent may act again once the game is gone
        self.assertNotIn('You play', rep.get('error') or '')

    def test_shutdown_finishes(self):
        d = self.daemon()
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rec = d.recorder
        d.op_shutdown()
        self.assertEqual(rec.finished, ['the debugger closed'])

    def test_mark(self):
        d = self.daemon()
        rep = d.handle({'op': 'mark', 'args': {'_source': 'viewer'}})
        self.assertFalse(rep['ok'])
        d.handle({'op': 'menu', 'args': {'player': 'you', '_source': 'viewer'}})
        rep = d.handle({'op': 'mark', 'args': {'_source': 'viewer'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        d.handle({'op': 'mark', 'args': {'_source': 'host'}})
        d.handle({'op': 'mark'})                                   # the agent may mark (YOU_ALLOWED)
        d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'via': 'key'}})     # the app's mark key
        d.handle({'op': 'mark', 'args': {'via': 'key'}})           # the agent cannot pass for the key
        self.assertEqual(d.recorder.marks, ['button', 'key', 'agent', 'key', 'agent'])
        self.assertIn('shot shots', rep['data']['lines'][1])

    def test_status_line(self):
        d = self.daemon()
        self.assertIsNone(d._you_status_line())
        g = StartGame(self.root, playing=True)
        d.game = g
        d.players = lambda gg: [
            {'player': 1, 'you': True, 'nation': 'Greeks', 'age': 'Classical', 'score': 120, 'pop': 20, 'pop_cap': 50,
             'military': 4, 'cities': 1, 'treasury': {'food': 100, 'timber': 50}, 'per_min': {'food': 180},
             'name': 'Me', 'human': True},
            {'player': 2, 'you': False, 'nation': 'Romans', 'age': 'Ancient', 'score': 90, 'name': 'CPU',
             'human': False, 'treasury': {'food': 999}, 'pop': 30}]
        line = d._you_status_line()
        self.assertTrue(line.startswith('you (player 1, Greeks): Classical age, score 120, population 20 of 50, '
                                        '4 military, 1 cities; food 100 (+180/min)  timber 50'), line)
        self.assertIn('| player 2 CPU (Romans, computer): Ancient age, score 90', line)
        self.assertNotIn('999', line)                              # the others: shared fields only
        g.rpc = types.SimpleNamespace(status=lambda: {'playing': False})
        self.assertIsNone(d._you_status_line())


class YouEventsTest(unittest.TestCase):
    """The You tick feeds the person's events to the Recorder, and the agent's `events` still gets every entry."""
    def setUp(self):
        import events
        self.ev = events
        self.d = Daemon(sym=S, types=P)
        self.batches = [[events.entry('trained', 900, 0, id=5, x=10, y=12, type=7),       # yours
                         events.entry('trained', 900, 1, id=9, x=40, y=41, type=7)],      # theirs, not seen
                        [events.entry('died', 960, 0, id=5, x=10, y=12, type=7)]]
        rpc = types.SimpleNamespace(events_drain=lambda: {'events': self.batches.pop(0) if self.batches else [],
                                                          'dropped': 0})
        self.g = types.SimpleNamespace(rpc=rpc)
        self.d.game = self.g
        self.st = {'rpc': rpc, 'on': True, 'keep_all': True, 'me': 0, 'asked': 0, 'hooks': [], 'failed': {}}
        self.d._ev = self.st
        self.d._events_sync = lambda force=False: self.st
        self.d.type_name = lambda g, i: 'Hoplite'
        self.rec = FakeRecorder(Path(tempfile.gettempdir()))

    def test_person_events_reach_the_timeline(self):
        self.assertEqual(self.d._you_events(self.rec), 1)                # the other player's unseen unit: hidden
        ev = self.rec.events[0]
        self.assertEqual((ev['type'], ev['frame']), ('event', 900))
        self.assertTrue(ev['text'].startswith('unit trained'), ev['text'])
        self.assertIn('#5', ev['text'])
        self.assertNotIn('#9', ev['text'])

    def test_the_agent_still_gets_every_entry(self):
        self.d._you_events(self.rec)
        got = self.d._events_take(self.g)
        self.assertEqual([e[3] for e in got['events']], [5, 9, 5])      # what the tick drained first, then the ring
        self.assertEqual(self.d._events_take(self.g)['events'], [])     # handed out once

    def test_the_agents_drain_reaches_the_timeline_too(self):
        # the agent's `events` between two ticks: what it takes from the ring is written as the tick would
        self.d.recorder = self.rec
        got = self.d._events_take(self.g)
        self.assertEqual([e[3] for e in got['events']], [5, 9])
        self.assertEqual(len(self.rec.events), 1)
        self.assertTrue(self.rec.events[0]['text'].startswith('unit trained'), self.rec.events[0])
        self.d._you_events(self.rec)                                     # the tick's own drain: no line twice
        self.assertEqual(len(self.rec.events), 2)
        self.assertTrue(self.rec.events[1]['text'].startswith('unit lost'), self.rec.events[1])

    def test_nothing_drained_before_the_player_is_known(self):
        self.st['me'] = -1
        self.assertEqual(self.d._you_events(self.rec), 0)
        self.assertEqual(len(self.batches), 2)
        self.assertEqual(self.rec.events, [])

    def test_kept_entries_are_capped(self):
        with mock.patch.object(eventops, 'YOU_EVENTS_KEEP', 1):
            self.d._you_events(self.rec)
        got = self.d._events_take(self.g)
        self.assertEqual(got['dropped'], 1)
        self.assertEqual([e[3] for e in got['events']], [9, 5])

    def test_a_new_game_drops_the_kept_entries(self):
        self.d._you_events(self.rec)
        self.g.rpc = types.SimpleNamespace(events_drain=lambda: {'events': [], 'dropped': 0})
        self.assertEqual(self.d._events_take(self.g)['events'], [])


class CaptureWantTest(unittest.TestCase):
    """While a You game's Recorder runs, the capture keeps the ring's rate whatever the viewer asks (viewerops.py)."""
    class Reader:
        def __init__(self):
            self.wants = []

        def want(self, on, rate=15, quality=80):
            self.wants.append((bool(on), rate, quality))

        def ready(self):
            return True

    def test_agent_ring_keeps_the_stream_rate(self):
        # every start has a Recorder (docs/debug-sessions.md): in the agent's game the viewer's stream keeps its rate
        d = Daemon(sym=S, types=P)
        self.assertEqual(d.player, 'agent')
        r = self.Reader()
        d.frames = lambda need=True: r
        shots = recorderops._YouShots(d)
        shots.want(True, 4, 60)
        self.assertEqual(r.wants[-1], (True, 4, 60))
        d.stream_open()
        self.assertEqual(r.wants[-1], (True, 15, 80))
        d.stream_close()
        self.assertEqual(r.wants[-1], (True, 4, 60))              # the ring again, not off
        shots.want(False, 4, 60)
        self.assertEqual(r.wants[-1], (False, 15, 80))

    def test_ring_rate_kept(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        r = self.Reader()
        d.frames = lambda need=True: r
        shots = recorderops._YouShots(d)
        shots.want(True, 4, 60)
        self.assertEqual(r.wants[-1], (True, 4, 60))
        d.stream_open()
        self.assertEqual(r.wants[-1], (True, 4, 60))              # a viewer stream does not raise it
        d.stream_close()
        self.assertEqual(r.wants[-1], (True, 4, 60))              # nor does its end switch it off
        shots.want(False, 4, 60)
        self.assertEqual(r.wants[-1], (False, 15, 80))
        d.stream_open()
        self.assertEqual(r.wants[-1], (True, 15, 80))


class AgentRoutesTest(unittest.TestCase):
    """The agent's own routes never speak as the person's window or the app (the You gate trusts those)."""
    def test_cli_sends_no_trusted_source(self):
        from rondbg import build_parser, to_request
        for argv in (['start', '--you'], ['menu', '--you'], ['ctw', '--you'], ['mark'], ['click', '5', '5'],
                     ['state'], ['stop'], ['restart'], ['inbox']):
            op, args, _t = to_request(build_parser().parse_args(argv))
            self.assertNotIn('_source', args, argv)
        op, args, _t = to_request(build_parser().parse_args(['agent-event', '--kind', 'x']))
        self.assertEqual((op, args['_source']), ('agent_event', 'hook'))

    def test_cli_main_strips_a_source(self):
        import rondbg
        sent = []
        with mock.patch.object(rondbg, 'to_request', lambda ns: ('click', {'x': 1, '_source': 'viewer'}, 5)), \
                mock.patch.object(rondbg, 'request', lambda op, args, t: sent.append(args) or {'ok': True, 'data': {}}), \
                contextlib.redirect_stdout(io.StringIO()):
            rondbg.main(['state'])
        self.assertEqual(sent, [{'x': 1}])

    def test_mcp_overwrites_the_source(self):
        import mcp_server
        sent = []
        with mock.patch.object(mcp_server, '_ensure_daemon', lambda: None), \
                mock.patch.object(mcp_server.rondbg, 'request', lambda op, args, t: sent.append(args) or {'ok': True}):
            mcp_server._request('click', {'x': 1, '_source': 'viewer'}, 5)
        self.assertEqual(sent[0]['_source'], 'mcp')

    def test_hook_source_only_for_agent_event(self):
        d = Daemon(sym=S, types=P)
        d.player = 'you'
        g = StartGame(tempfile.gettempdir())
        d.game = g
        rep = d.handle({'op': 'click', 'args': {'x': 1, 'y': 1, '_source': 'hook'}})
        self.assertIn('You play', rep['error'])

    def test_cli_flags(self):
        from rondbg import build_parser, to_request
        self.assertEqual(to_request(build_parser().parse_args(['menu']))[:2], ('menu', {}))
        self.assertEqual(to_request(build_parser().parse_args(['menu', '--you', '--no-recording']))[:2],
                         ('menu', {'player': 'you', 'recording': False}))
        self.assertEqual(to_request(build_parser().parse_args(['ctw', '--you']))[:2],
                         ('ctw', {'player': 'you', 'recording': True}))
        op, args, _t = to_request(build_parser().parse_args(['start', '--autostart', '--you']))
        self.assertEqual((args['player'], args['recording']), ('you', True))
        self.assertNotIn('player', to_request(build_parser().parse_args(['start']))[1])
        # Steam on unless --no-steam (docs/debug-sessions.md "Steam")
        self.assertIs(to_request(build_parser().parse_args(['start']))[1]['steam'], True)
        self.assertIs(to_request(build_parser().parse_args(['start', '--no-steam']))[1]['steam'], False)
        self.assertEqual(to_request(build_parser().parse_args(['menu', '--no-steam']))[:2], ('menu', {'steam': False}))
        self.assertEqual(to_request(build_parser().parse_args(['ctw', '--no-steam']))[1],
                         {'nation': 'Americans', 'steam': False})
        self.assertEqual(to_request(build_parser().parse_args(['ctw', '--you', '--no-steam']))[1],
                         {'player': 'you', 'recording': True, 'steam': False})

    def test_mcp_tools(self):
        import mcp_tools
        by = {t['name']: t for t in mcp_tools.TOOLS}
        self.assertEqual(by['menu']['op'], 'menu')
        self.assertEqual(by['mark']['op'], 'mark')
        for name in ('start', 'quick_match', 'ctw', 'menu'):
            steam = by[name]['inputSchema']['properties']['steam']
            self.assertEqual((steam['type'], steam['default']), ('boolean', True), name)


if __name__ == '__main__':
    unittest.main()
