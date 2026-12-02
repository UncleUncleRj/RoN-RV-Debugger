import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from rondbg import build_parser, format_reply, to_request  # noqa: E402
from rules import classify_start, console_allowed, decode_arg, order_wait_frames, trace_spec  # noqa: E402
from symbols import Symbols  # noqa: E402
from talk import message_lines  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)


class FakeRpc:
    def __init__(self, mp=False, playing=False):
        self.mp, self.playing = mp, playing
        self.jobs = []

    def status(self):
        return {'mp': self.mp, 'playing': self.playing, 'frames': 0}


class FakeGame:
    def __init__(self, mp=False, job_error=None, playing=False):
        self.rpc = FakeRpc(mp, playing)
        self.job_error = job_error
        self.altered = []
        self.pid = 1
        self.run = None
        self.owned = True

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.rpc.jobs.append((kind, args))
        if self.job_error:
            raise RuntimeError(self.job_error)
        return {'ret': 1, 'lines': ['ok'], 'frame': 0}


class RulesTest(unittest.TestCase):
    def test_classify_start(self):
        self.assertEqual(classify_start(3, True, 0), 'ok')
        self.assertEqual(classify_start(10, False, 0), 'waiting')
        self.assertEqual(classify_start(31, False, 10), 'start-hang')
        self.assertEqual(classify_start(31, False, 900), 'waiting')
        self.assertEqual(classify_start(61, False, 900), 'start-timeout')

    def test_console_allowed(self):
        self.assertFalse(console_allowed('tech on', False, False)[0])
        self.assertTrue(console_allowed('tech on', False, True)[0])
        self.assertFalse(console_allowed('?', True, True)[0])
        self.assertTrue(console_allowed('pause', False, False)[0])
        self.assertTrue(console_allowed('?', False, False)[0])

    def test_trace_spec_parse_cmd(self):
        spec, params = trace_spec(S.signature('ConsoleWin::parse_cmd'), P)
        self.assertEqual((spec['conv'], spec['nargs'], spec['strs']), ('thiscall', 3, {'0': 'String'}))
        self.assertEqual([p[2] for p in params], [0, 1, 2])

    def test_order_wait_frames(self):
        self.assertEqual(order_wait_frames(8), 16)
        self.assertEqual(order_wait_frames(0), 20)
        self.assertEqual(order_wait_frames(None), 20)
        self.assertEqual(order_wait_frames(500), 60)
        self.assertEqual(order_wait_frames(-3), 20)

    def test_decode_arg(self):
        self.assertEqual(decode_arg(P.from_text('int'), ['0xffffffff']), '-1')
        self.assertEqual(decode_arg(P.from_text('float'), ['0x3f800000']), '1')
        self.assertEqual(decode_arg(P.from_text('double'), ['0x0', '0x3ff00000']), '1')
        self.assertEqual(decode_arg(P.from_text('bool'), ['0x1']), 'true')


class TickRpc:
    """A match whose frame advances by `advance` every time its status is read."""
    def __init__(self, mp, advance):
        self.mp, self.advance, self.frame, self.jobs = mp, advance, 100, []

    def status(self):
        self.frame += self.advance
        return {'mp': self.mp, 'playing': True, 'frame': self.frame, 'frames': self.frame}


