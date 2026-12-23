"""You play, at the daemon: the start ops for the person's own game (battle, CtW, the Main Menu start, restart and
the viewer's buttons), Steam on every start, and the agent's routes that never pass for the person's window
(docs/you-play.md). The games here start at once (StartGame); Game.start itself is tested in
test_you_game_start.py, and the daemon's wiring of the Recorder in test_recorder_wiring.py."""
import contextlib
import io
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
import startops  # noqa: E402
from controlops import you_start_text  # noqa: E402
from daemon import Daemon  # noqa: E402
from rules import PLAY_LOCK_REASON  # noqa: E402
from _you_fixtures import P, S, StartGame  # noqa: E402


class YouDaemonTest(unittest.TestCase):
    """The daemon's start ops for the person and the agent, with StartGame in place of Game."""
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
        # the agent's battle: automation on, the agent's name, the agent plays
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

    def test_hook_source_only_for_the_hook_ops(self):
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
