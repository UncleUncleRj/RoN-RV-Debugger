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
        with mock.patch('inputops.ORDER_WAIT_S', 0.2):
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

    def test_a_large_player_context_asks_for_the_handover_once(self):
        d = Daemon(sym=S, types=P)
        due = [(25300, 24000), None]
        d.agent_use.handover_due = lambda: due.pop(0)
        rep = d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        self.assertEqual([m for m in rep.get('messages', []) if m.startswith('HANDOVER')],
                         ['HANDOVER: your context is 25k tokens (limit 24k). The rule "Handover" of your own sheet '
                          'applies: you end with the one word HANDOVER, and a fresh player takes the running match '
                          'over from your notes.'])
        rep = d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        self.assertFalse([m for m in rep.get('messages', []) if m.startswith('HANDOVER')])

    def overdue_daemon(self, playing=True, due=(43200, 30100)):
        """A daemon whose player is overdue, with plan and run_code that only say they ran."""
        d = Daemon(sym=S, types=P)
        d.mode_of = lambda op, args=None: setattr(d._tl, 'playing', playing) or 'run'
        d.op_plan = lambda **args: {'lines': ['plan ran']}
        d.op_run_code = lambda **args: {'lines': ['program ran']}
        d.agent_use.overdue = lambda: due
        self.shakes = []
        d.agent_use.new_player = lambda: self.shakes.append(1)
        return d

    def test_a_player_that_ignores_its_handover_gets_no_more_turns(self):
        d = self.overdue_daemon()
        send = lambda op, **args: d.handle({'op': op, 'args': dict(args, _source='mcp')})     # noqa: E731
        rep = send('plan', orders=[{'verb': 'research', 'type': 'Commerce'}])
        self.assertFalse(rep['ok'])
        self.assertTrue(rep['error'].startswith('HANDOVER: this player\'s context is 43k tokens and it was asked to '
                                                'hand over at 30k.'), rep['error'])
        self.assertNotIn('messages', rep)                   # the person's messages wait for the next player
        self.assertFalse(send('run_code', code='return 1')['ok'])
        self.assertFalse(send('plan')['ok'])
        self.assertTrue(send('plan', notes='Boom. @army holds Miami.')['ok'])       # its notes are still taken
        self.assertFalse(send('plan', notes='x', orders=[{'verb': 'stop'}])['ok'])
        self.assertTrue(send('plan', cont=True, call=3)['ok'])                      # a call that sleeps goes on
        self.assertTrue(send('status')['ok'])
        self.assertEqual(self.shakes, [])
        self.assertTrue(send('plan', handshake={'every': 60})['ok'])                # the next player
        self.assertEqual(self.shakes, [1])

    def test_no_refusal_outside_a_match_or_for_a_player_in_time(self):
        d = self.overdue_daemon(playing=False)
        self.assertTrue(d.handle({'op': 'run_code', 'args': {'code': 'return 1', '_source': 'mcp'}})['ok'])
        d = self.overdue_daemon(due=None)
        self.assertTrue(d.handle({'op': 'plan', 'args': {'orders': [], '_source': 'mcp'}})['ok'])
        d = self.overdue_daemon()
        self.assertTrue(d.handle({'op': 'plan', 'args': {'orders': [], '_source': 'viewer'}})['ok'])

    def notices_on(self, op, live=True, blind=False, ok=True, failing=False):
        """The notice lines of a reply to `op`, and what the `notices` tool still has."""
        d = Daemon(sym=S, types=P)
        d._plan_live = lambda: mock.Mock(failing=failing) if live else None
        d._plan_blind = lambda: blind
        d._play_check_lines = list
        for text in ('Scholar created.', 'University: +25 Knowledge', 'EXPLORATION: +50 Food'):
            d.notices.add('log', text)
        rep = d.add_messages(op, {'ok': ok, 'data': {}} if ok else {'ok': False, 'error': 'no'}, 'mcp')
        return [m.split(': ', 1)[1] for m in rep.get('messages', []) if m.startswith('GAME NOTICE')], \
            [e['text'] for e in d.notices.recent(9)]

    def test_a_plan_answer_leaves_out_what_its_report_tells(self):
        every = ['Scholar created.', 'University: +25 Knowledge', 'EXPLORATION: +50 Food']
        self.assertEqual(self.notices_on('plan'), (['EXPLORATION: +50 Food'], every))
        self.assertEqual(self.notices_on('run_code'), (every, every))
        self.assertEqual(self.notices_on('plan', live=False), (every, every))
        self.assertEqual(self.notices_on('plan', blind=True), (every, every))       # no report reads the match
        self.assertEqual(self.notices_on('plan', failing=True), (every, every))
        self.assertEqual(self.notices_on('plan', ok=False), (every, every))

    def test_a_player_on_another_model_is_said_in_the_feed(self):
        d = Daemon(sym=S, types=P)
        due = [('Sonnet 5.6', 'Haiku 5.5'), None, None]
        d.agent_use.model_mismatch = lambda: due.pop(0)
        said = []
        d.actions.record = lambda source, op, args, result, ms, frame=None, quiet=False: said.append(
            (source, op, args, result))
        rep = d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        line = 'The player runs on Sonnet 5.6, not the Haiku 5.5 picked here'
        self.assertEqual([s for s in said if s[1] == 'player_model'],
                         [('engine', 'player_model', {'text': line}, {'lines': [line]})])
        self.assertFalse([m for m in rep.get('messages', []) if 'player runs' in m])     # for the person only

    def test_a_player_model_that_cannot_be_told_is_logged(self):
        d = Daemon(sym=S, types=P)
        d.agent_use.model_mismatch = mock.Mock(side_effect=OSError('no transcript'))
        with mock.patch('daemon._log') as log:
            rep = d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        self.assertTrue(rep['ok'])
        self.assertEqual([c.args[0] for c in log.call_args_list],
                         ["the player's model could not be told: OSError: no transcript"])

    def test_nested_dispatch_keeps_messages(self):
        d = Daemon(sym=S, types=P)
        d.inbox.post('Build a farm')
        rep = d.dispatch({'op': 'status', 'args': {'_source': 'mcp'}})
        self.assertTrue(rep['ok'])
        self.assertNotIn('messages', rep)
        self.assertEqual([m['text'] for m in d.inbox.unread()], ['Build a farm'])
        rep = d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        self.assertTrue(any('Build a farm' in line for line in rep['messages']))
        self.assertEqual(d.inbox.unread(), [])

    def test_refused_request_carries_no_messages(self):
        d = Daemon(sym=S, types=P)
        d.handle({'op': 'status', 'args': {'_source': 'mcp'}})
        d.inbox.post('Build a farm')
        rep = d.handle({'op': 'frobnicate', 'args': {'_source': 'mcp'}})
        self.assertNotIn('messages', rep)
        self.assertEqual(len(d.inbox.unread()), 1)

    def test_source_is_per_thread(self):
        import threading
        d = Daemon(sym=S, types=P)
        d.source = 'viewer'
        seen = []
        t = threading.Thread(target=lambda: seen.append(d.source))
        t.start()
        t.join()
        self.assertEqual(seen, ['cli'])
        self.assertEqual(d.source, 'viewer')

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
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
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
        self.assertTrue(rep['error'].startswith('refused by Matrix Vision: off'), rep['error'])
        d.play_mode = 'wire'                                    # Wire + In sight: eval runs within its limits
        d._me = lambda g: 1
        rep = d.handle({'op': 'eval', 'args': {'expr': 'num_military_units(2)'}})
        self.assertTrue(rep['error'].startswith('refused by Matrix Vision: off'), rep['error'])
        self.assertIn("player 2's own side", rep['error'])
        self.assertEqual(d.game.rpc.jobs, [])
        d.op_frobnicate = lambda **kw: {'lines': []}            # a 'limited' op without its limits: refused
        with mock.patch.dict('rules.MODE_TABLE', {'frobnicate': ('limited', 'run', 'limited', 'run', 'refused', 'run')}):
            rep = d.handle({'op': 'frobnicate'})
        self.assertIn('not classified yet', rep['error'])
        rep = d.handle({'op': 'state'})                         # Wire + In sight: state runs, filtered (sight.py)
        self.assertNotIn('refused by', rep.get('error') or '')
        d.op_frobnicate = lambda **kw: {'lines': []}            # a 'filtered' op without its filter: refused
        with mock.patch.dict('rules.MODE_TABLE', {'frobnicate': ('filtered', 'run', 'filtered', 'run', 'refused', 'run')}):
            rep = d.handle({'op': 'frobnicate'})
        self.assertTrue(rep['error'].startswith('refused by Matrix Vision: off'), rep['error'])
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
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
        self.assertIn('fake: no game', d.handle({'op': 'start', 'args': {'online': True}})['error'])
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'insight'))

    def test_mp_match_forces_insight(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(mp=True, playing=False)                # a solo start at the menus: Engine
        self.assertEqual(d.mode_of('state', {}), 'run')
        self.assertEqual(d.sight, 'engine')
        d.game.rpc.playing = True                                # the match it joined is multiplayer
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(d.sight, 'insight')
        self.assertEqual(len(msgs), 1)
        self.assertIn('Matrix Vision moved to off', msgs[0]['text'])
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
        self.assertEqual(d.set_sight('insight'), {'sight': 'insight', 'name': 'Matrix Vision off'})
        self.assertEqual(d.set_sight('engine'), {'sight': 'engine', 'name': 'Matrix Vision on'})
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(len(msgs), 2)
        self.assertIn('Turned Matrix Vision off', msgs[0]['text'])
        self.assertIn('Hybrid, Matrix Vision off', msgs[0]['text'])
        self.assertIn('Hybrid, Matrix Vision on', msgs[1]['text'])
        d.set_sight('engine')                                    # no change: no message
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])
        d.set_play_mode('lmh')                                   # the Play switch names the combination too
        self.assertIn('Play-by-LMH, Matrix Vision on', d.handle({'op': 'inbox'})['data']['messages'][0]['text'])

    def test_status_names_both_switches(self):
        d = Daemon(sym=S, types=P)
        self.assertIn('play: Hybrid, Matrix Vision on', d.handle({'op': 'status'})['data']['lines'])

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

    def test_online_refuses_agent_options_by_their_name(self):
        d = Daemon(sym=S, types=P, game_factory=lambda dd: FakeGame())
        rep = d.handle({'op': 'start', 'args': {'online': True, 'agent': {'play': 'wire'}}})
        self.assertFalse(rep['ok'])
        self.assertIn('Agent options (a New battle window setting', rep['error'])
        self.assertNotIn('--agent', rep['error'])

    def test_viewer_buttons_online(self):
        d = Daemon(sym=S, types=P)
        d.online = True
        d.last_start = {'autostart': True}
        for which in ('restart', 'ctw'):
            with self.assertRaises(RuntimeError) as cm:
                d.viewer_button(which)
            self.assertIn('online mode', str(cm.exception))
        self.assertIsNone(d.busy)

    def test_status_says_a_match_is_starting(self):
        """A match or campaign start shows "menu/setup" until its first frame; status adds a starting: line
        then (the agent hands the match over at once), and drops it once the match plays, after it, online and
        for a start at the menus."""
        def status_lines(last_start, playing=False, frame=0, online=False):
            d = Daemon(sym=S, types=P)
            d.online = online
            d.last_start = last_start
            g = FakeGame()
            g.status = lambda: {'pid': 1, 'run': 'r', 'exe_variant': 'stock', 'frame': frame, 'playing': playing,
                                'pumpAgeMs': -1, 'hooks': 0, 'pumpCalls': 0, 'frames': frame, 'mp': False,
                                'automation': True}
            d.game = g
            with mock.patch.object(d, 'capture_status', return_value=None), \
                    mock.patch.object(d, 'audio_status', return_value=None):
                return d.op_status()['lines']
        lines = status_lines({'autostart': True})
        self.assertIn('menu/setup', lines[0])
        self.assertEqual(lines[1], 'starting: a match is loading; it plays by itself once loaded')
        self.assertIn('starting: a Conquer the World campaign as Americans',
                      status_lines({'ctw': 'Americans'})[1])
        self.assertIn('starting: a Conquer the World campaign (no', status_lines({'ctw': None})[1])
        for quiet in (status_lines({'autostart': True}, playing=True),
                      status_lines({'autostart': True}, frame=4000),
                      status_lines({'autostart': False}),
                      status_lines({'autostart': False, 'online': True}, online=True),
                      status_lines(None)):
            self.assertFalse([l for l in quiet if l.startswith('starting:')], quiet)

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
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
        self.assertTrue(rep['data']['lines'][0].startswith('Random Quick Match, roll 5: '), rep['data']['lines'])
        # restart replays the same roll: the same overrides, the roll kept for the toolbar
        self.assertTrue(d.handle({'op': 'restart'})['ok'])
        self.assertEqual(QuickMatchTest.G.seen[0]['overrides'], QuickMatchTest.G.seen[1]['overrides'])
        self.assertEqual(d.last_start['quick']['roll'], 5)
        # a random roll each time without a seed
        self.assertTrue(d.handle({'op': 'quick_match'})['ok'])
        self.assertTrue(0 <= d.last_start['quick']['roll'] <= battle.SEED_MAX)
        self.assertFalse(d.handle({'op': 'quick_match', 'args': {'seed': 'x'}})['ok'])

    def test_restart_keeps_the_switches(self):
        # the switches as they are at Restart, not the start's defaults; the reply names the combination
        d = self.daemon()
        self.assertTrue(d.handle({'op': 'start', 'args': {'autostart': True, 'solo': True}})['ok'])
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'engine'))
        d.set_sight('insight')                                   # the person flips Sight during the match
        d.handle({'op': 'inbox'})
        rep = d.handle({'op': 'restart'})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('hybrid', 'insight'))
        text = '\n'.join(rep['data']['lines'])
        self.assertIn('kept as they were at Restart: Hybrid, Matrix Vision off', text)
        self.assertNotIn("the start's Agent options", text)
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])    # no "switched" message

    def test_restart_keeps_switches_over_agent_options(self):
        # a battle started on Agent options LMH + Engine, flipped to Wire: Restart keeps Wire + Engine
        import random
        import battle
        d = self.daemon()
        setup = dict(battle.quick_match(battle.catalog(), random.Random(5)), agent={'play': 'lmh', 'sight': 'engine'})
        self.assertTrue(d.handle({'op': 'battle', 'args': {'setup': setup}})['ok'])
        self.assertEqual((d.play_mode, d.sight), ('lmh', 'engine'))
        d.set_play_mode('wire')
        rep = d.handle({'op': 'restart'})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual((d.play_mode, d.sight), ('wire', 'engine'))
        self.assertIn('Play-by-Wire, Matrix Vision on', '\n'.join(rep['data']['lines']))
        self.assertEqual(d.last_start['setup'], setup)           # the battle's setup still replays
        self.assertEqual(QuickMatchTest.G.seen[0]['overrides'], QuickMatchTest.G.seen[1]['overrides'])

    def test_restart_online_keeps_its_own_rules(self):
        d = Daemon(sym=S, types=P)
        got = {}
        d.op_start = lambda **kw: got.update(kw) or {'lines': []}
        d.last_start = {'autostart': False, 'online': True, 'agent': None}
        d.play_mode, d.sight = 'wire', 'engine'
        self.assertTrue(d.handle({'op': 'restart'})['ok'])
        self.assertIsNone(got['agent'])                          # an online start's own defaults, not the switches

    def test_restart_button_names_the_switches(self):
        d = self.daemon()
        d.last_start = {'autostart': True}
        d.play_mode, d.sight = 'wire', 'insight'
        d.op_restart = lambda: {'lines': ['ok']}
        self.assertEqual(d.viewer_button('restart'), {'started': 'restart'})
        import time
        for _ in range(100):
            if d.busy is None:
                break
            time.sleep(0.05)
        msgs = d.handle({'op': 'inbox'})['data']['messages']
        self.assertEqual(len(msgs), 1)
        self.assertIn('Pressed Restart game', msgs[0]['text'])
        self.assertIn('on Play-by-Wire, Matrix Vision off', msgs[0]['text'])

    def test_quick_route(self):
        # the viewer's button: refused online and while busy, else started in the background and told
        d = Daemon(sym=S, types=P)
        d.online = True
        with self.assertRaises(RuntimeError) as cm:
            d.viewer_button('quick')
        self.assertIn('online mode', str(cm.exception))
        d = self.daemon()
        got = []
        d.op_quick_match = lambda seed=None, **kw: got.append(seed) or {'lines': ['ok']}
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