class OnlineInputTest(unittest.TestCase):
    def make(self, online=True, mp=True, advance=1, modal_before=None, turn=8):
        d = Daemon(sym=S, types=P)
        d.online = online
        g = FakeGame(mp=mp)
        g.rpc = TickRpc(mp, advance)
        g.info = {}
        g.job = lambda kind, args, ms: {'frame': g.rpc.frame, 'modalBefore': modal_before, 'modal': None}
        d.game = g
        d._ui = lambda gg: {'mode': 0, 'selected': 0, 'ids': []}
        d._turn_length = lambda gg: turn
        return d, g

    def text(self, rep):
        self.assertTrue(rep['ok'], rep.get('error'))
        return '\n'.join(rep['data']['lines'])

    def test_order_wait_runs_two_turns(self):
        d, g = self.make()
        rep = d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}})
        t = self.text(rep)
        self.assertIn('order wait', t)
        self.assertIn('16 frames', t)
        w = rep['data']['order_wait']
        self.assertGreaterEqual(w['ran'], 16)
        self.assertFalse(w['stalled'])

    def test_order_wait_stalled(self):
        from unittest import mock
        d, g = self.make(advance=0)
        with mock.patch('play.ORDER_WAIT_S', 0.2):
            rep = d.handle({'op': 'key', 'args': {'key': 'a'}})
        t = self.text(rep)
        self.assertIn('did not move', t)
        self.assertTrue(rep['data']['order_wait']['stalled'])

    def test_no_wait_offline(self):
        d, g = self.make(online=False, mp=False)
        t = self.text(d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}}))
        self.assertNotIn('order wait', t)

    def test_no_wait_modal(self):
        d, g = self.make(modal_before={'cls': 'Popup'})
        t = self.text(d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}}))
        self.assertNotIn('order wait', t)

    def test_no_wait_when_paused(self):
        d, g = self.make(advance=0)
        g.job = lambda kind, args, ms: {'frame': g.rpc.frame, 'modalBefore': None, 'modal': None, 'paused': True}
        t = self.text(d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}}))
        self.assertNotIn('order wait', t)

    def test_no_wait_for_move(self):
        d, g = self.make()
        t = self.text(d.handle({'op': 'move', 'args': {'x': 10, 'y': 10}}))
        self.assertNotIn('order wait', t)

    def test_input_in_mp(self):
        d, g = self.make(online=True, mp=True)
        self.assertTrue(d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}})['ok'])
        d, g = self.make(online=False, mp=True)
        rep = d.handle({'op': 'click', 'args': {'x': 10, 'y': 10}})
        self.assertFalse(rep['ok'])
        self.assertIn('multiplayer', rep['error'])