class HookGame(FakeGame):
    """A game for the long raw ops (trace, watch, count) whose switches flip while they wait (flip())."""
    def __init__(self, d, flip):
        super().__init__(playing=True)
        self.d, self.flip = d, flip
        self.rpc.hook = lambda hid, va, spec: None
        self.rpc.hookcounts = lambda: (self.flip(), {})[1]
        self.rpc.unhook = lambda which: 0
        self.rpc.watch = lambda *a: None
        self.rpc.unwatch = lambda *a: None

    def ctx(self):
        return None

    def events_since(self, i, kinds=None):
        hid = 'h%d' % self.d.hook_seq
        return [{'type': 'hook', 'id': hid, 'i': n, 'frame': 3, 'ecx': '0x1234', 'args': [], 'caller': 'here'}
                for n in range(2)] if kinds == ('hook',) else [], 0

    def wait_event(self, pred, timeout):
        self.flip()
        return {'id': 'h%d' % self.d.hook_seq, 'calls': 2, 'why': 'time', 'hits': 0}


class LongOpSwitchTest(unittest.TestCase):
    def daemon(self, flip_to):
        d = Daemon(sym=S, types=P)

        def flip():
            d.play_mode, d.sight = flip_to
        d.game = HookGame(d, flip)
        d._limit_calls = lambda g, evs, va: (evs[:1], len(evs) - 1)     # In sight: one call attributed, one hidden
        return d

    def test_trace_switch_to_insight_limits_the_reply(self):
        d = self.daemon(('wire', 'engine'))                     # no switch: the whole reply
        rep = d.handle({'op': 'trace', 'args': {'fn': 'Game::loop', 'seconds': 0}})
        self.assertTrue(rep['ok'], rep)
        self.assertIn('this=0x1234', '\n'.join(rep['data']['lines']))
        d = self.daemon(('wire', 'insight'))                    # Sight flipped to In sight while it waited
        rep = d.handle({'op': 'trace', 'args': {'fn': 'Game::loop', 'seconds': 0}})
        self.assertTrue(rep['ok'], rep)
        text = '\n'.join(rep['data']['lines'])
        self.assertNotIn('this=', text)
        self.assertIn('1 shown', text)
        self.assertNotIn('ecx', rep['data']['events'][0])
        d = self.daemon(('lmh', 'insight'))                     # to a combination that refuses trace: refused
        rep = d.handle({'op': 'trace', 'args': {'fn': 'Game::loop', 'seconds': 0}})
        self.assertTrue(rep['error'].startswith('refused by'), rep)

    def test_trace_multiplayer_move_while_waiting(self):
        # a single-player start whose match turns out multiplayer while trace waits: Sight moves, the reply is limited
        d = self.daemon(('wire', 'engine'))
        d.game.flip = lambda: setattr(d.game.rpc, 'mp', True)
        rep = d.handle({'op': 'trace', 'args': {'fn': 'Game::loop', 'seconds': 0}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(d.sight, 'insight')
        self.assertNotIn('this=', '\n'.join(rep['data']['lines']))
        self.assertIn('multiplayer', '\n'.join(rep.get('messages') or []))

    def test_watch_switch_to_insight_limits_the_reply(self):
        class V:
            addr = 0x500
        checked = []
        d = self.daemon(('wire', 'insight'))
        d._limit_target = lambda g, path, op: checked.append((path, op)) or V()
        with mock.patch('paths.evaluate', lambda ctx, path: V()):
            rep = d.handle({'op': 'watch', 'args': {'path': 'game.frame', 'seconds': 0}})
        self.assertTrue(rep['ok'], rep)
        self.assertNotIn('@0x', rep['data']['lines'][0])
        self.assertEqual(checked, [('game.frame', 'watch')])     # the target checked as In sight would have
        d = self.daemon(('wire', 'engine'))
        with mock.patch('paths.evaluate', lambda ctx, path: V()):
            rep = d.handle({'op': 'watch', 'args': {'path': 'game.frame', 'seconds': 0}})
        self.assertIn('@0x500', rep['data']['lines'][0])

    def test_count_switch_rechecked(self):
        d = self.daemon(('lmh', 'insight'))
        rep = d.handle({'op': 'count', 'args': {'fns': ['Game::loop'], 'seconds': 0}})
        self.assertFalse(rep['ok'])
        self.assertTrue(rep['error'].startswith('refused by'), rep['error'])
        d = self.daemon(('wire', 'insight'))
        self.assertTrue(d.handle({'op': 'count', 'args': {'fns': ['Game::loop'], 'seconds': 0}})['ok'])


class PlayOpsTest(unittest.TestCase):
    def test_type_name_cache_keeps_shown_and_internal(self):
        import struct
        from typeops import TYPE_NAME, TYPE_SHOWN
        idx, t = 0x40, 0x5000

        class G:
            pid, base = 1, 0x400000

            def read(self, addr, n):
                if n == 0x10:
                    return struct.pack('<iihxxI', 1000, 4, 0, 0x1000)
                return struct.pack('<I', t if addr == 0x1000 + 4 * idx else 0)

            def ctx(self):
                return None
        names = {t + TYPE_SHOWN: 'Hoplite', t + TYPE_NAME: 'hoplite_internal'}
        d = Daemon(sym=S, types=P)
        g = G()
        with mock.patch('paths.string_text', lambda ctx, a: names.get(a, '')):
            self.assertEqual(d.type_name(g, idx), 'Hoplite')
            self.assertEqual(d.type_name(g, idx, shown=False), 'hoplite_internal')
            self.assertEqual(d.order_type_index(g, 'hoplite_internal', 'unit'), idx)
            self.assertEqual(d.order_type_index(g, 'Hoplite', 'unit'), idx)

    def test_army_who_is_your_own_seat(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(playing=True)
        d._me = lambda g: 2
        got = []
        d.op_order = lambda verb, ids=None, x=None, y=None: got.append((verb, ids, x, y)) or {'lines': ['sent']}
        d._army_script = lambda o, x, y, ids, who: got.append(('script', who)) or {'lines': []}
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 5, 'y': 6, 'ids': [7], 'who': 2}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(got, [('move', [7], 5, 6)])             # the player command, not the script path
        self.assertEqual(d.game.altered, [])
        d.handle({'op': 'army', 'args': {'order': 'move', 'x': 5, 'y': 6, 'who': 3}})
        self.assertEqual(got[-1], ('script', 3))                 # another seat: the script path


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
        self.assertEqual((op, args['autostart'], args['set'], args['steam']), ('start', True, ['SEED=1'], True))


if __name__ == '__main__':
    unittest.main()