class WindowGuardTest(unittest.TestCase):
    """A key during a match while a window holds the input would go to that window (Enter on the end of a
    battle pressed Quit); a click on a window names the control it lands on, and says when it is disabled."""

    def make(self, playing=True, modal=True):
        d = Daemon(sym=S, types=P)
        g = FakeGame()
        g.rpc.status = lambda: {'mp': False, 'playing': playing, 'modal': modal, 'frame': 5}
        g.info = {}
        g.job = lambda kind, args, ms: (g.rpc.jobs.append((kind, args)) or
                                        {'frame': 5, 'modalBefore': modal, 'modal': modal})
        d.game = g
        d._ui = lambda gg: {'mode': 0, 'selected': 0, 'ids': []}
        d._modal_now = lambda gg: (0x1234, 'EndGameWin') if modal else (0, None)
        return d, g

    def test_key_refused_while_a_window_holds_input(self):
        d, g = self.make()
        rep = d.handle({'op': 'key', 'args': {'key': 'enter'}})
        self.assertFalse(rep['ok'])
        self.assertIn('EndGameWin', rep['error'])
        self.assertIn('force', rep['error'])
        self.assertEqual(g.rpc.jobs, [])

    def test_key_forced(self):
        d, g = self.make()
        self.assertTrue(d.handle({'op': 'key', 'args': {'key': 'enter', 'force': True}})['ok'])

    def test_esc_allowed(self):
        d, g = self.make()
        self.assertTrue(d.handle({'op': 'key', 'args': {'key': 'esc'}})['ok'])

    def test_key_at_the_menus(self):
        d, g = self.make(playing=False)
        self.assertTrue(d.handle({'op': 'key', 'args': {'key': 'enter'}})['ok'])

    def test_click_names_a_disabled_control(self):
        d, g = self.make(playing=False)
        d._control_at = lambda gg, x, y: {'class': 'CheckBox', 'name': 'ready1', 'disabled': True, 'caption': ''}
        rep = d.handle({'op': 'click', 'args': {'x': 115, 'y': 190}})
        self.assertTrue(rep['ok'], rep.get('error'))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('CheckBox ready1', text)
        self.assertIn('DISABLED', text)
        self.assertEqual(rep['data']['control']['name'], 'ready1')

    def test_click_without_a_window(self):
        d, g = self.make(playing=True, modal=False)
        d._control_at = lambda gg, x, y: self.fail('no window: no lookup')
        rep = d.handle({'op': 'click', 'args': {'x': 1, 'y': 1}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertNotIn('control', rep['data'])


class DaemonTest(unittest.TestCase):
    def test_status_without_game(self):
        d = Daemon(sym=S, types=P)
        rep = d.handle({'id': 7, 'op': 'status'})
        self.assertTrue(rep['ok'])
        self.assertIsNone(rep['data']['game'])
        self.assertEqual(rep['id'], 7)

    def test_unknown_op(self):
        rep = Daemon(sym=S, types=P).handle({'op': 'frobnicate'})
        self.assertFalse(rep['ok'])

    def test_no_game_error(self):
        rep = Daemon(sym=S, types=P).handle({'op': 'get', 'args': {'path': 'game.frame'}})
        self.assertFalse(rep['ok'])
        self.assertIn('no game', rep['error'])

    def test_pump_stalled_reported(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(job_error='pump stalled for 900 ms: System::modal_idle is not being called')
        rep = d.handle({'op': 'console', 'args': {'line': '?'}})
        self.assertFalse(rep['ok'])
        self.assertIn('pump stalled for 900 ms', rep['error'])

    def test_lmh_refuses_in_a_match(self):
        d = Daemon(sym=S, types=P)
        self.assertEqual((d.play_mode, d.sight), ('wire', 'engine'))
        d.play_mode = 'lmh'
        d.game = FakeGame()
        d.game.rpc.status = lambda: {'mp': True, 'playing': True, 'frame': 5}
        for op, args in (('state', {}), ('eval', {'expr': 'get_age(1)'}), ('units', {}), ('camera', {})):
            rep = d.handle({'op': op, 'args': args})
            self.assertFalse(rep['ok'], op)
            self.assertIn('refused by', rep['error'])
        self.assertEqual(d.game.rpc.jobs, [])

    def test_refusal_names_switch(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(playing=True)
        d.play_mode = 'lmh'                                     # LMH + Engine: camera is the Play switch's
        rep = d.handle({'op': 'camera', 'args': {'x': 1, 'y': 1}})
        self.assertTrue(rep['error'].startswith('refused by Play-by-LMH'), rep['error'])
        d.sight = 'insight'                                     # LMH + In sight: state is the Sight switch's
        rep = d.handle({'op': 'state'})
        self.assertTrue(rep['error'].startswith('refused by Sight: In sight'), rep['error'])
        d.play_mode = 'wire'                                    # Wire + In sight: eval runs within its limits
        d._me = lambda g: 1
        rep = d.handle({'op': 'eval', 'args': {'expr': 'num_military_units(2)'}})
        self.assertTrue(rep['error'].startswith('refused by Sight: In sight'), rep['error'])
        self.assertIn("player 2's own side", rep['error'])
        self.assertEqual(d.game.rpc.jobs, [])
        d.op_frobnicate = lambda **kw: {'lines': []}            # a 'limited' op without its limits: refused
        with mock.patch.dict('rules.MODE_TABLE', {'frobnicate': ('limited', 'run', 'refused', 'run')}):
            rep = d.handle({'op': 'frobnicate'})
        self.assertIn('not classified yet', rep['error'])
        rep = d.handle({'op': 'state'})                         # Wire + In sight: state runs, filtered (sight.py)
        self.assertNotIn('refused by', rep.get('error') or '')
        d.op_frobnicate = lambda **kw: {'lines': []}            # a 'filtered' op without its filter: refused
        with mock.patch.dict('rules.MODE_TABLE', {'frobnicate': ('filtered', 'run', 'refused', 'run')}):
            rep = d.handle({'op': 'frobnicate'})
        self.assertTrue(rep['error'].startswith('refused by Sight: In sight'), rep['error'])
        self.assertIn('not filtered yet', rep['error'])
        rep = d.handle({'op': 'eval', 'args': {'expr': 'get_age(1)', '_source': 'viewer'}})
        self.assertNotIn('refused by', rep.get('error') or '')   # the person's own requests are not limited

    def test_mode_of(self):
        d = Daemon(sym=S, types=P)
        d.sight = 'insight'
        self.assertEqual(d.mode_of('eval', {}), 'run')            # no game: outside a match
        d.game = FakeGame(playing=False)
        self.assertEqual(d.mode_of('eval', {}), 'run')            # menus and setup
        d.game = FakeGame(playing=True)
        self.assertEqual(d.mode_of('eval', {}), 'limited')
        self.assertEqual(d.mode_of('state', {}), 'filtered')
        self.assertEqual(d.mode_of('army', {'who': 2}), 'limited')

    def test_start_defaults(self):
        class Stops:
            rpc, pid = None, 1

            def needs_stop(self):
                return False

            def alive(self):
                return False

            def start(self, **kw):
                raise RuntimeError('fake: no game')
        d = Daemon(sym=S, types=P, game_factory=lambda dd: Stops())
        d.play_mode, d.sight = 'lmh', 'insight'
        self.assertIn('fake: no game', d.handle({'op': 'start', 'args': {'autostart': True}})['error'])
        self.assertEqual((d.play_mode, d.sight), ('wire', 'engine'))
        self.assertIn('fake: no game', d.handle({'op': 'start', 'args': {'online': True}})['error'])
        self.assertEqual((d.play_mode, d.sight), ('lmh', 'insight'))

    def test_mp_match_forces_insight(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(mp=True, playing=False)                # a solo start at the menus: Engine
        self.assertEqual(d.mode_of('state', {}), 'run')
        self.assertEqual(d.sight, 'engine')
        d.game.rpc.playing = True                                # the match it joined is multiplayer
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(d.sight, 'insight')
        self.assertEqual(len(msgs), 1)
        self.assertIn('In sight', msgs[0]['text'])
        self.assertIn('multiplayer', msgs[0]['text'])
        self.assertTrue(message_lines(msgs)[0].startswith('NOTE FROM THE ENGINE'), message_lines(msgs))
        d.sight = 'engine'                                       # the person moves it back: it stays there
        self.assertEqual(d.mode_of('state', {}), 'run')
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])

    def test_online_keeps_the_persons_sight(self):
        d = Daemon(sym=S, types=P)
        d.online, d.play_mode, d.sight = True, 'lmh', 'insight'  # an online start
        d.set_sight('engine')                                    # the person's choice, in the lobby
        d.handle({'op': 'inbox'})
        d.game = FakeGame(mp=True, playing=True)                 # then the multiplayer match starts
        self.assertEqual(d.mode_of('state', {}), 'run')
        self.assertEqual(d.sight, 'engine')
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])

    def test_set_sight_tells_agent(self):
        d = Daemon(sym=S, types=P)
        with self.assertRaises(ValueError):
            d.set_sight('blind')
        self.assertEqual(d.set_sight('insight'), {'sight': 'insight', 'name': 'In sight'})
        self.assertEqual(d.set_sight('engine'), {'sight': 'engine', 'name': 'Engine'})
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(len(msgs), 2)
        self.assertIn('Play-by-Wire + In sight', msgs[0]['text'])
        self.assertIn('Play-by-Wire + Engine', msgs[1]['text'])
        d.set_sight('engine')                                    # no change: no message
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])
        d.set_play_mode('lmh')                                   # the Play switch names the combination too
        self.assertIn('Play-by-LMH + Engine', d.handle({'op': 'inbox'})['data']['messages'][0]['text'])

    def test_status_names_both_switches(self):
        d = Daemon(sym=S, types=P)
        self.assertIn('play: Play-by-Wire, sight: Engine', d.handle({'op': 'status'})['data']['lines'])

    def test_lmh_menus_take_any_command(self):
        d = Daemon(sym=S, types=P)
        d.play_mode = 'lmh'
        d.game = FakeGame()
        d.game.rpc.status = lambda: {'mp': False, 'playing': False, 'frame': 0}
        rep = d.handle({'op': 'get', 'args': {'path': 'game.frame'}})
        self.assertNotIn('Play-by-LMH', rep.get('error') or '')

    def test_wire_engine_takes_any_command_in_a_match(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame()
        d.game.rpc.status = lambda: {'mp': False, 'playing': True, 'frame': 5}
        rep = d.handle({'op': 'get', 'args': {'path': 'game.frame'}})
        self.assertNotIn('refused by', rep.get('error') or '')

    def test_set_play_mode(self):
        d = Daemon(sym=S, types=P)
        d.online = True
        with self.assertRaises(ValueError):
            d.set_play_mode('fast')
        self.assertEqual(d.set_play_mode('lmh')['name'], 'Play-by-LMH')
        self.assertEqual(d.set_play_mode('wire')['play_mode'], 'wire')
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(len(msgs), 2)
        self.assertIn('online game', msgs[-1]['text'])
        d.set_play_mode('wire')                                  # no change: no message
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])

    def test_online_allows(self):
        d = Daemon(sym=S, types=P)
        d.online = True
        d.play_mode = 'lmh'
        rep = d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'hi'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        rep = d.handle({'op': 'inbox'})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(len(rep['data']['messages']), 1)

    def test_online_start_conflicts(self):
        started = []
        d = Daemon(sym=S, types=P, game_factory=lambda dd: started.append(1) or FakeGame())
        for extra, word in (({'autostart': True}, 'autostart'), ({'solo': True}, 'solo'),
                            ({'reveal': True}, 'reveal'), ({'unpause': True}, 'unpause'),
                            ({'set': ['a=b']}, 'set'), ({'trace': ['Game::loop']}, 'trace'),
                            ({'headless': False}, 'visible'), ({'draw': False}, 'no-draw'),
                            ({'loud': True}, 'loud')):
            rep = d.handle({'op': 'start', 'args': dict(extra, online=True)})
            self.assertFalse(rep['ok'], extra)
            self.assertIn(word, rep['error'])
        self.assertEqual(started, [])

    def test_viewer_buttons_online(self):
        d = Daemon(sym=S, types=P)
        d.online = True
        d.last_start = {'autostart': True}
        for which in ('restart', 'ctw'):
            with self.assertRaises(RuntimeError) as cm:
                d.viewer_button(which)
            self.assertIn('online mode', str(cm.exception))
        self.assertIsNone(d.busy)

    def test_cli_online(self):
        op, args, _t = to_request(build_parser().parse_args(['start', '--online']))
        self.assertEqual(op, 'start')
        self.assertTrue(args['online'])
        op, args, _t = to_request(build_parser().parse_args(['start']))
        self.assertFalse(args['online'])

    def test_set_and_call_refused_in_multiplayer(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(mp=True)
        for op, args in (('set', {'path': 'game.frame', 'value': '1', 'allow_write': True}),
                         ('call', {'fn': 'Game::loop', 'allow_write': True})):
            rep = d.handle({'op': op, 'args': args})
            self.assertFalse(rep['ok'], op)
            self.assertIn('multiplayer', rep['error'])
        self.assertEqual(d.game.rpc.jobs, [])

    def test_console_refused_in_multiplayer(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(mp=True)
        rep = d.handle({'op': 'console', 'args': {'line': '?'}})
        self.assertFalse(rep['ok'])
        self.assertIn('multiplayer', rep['error'])
        self.assertEqual(d.game.rpc.jobs, [])

    def test_sim_command_needs_flag(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame()
        rep = d.handle({'op': 'console', 'args': {'line': 'resource 1000'}})
        self.assertIn('--allow-sim', rep['error'])
        rep = d.handle({'op': 'console', 'args': {'line': 'resource 1000', 'allow_sim': True}})
        self.assertTrue(rep['ok'])
        self.assertEqual(d.game.altered, ['console: resource 1000'])

    def test_restore_and_start_refused_while_own_game_unstopped(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame()
        rep = d.handle({'op': 'restore'})
        self.assertFalse(rep['ok'])
        self.assertIn('"stop"', rep['error'])
        rep = d.handle({'op': 'start'})
        self.assertFalse(rep['ok'])
        self.assertIn('"stop" it first', rep['error'])

    def test_requests_refused_after_shutdown(self):
        # a "start" that reached a daemon in its last 0.3 s started a game the exit then stopped
        d = Daemon(sym=S, types=P)
        self.assertTrue(d.handle({'op': 'shutdown'})['ok'])
        for op in ('start', 'status'):
            rep = d.handle({'op': op})
            self.assertFalse(rep['ok'])
            self.assertIn('exiting', rep['error'])

    def test_writes_need_flag(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame()
        self.assertIn('--allow-write', d.handle({'op': 'set', 'args': {'path': 'game.frame', 'value': '1'}})['error'])

    def test_members_and_sym_without_game(self):
        d = Daemon(sym=S, types=P)
        lines = d.handle({'op': 'members', 'args': {'cls': 'String'}})['data']['lines']
        self.assertIn('size 0x14', lines[0])
        lines = d.handle({'op': 'sym', 'args': {'name': 'ConsoleWin::parse_cmd'}})['data']['lines']
        self.assertIn('0x7D6470', lines[0])


class QuickMatchTest(unittest.TestCase):
    class G:
        run, pid, rpc = None, 1, None
        seen = []

        def start(self, **kw):
            QuickMatchTest.G.seen.append(kw)
            return {'pid': 1, 'attempts': []}

        def needs_stop(self):
            return False

        def alive(self):
            return False

    def daemon(self):
        d = Daemon(sym=S, types=P)
        d.new_game = QuickMatchTest.G
        QuickMatchTest.G.seen = []
        return d

    def test_quick_match_op(self):
        import random
        import battle
        d = self.daemon()
        d.play_mode, d.sight = 'lmh', 'insight'
        rep = d.handle({'op': 'quick_match', 'args': {'seed': 5}})
        self.assertTrue(rep['ok'], rep)
        want = battle.quick_match(battle.catalog(), random.Random(5))
        self.assertEqual(d.last_start['setup'], want)
        self.assertEqual(d.last_start['quick']['roll'], 5)
        self.assertEqual(d.last_start['quick']['players'], len(want['players']))
        self.assertEqual((d.play_mode, d.sight), ('wire', 'engine'))
        self.assertTrue(rep['data']['lines'][0].startswith('Random Quick Match, roll 5: '), rep['data']['lines'])
        # restart replays the same roll: the same overrides, the roll kept for the toolbar
        self.assertTrue(d.handle({'op': 'restart'})['ok'])
        self.assertEqual(QuickMatchTest.G.seen[0]['overrides'], QuickMatchTest.G.seen[1]['overrides'])
        self.assertEqual(d.last_start['quick']['roll'], 5)
        # a random roll each time without a seed
        self.assertTrue(d.handle({'op': 'quick_match'})['ok'])
        self.assertTrue(0 <= d.last_start['quick']['roll'] <= battle.SEED_MAX)
        self.assertFalse(d.handle({'op': 'quick_match', 'args': {'seed': 'x'}})['ok'])

    def test_quick_route(self):
        # the viewer's button: refused online and while busy, else started in the background and told
        d = Daemon(sym=S, types=P)
        d.online = True
        with self.assertRaises(RuntimeError) as cm:
            d.viewer_button('quick')
        self.assertIn('online mode', str(cm.exception))
        d = self.daemon()
        got = []
        d.op_quick_match = lambda seed=None: got.append(seed) or {'lines': ['ok']}
        self.assertEqual(d.viewer_button('quick'), {'started': 'quick'})
        for _ in range(100):
            if d.busy is None:
                break
            import time
            time.sleep(0.05)
        self.assertEqual(len(got), 1)
        msgs = d.handle({'op': 'inbox'})['data']['lines']
        self.assertTrue(msgs[0].startswith('THE USER STARTED A RANDOM QUICK MATCH'), msgs)
        self.assertIn('roll %d' % got[0], msgs[0])


class CliTest(unittest.TestCase):
    def test_format_caps(self):
        rep = {'ok': True, 'data': {'lines': ['l%d' % i for i in range(50)]}}
        out = format_reply(rep, 20)
        self.assertEqual(len(out), 21)
        self.assertEqual(out[-1], '(+30 more lines; --max to raise)')
        self.assertEqual(format_reply({'ok': False, 'error': 'boom'}), ['error: boom'])

    def test_requests(self):
        p = build_parser()
        op, args, _t = to_request(p.parse_args(['wait', 'frame', '300']))
        self.assertEqual((op, args['frame']), ('wait', 300))
        op, args, _t = to_request(p.parse_args(['start', '--autostart', '--set', 'SEED=1']))
        self.assertEqual((op, args['autostart'], args['set'], args['steam']), ('start', True, ['SEED=1'], False))


if __name__ == '__main__':
    unittest.main()
