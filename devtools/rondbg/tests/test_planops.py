"""planops.py and planrun.py: the op `plan`, the handshake, the runner's steps and its thread, and what direct orders
and the plan tell each other. The match is a View the test makes; orders go through the real dispatch to a fake game.
The runner's steps are called by the test; only ThreadTest lets the thread run."""
import threading
import time
import unittest
from dataclasses import replace
from unittest import mock

from _order_fixtures import FakeGame, daemon  # noqa: E402  (sets the path and the tests' own state)
import codedeps  # noqa: E402
import planclient  # noqa: E402
import planops  # noqa: E402
import planrun  # noqa: E402
import rules  # noqa: E402
from daemon import AGENT_SOURCES, Daemon  # noqa: E402
from orderturns import Turns  # noqa: E402
from plan import Said, ViewError, Want  # noqa: E402
from planwords import classify  # noqa: E402
from test_plan import Ask, event, house, unit, view  # noqa: E402
from test_planreport import race_view, wonder  # noqa: E402

ROWS = [{'player': 1, 'you': True, 'name': 'Agent Smith', 'nation': 'Americans', 'team': 0, 'defeated': False},
        {'player': 2, 'you': False, 'name': 'Rival', 'nation': 'Greeks', 'team': 1, 'defeated': False}]
FIRST = {'every': 60}


class Rpc:
    """The game's status, with the clock the test sets."""

    def __init__(self):
        self.now = {'mp': False, 'playing': True, 'frame': 0, 'paused': False, 'modal': False, 'pumpCalls': 1}

    def status(self):
        return dict(self.now)


class Reader:
    """planview.ViewReader's place: the view of the test's match at the game's time."""
    match = None

    def __init__(self, d):
        self.d, self.lost_events, self.rows, self.job_ms, self.closed = d, False, ROWS, 0.0, False

    def read(self, sites=()):
        self.match.reads += 1
        if self.match.silent:
            raise ViewError(self.match.silent)
        v = replace(self.match.view, t=self.d.game.rpc.now['frame'] / 15.0, frame=self.d.game.rpc.now['frame'],
                    paused=self.d.game.rpc.now['paused'])
        self.match.while_reading()
        self.match.view = replace(self.match.view, events=[])
        self.lost_events, self.match.lost = self.match.lost, False
        return v

    def forget(self):
        pass

    def close(self):
        self.closed = True


class FakeAsk(Ask):
    def __init__(self, _daemon):
        super().__init__(prices={'Farm': {'timber': 50}})
        self.forgot = []

    def forget(self, ids=()):
        self.forgot.append(list(ids))


class Case(unittest.TestCase):
    pack = {}
    threads = False

    def setUp(self):
        self.g = FakeGame()
        self.g.rpc = Rpc()
        self.d = daemon(self.g, sight='insight', play='wire')
        self.addCleanup(lambda: [p.stop() for p in self.d._patches])
        self.addCleanup(setattr, self.d, 'exiting', True)
        self.view = view(units=[unit(1, type='Hoplites'), unit(2, type='Hoplites'), unit(3)],
                         buildings=[house(2000)])
        self.reads, self.silent, self.lost, self.logged = 0, None, False, []
        self.while_reading = lambda: None
        self.call = self.got = None
        self.patch(planrun, '_log', self.logged.append)
        self.patch(planrun.plancamera.Camera, 'step', lambda *a: None)   # test_plancamera's; the fake game has none
        self.patch(planrun.planview, 'ViewReader', type('R', (Reader,), {'match': self}))
        self.patch(planrun.planask, 'GameAsk', FakeAsk)
        self.patch(planops, 'plan_rules', lambda: dict(self.pack))
        self.patch(planops, 'LOOK_S', 0.01)
        if not self.threads:
            self.patch(planrun.Runner, 'ensure', lambda runner: None)

    def patch(self, *what):
        p = mock.patch.object(*what)
        p.start()
        self.addCleanup(p.stop)

    def plan(self, slice_s=0, arrives=True, **args):
        """The op through the dispatch, as the MCP server sends it: a cont with the number of the pending call, and
        `got`, the last call whose answer came through. Its lines, or 'pending'. arrives: this answer does."""
        if args.get('cont'):
            args.setdefault('call', self.call)
        if self.got is not None:
            args.setdefault('got', self.got)
        rep = self.d._dispatch({'op': 'plan', 'args': dict(args, slice_s=slice_s, _source='mcp')})[0]
        self.assertTrue(rep['ok'], rep)
        self.call = rep['data'].get('call')
        if rep['data'].get('pending'):
            return 'pending'
        if arrives:
            self.got = self.call
        return rep['data']['lines']

    def shake(self, **args):
        lines = self.plan(handshake=FIRST, **args)
        self.assertTrue(lines[0].startswith('HANDSHAKE: '), lines)
        return lines

    def at(self, t, **more):
        """The match at game time t: one step of the runner."""
        self.g.rpc.now['frame'] = int(t * 15)
        self.view = replace(self.view, **more)
        self.d._plan.step()

    @property
    def book(self):
        return self.d._plan.book

    def sent(self):
        """The ids of each order the game got."""
        return [args['ids'] for kind, args in self.g.jobs if kind == 'order']

    def why(self, lines):
        """What the report says it came early for."""
        return lines[0].partition(', early: ')[2]


class CameraAndCheckTest(Case):
    def test_the_runner_moves_the_camera_outside_its_locks(self):
        self.shake()
        seen = []
        runner = self.d._plan

        def step(view, status, worn):
            free = runner.lock.acquire(blocking=False) and runner._stepping.acquire(blocking=False)
            seen.append((view.t, status['playing'], free))
            if free:
                runner._stepping.release()
                runner.lock.release()
        runner.camera.step = step
        self.at(10)
        self.assertEqual(seen, [(10.0, True, True)])

    def test_a_broken_play_check_wakes_the_agent(self):
        self.shake()
        line = 'PLAY CHECK at 1:00: C4 2 idle Citizens'
        checks = [line]
        self.d._play_check_wake = lambda: checks.pop(0) if checks else None
        self.at(5)
        self.at(16)                                         # gathered for 10 s
        self.assertIn(line, self.why(self.plan()))


class HandshakeTest(Case):
    def test_nothing_before_the_handshake(self):
        for args in ({}, {'rules': [{'rule': 'budget'}]}, {'orders': [{'verb': 'halt', 'ids': [1]}]}, {'now': True},
                     {'resync': True}, {'hold': True}, {'sync': {'every': 30}}):
            self.assertEqual(self.plan(**args), ['NO HANDSHAKE: call plan({handshake: {every: 60}}) first'], args)
        self.assertIsNone(self.d._plan)
        self.assertEqual((self.reads, self.g.jobs), (0, []))

    def test_handshake_answer(self):
        self.pack = {'citizens': None, 'work': None}
        lines = self.plan(handshake=FIRST)
        self.assertEqual(lines[:3], [
            'HANDSHAKE: ready. You are player 1, Agent Smith (Americans), team 1. Wire, Matrix Vision off',
            'sync every 60 s: the first report at 1:00',
            'rules you can set: citizens work budget custom (settings: api_reference({name: "plan"}))'])
        self.assertTrue(lines[3].startswith('FULL REPORT 1, 0:00'), lines[3])
        self.assertTrue(any(line.startswith('buildings: Barracks #2000') for line in lines), lines)

    def test_its_rules_and_orders_go_in_with_it(self):
        lines = self.shake(orders=[{'verb': 'halt', 'ids': [1]}, {'verb': 'dance'}])
        self.assertEqual(lines[3:5], ["refused: order entry 2 not added: unknown verb 'dance'", 'went in: order 1: halt'])
        self.assertIn('orders: 1 waiting: halt', lines)

    def test_handshake_waits_for_the_match(self):
        self.g.rpc.now.update(playing=False)
        self.d.last_start = {'autostart': True}
        self.assertEqual(self.plan(handshake=FIRST), 'pending')
        self.assertEqual(self.plan(cont=True), 'pending')
        self.g.rpc.now.update(playing=True)
        self.silent = 'your player record cannot be read'         # the first moments of a match
        self.assertEqual(self.plan(cont=True), 'pending')
        self.silent = None
        self.assertTrue(self.plan(cont=True)[0].startswith('HANDSHAKE: ready. '))

    def test_a_match_that_never_plays(self):
        self.g.rpc.now.update(playing=False)
        self.d.last_start = {'autostart': True}
        self.plan(handshake=FIRST)
        self.d._plan_call.began -= planops.LOADING_S
        self.assertIn('HANDSHAKE: no match yet: starting', self.plan(cont=True)[0])
        self.g.rpc.now.update(playing=True)
        self.silent = 'the job timed out'
        self.plan(handshake=FIRST)
        self.d._plan_call.reading -= planops.READING_S
        self.assertEqual(self.plan(cont=True), ['HANDSHAKE: the match cannot be read: the job timed out'])
        self.assertIsNone(self.d._plan)

    def test_handshake_says_why_not(self):
        def why():
            lines = self.plan(handshake=FIRST)
            self.assertEqual((len(lines), self.d._plan), (1, None))
            return lines[0]
        self.d.play_mode = 'lmh'
        self.assertIn('HANDSHAKE: Play-by-LMH: ', why())
        self.d.play_mode, self.d.player = 'wire', 'you'
        self.assertIn('HANDSHAKE: the person plays this game', why())
        self.d.player = 'agent'
        self.g.rpc.now['playing'] = False
        self.assertEqual(why(), 'HANDSHAKE: no match: the game is at its menus')
        self.d.game = None
        self.assertIn('HANDSHAKE: no match: there is no game', why())
        self.d.game = self.g
        self.d._sweep = mock.Mock(id='sw-1', done=threading.Event())
        self.assertIn('HANDSHAKE: a seed sweep holds the game', why())
        self.assertIn('a seed sweep holds the game', self.d.handle({'op': 'plan'})['error'])

    def test_the_persons_hold_stands_in_place_of_ready(self):
        self.shake()
        self.book.change(hold=True, by_person=True)
        lines = self.shake()
        self.assertTrue(lines[0].startswith('HANDSHAKE: the person holds the orders. You are player 1'), lines[0])
        self.assertIn('HOLD: the person holds the orders; nothing is sent', lines)

    def test_second_handshake_keeps_rules_and_orders(self):
        self.shake(rules=[{'rule': 'budget', 'keep': {'food': 50}}], orders=[{'verb': 'halt', 'ids': [1]}])
        first = self.d._plan
        self.at(10)
        lines = self.plan(handshake={'every': 30})
        self.assertIs(self.d._plan, first)
        self.assertEqual(lines[1], 'sync every 30 s: the next report at 0:40')
        self.assertEqual((list(self.book.rules_on), len(self.book.orders)), (['budget'], 1))
        self.assertEqual(self.plan(handshake={})[1], 'sync every 30 s: the next report at 0:40')

    def test_bad_sync_times_change_nothing(self):
        for bad in ({'every': 5}, {'every': 'often'}, {'each': 60}, 60):
            self.assertIn('error', self.d.handle({'op': 'plan', 'args': {'handshake': bad}}), bad)
        self.assertIsNone(self.d._plan)
        self.shake()
        rep = self.d.handle({'op': 'plan', 'args': {'sync': {'every': 999}, 'orders': [{'verb': 'halt', 'ids': [1]}]}})
        self.assertIn('sync every 10 to 300', rep['error'])
        self.assertEqual(self.book.orders, [])

    def test_engine_restart_asks_for_a_handshake(self):
        self.assertEqual(self.plan(cont=True), ['HANDSHAKE ENDED: the engine started again; the rules and orders are '
                                                'gone'])
        self.assertIn('NO HANDSHAKE', self.plan()[0])


class MatchEndTest(Case):
    def test_new_match_ends_the_sleep(self):
        self.shake()
        reader = self.d._plan.reader
        self.assertEqual(self.plan(), 'pending')
        self.g.pid = 4
        self.d._plan.step()
        line = 'HANDSHAKE ENDED: a new match started; the rules and orders are gone'
        self.assertEqual(self.plan(cont=True), [line])
        self.assertTrue(reader.closed)
        self.assertIn('NO HANDSHAKE', self.plan()[0])

    def test_a_new_match_is_noticed_before_a_change_goes_in(self):
        self.shake()
        self.at(500)
        self.g.rpc.now['frame'] = 30                    # the frame went back: a new battle in the same process
        self.assertIn('HANDSHAKE ENDED: a new match started', self.plan(sync={'every': 30}, orders=[
            {'verb': 'halt', 'ids': [1]}])[0])
        lines = self.shake()
        self.assertEqual(self.book.orders, [])
        self.assertEqual(lines[1], 'sync every 60 s: the first report at 1:02')

    def test_the_match_over_gives_a_last_report(self):
        self.shake()
        self.at(5, events=[event('died', id=3, name='Citizen')])
        self.g.rpc.now['playing'] = False
        self.d._plan.step()
        lines = self.plan()
        self.assertEqual(self.why(lines), 'the match is over')
        self.assertIn('lost: Citizen #3', '\n'.join(lines))
        self.assertEqual(lines[-1], 'HANDSHAKE ENDED: the match is over; the rules and orders are gone')

    def test_a_message_as_the_match_ends(self):
        """Unread news of the person's does not keep the end of the match from being told."""
        for how, line in (({'playing': False}, planrun.MATCH_OVER), ({'frame': 3}, planrun.NEW_MATCH)):
            for asleep in (True, False):
                with self.subTest(line=line, asleep=asleep):
                    self.g.rpc.now.update(playing=True, frame=0)
                    self.shake()
                    self.at(5)
                    if asleep:
                        self.assertEqual(self.plan(), 'pending')
                    self.g.rpc.now.update(how)
                    self.d._plan.step()
                    self.d.inbox.post('again please')
                    self.assertEqual(self.plan(cont=asleep)[-1], line)
                    self.d.inbox.take()

    def test_the_match_ends_while_a_message_is_answered(self):
        self.shake()
        self.at(5)
        runner = self.d._plan
        self.d.inbox.post('hello')

        def early(*_args):
            runner.end(planrun.NEW_MATCH)
        with mock.patch.object(runner, 'early', early):
            self.assertEqual(self.plan(), [planrun.NEW_MATCH])

    def test_a_loaded_save_is_another_match(self):
        """Its frame may be higher than the one before: the engine's count of matches set up tells."""
        self.g.rpc.now['matches'] = 1
        self.shake(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}])
        self.at(100)
        self.g.rpc.now['matches'] = 2
        self.assertEqual(self.plan(), [planrun.NEW_MATCH])
        self.shake()
        self.assertEqual(self.book.orders, [])

    def test_a_save_being_written_is_not_the_end(self):
        """The game clears `playing` while it writes a save."""
        self.shake(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}])
        self.g.rpc.now.update(playing=False, saving=True)
        self.at(1)
        self.assertEqual(self.plan(), 'pending')
        self.g.rpc.now.update(playing=True, saving=False)
        self.at(2)
        self.assertEqual(self.sent(), [[1]])

    def test_the_game_gone(self):
        self.shake()
        self.d.game = None
        self.assertEqual(self.plan(), ['HANDSHAKE ENDED: the game ended; the rules and orders are gone'])


class SleepTest(Case):
    def test_the_report_at_the_sync_time(self):
        self.shake()
        self.at(59)
        self.assertEqual(self.plan(), 'pending')
        self.at(60)
        self.assertTrue(self.plan(cont=True)[0].startswith('REPORT 2, 0:00 to 1:00'))
        self.assertEqual(self.plan(hold=False), 'pending')
        self.assertEqual(self.d._plan.desk.next_due, 120)

    def quiet_at(self, t, **args):
        """A handshake at 0:00, the report at t, and a call that answers it: the next sync time."""
        self.d._plan = None
        self.g.rpc.now['frame'] = 0
        self.shake()
        self.at(t)
        self.assertIn('REPORT 2', self.plan()[0])
        self.plan(**args)
        return self.d._plan.desk.next_due

    def test_what_a_call_brings_beside_the_plan_leaves_it_quiet(self):
        with mock.patch.object(self.d, 'op_reply'), mock.patch.object(planops.planbrief, 'keep_lesson', lambda *a: 'kept'):
            for args in ({}, {'reply': 'fine'}, {'reply': 'fine', 'check': True}, {'lesson': 'x'}, {'notes': 'x'},
                         {'orders': [], 'drop': []}):
                with self.subTest(args):
                    self.assertEqual(self.quiet_at(60, **args), 180)

    def test_anything_for_the_plan_keeps_the_sync_time(self):
        for args in ({'orders': [{'verb': 'halt', 'ids': [1]}]}, {'orders': [{'verb': 'dance'}]}, {'drop': ['orders']},
                     {'rules': [{'rule': 'none'}]}, {'first': [1]}, {'hold': True}, {'hold': False},
                     {'sync': {'every': 60}}, {'sync': {}}, {'now': True}, {'resync': True}, {'handshake': FIRST}):
            with self.subTest(args):
                self.assertEqual(self.quiet_at(60, **args), 120)

    def test_now_in_a_quiet_gap_gives_the_report_at_once(self):
        self.assertEqual(self.quiet_at(60), 180)
        self.at(90)
        self.assertEqual(self.plan(now=True)[0], 'REPORT 3, 1:00 to 1:30')
        self.assertEqual(self.d._plan.desk.next_due, 150)

    def test_a_message_in_a_quiet_gap_ends_it(self):
        self.assertEqual(self.quiet_at(60), 180)
        self.at(90)
        self.d.inbox.post('attack now')
        self.assertEqual(self.why(self.plan()), 'a message for you')
        self.assertEqual(self.d._plan.desk.next_due, 150)

    def test_orders_after_a_cancelled_quiet_call_bring_the_report_without_an_alarm(self):
        self.assertEqual(self.quiet_at(60), 180)
        self.at(150)
        self.assertEqual(self.plan(orders=[{'verb': 'halt', 'ids': [1]}]), 'pending')
        self.at(151)
        self.assertEqual(self.plan(cont=True)[0], 'REPORT 3, 1:00 to 2:31')

    def test_changes_go_in_before_the_sleep_and_once(self):
        self.shake()
        self.assertEqual(self.plan(orders=[{'verb': 'halt', 'ids': [1]}]), 'pending')
        self.assertEqual(self.plan(cont=True), 'pending')
        self.assertEqual(len(self.book.orders), 1)
        self.assertEqual(self.plan(orders=[{'verb': 'halt', 'ids': [2]}, {'verb': 'dance'}], drop='7', first=['1']), [
            'refused: drop: there is no open order 7', "refused: order entry 2 not added: unknown verb 'dance'",
            'went in: order 2: halt', planops.SLEEP_ON])

    def test_now_gives_the_report_at_once(self):
        self.shake()
        self.at(10)
        self.assertTrue(self.plan(now=True)[0].startswith('REPORT 2, 0:00 to 0:10'))
        self.assertEqual(self.d._plan.desk.next_due, 70)

    def test_resync_checks_the_orders(self):
        self.shake(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}])
        self.at(1)
        self.assertEqual(self.book.orders[0].state, 'under way')
        self.g.rpc.now['frame'] = 60
        self.view = replace(self.view, units=[unit(1, 50, 50), unit(3)])
        lines = self.plan(resync=True)
        self.assertTrue(lines[0].startswith('FULL REPORT'), lines)
        self.assertIn('orders: 1 done: move to (50, 50)', lines)
        self.silent = 'the job timed out'
        self.assertEqual(self.plan(resync=True), ['RESYNC: the match cannot be read: the job timed out'])

    def test_message_wakes_while_paused(self):
        self.shake()
        self.g.rpc.now['paused'] = True
        self.at(5)
        self.assertEqual(self.plan(), 'pending')
        self.d.inbox.post('attack now')
        self.got = self.call
        rep = self.d.handle({'op': 'plan', 'args': {'cont': True, 'call': self.call, '_source': 'mcp'}})   # 300 s
        self.assertEqual(self.why(rep['data']['lines']), 'a message for you')
        self.assertTrue(any('attack now' in line for line in rep['messages']))
        self.assertEqual(self.plan(), 'pending')

    def test_pending_reply_keeps_messages(self):
        self.shake()
        self.d.inbox.post('hello')
        rep = self.d.add_messages('plan', {'ok': True, 'data': {'pending': True}}, 'mcp')
        self.assertNotIn('messages', rep)
        self.assertTrue(self.d.inbox.waiting())

    def test_a_message_ends_the_handshakes_wait(self):
        self.g.rpc.now.update(playing=False)
        self.d.last_start = {'autostart': True}
        self.assertEqual(self.plan(handshake=FIRST), 'pending')
        self.d.inbox.post('hello')
        rep = self.d.handle({'op': 'plan', 'args': {'handshake': FIRST, 'slice_s': 1, '_source': 'mcp'}})
        self.assertIn('a message for you', rep['data'].get('lines', [''])[0])
        self.assertIn('then send this same handshake again', rep['data']['lines'][0])
        self.assertTrue(any('hello' in line for line in rep['messages']))
        self.g.rpc.now.update(playing=True)
        self.shake()

    def test_a_look_during_a_step_leaves_its_time_alone(self):
        """A call looks at the game while the runner reads: the step still stamps the time it read."""
        self.shake()

        def look():
            self.g.rpc.now['frame'] = 64 * 15
            self.while_reading = lambda: None
            self.assertEqual(self.plan(sync={'every': 60}), 'pending')
        self.at(58)
        self.d._plan.desk.set_every(60, 0)
        self.while_reading = look
        self.at(59)
        self.assertEqual(self.d._plan.desk._stamp[1], 59)

    def test_the_sleep_ends_after_300_s(self):
        self.shake()
        self.at(5)
        self.plan()
        self.d._plan_call.began -= planops.SLEEP_S
        self.assertEqual(self.plan(cont=True), ['no report yet: the next is due at 1:00, the match is at 0:05; call '
                                                'plan({}) again'])

    def test_a_silent_runner_is_out_of_sync(self):
        self.shake()
        clock = [time.time() + 6]
        self.d._plan.desk._clock = lambda: clock[0]
        self.assertEqual(self.plan(), ['OUT OF SYNC: report 2 was due at 1:00; the last is 1, from 0:00 (the runner '
                                       'stopped)'])

    def test_report_in_timeline(self):
        self.d.recorder = mock.Mock()
        self.shake()
        self.at(60)
        self.plan()
        told = [c.args[0] for c in self.d.recorder.handed_over.call_args_list]
        self.assertEqual([t.split(',')[0] for t in told], ['FULL REPORT 1', 'REPORT 2'])
        self.d.recorder.handed_over.side_effect = OSError
        self.at(120)
        self.assertIn('REPORT 3', self.plan()[0])


class LostAnswerTest(Case):
    """An answer whose call was cancelled never reached the agent: what it told is told again, and only then."""

    def heads(self, lines):
        return [line.split(',')[0] for line in lines if line.startswith(('REPORT', 'FULL REPORT'))]

    def test_a_lost_report_comes_with_the_next_call(self):
        self.d.recorder = mock.Mock()
        self.shake()
        self.at(60)
        self.assertEqual(self.heads(self.plan(arrives=False)), ['REPORT 2'])
        self.assertEqual(self.heads(self.plan(arrives=False)), ['REPORT 2'])
        self.at(120)
        self.assertEqual(self.heads(self.plan(orders=[{'verb': 'halt', 'ids': [1]}])), ['REPORT 2', 'REPORT 3'])
        self.assertEqual(self.plan(), 'pending')
        self.assertEqual(len(self.book.orders), 1)
        told = [c.args[0].split(',')[0] for c in self.d.recorder.handed_over.call_args_list]
        self.assertEqual(told, ['FULL REPORT 1', 'REPORT 2', 'REPORT 3'])

    def test_a_cont_gets_the_lost_answer_once_more(self):
        self.shake()
        self.assertEqual(self.plan(), 'pending')
        self.at(60)
        lost = self.plan(cont=True, arrives=False)
        self.assertEqual(self.heads(lost), ['REPORT 2'])
        self.assertEqual(self.plan(cont=True), lost)
        self.assertEqual(self.plan(cont=True), ['call %d is answered; call plan({}) to sleep on' % self.got])
        self.assertEqual(self.plan(), 'pending')

    def test_a_cont_with_another_number_takes_nothing(self):
        self.shake()
        self.assertEqual(self.plan(), 'pending')
        self.assertEqual(self.plan(), 'pending')
        self.at(60)
        now = self.call
        self.assertEqual(self.plan(cont=True, call=now - 1), ['a newer plan call took over'])
        for wrong in (now + 1, None, 'x'):
            self.assertEqual(self.plan(cont=True, call=wrong), ['cont goes with the call number of the pending answer; '
                                                                'call plan({}) to sleep on'])
        self.assertEqual(self.d._plan.desk.unhanded, 1)
        self.assertEqual(self.heads(self.plan(cont=True, call=now)), ['REPORT 2'])

    def test_every_answer_names_its_call(self):
        rep = self.d.handle({'op': 'plan', 'args': {'handshake': FIRST, '_source': 'mcp'}})['data']
        self.assertEqual(rep['call'], 1)
        rep = self.d.handle({'op': 'plan', 'args': {'slice_s': 0, '_source': 'mcp', 'got': 1}})['data']
        self.assertEqual(rep, {'pending': True, 'call': 2})

    def test_a_lost_end_is_told_again(self):
        self.shake()
        self.at(60)
        self.assertEqual(self.heads(self.plan(arrives=False)), ['REPORT 2'])
        self.g.rpc.now['playing'] = False
        for _ in range(2):
            lines = self.plan(arrives=False)
            self.assertEqual((self.heads(lines), lines[-1]), (['REPORT 2', 'REPORT 3'], planrun.MATCH_OVER))
        self.assertEqual(self.plan()[-1], planrun.MATCH_OVER)
        self.assertEqual(self.plan(), [planops.NO_HANDSHAKE])

    def test_a_lost_report_comes_with_the_end_the_runner_saw(self):
        self.shake()
        self.at(60)
        self.plan(arrives=False)
        self.g.rpc.now['playing'] = False
        self.d._plan.step()
        lines = self.plan()
        self.assertEqual((self.heads(lines), lines[-1]), (['REPORT 2', 'REPORT 3'], planrun.MATCH_OVER))

    def test_a_handshake_after_a_lost_end_says_why_too(self):
        self.shake()
        self.at(5)
        self.g.rpc.now['playing'] = False
        self.plan(arrives=False)
        self.g.rpc.now.update(playing=True, frame=0)
        lines = self.shake()
        self.assertEqual(lines[3], planrun.MATCH_OVER)
        self.assertEqual(self.heads(lines), ['FULL REPORT 1'])
        self.at(60)
        self.assertEqual(self.heads(self.plan()), ['REPORT 2'])

    def overtaken(self, name, during, **args):
        """A call that is not asleep is cancelled inside Runner.<name>, where a new call of the agent's comes in: what
        that one gets, and what the call after it gets."""
        self.shake()
        self.at(5)
        self.d._plan.desk.publish('REPORT 2, waits', 5, True)
        got, real = [], getattr(planrun.Runner, name)

        def slow(runner, *more, **kw):
            p.stop()
            if during == 'before':
                got.append(self.plan())
                return real(runner, *more, **kw)
            back = real(runner, *more, **kw)
            got.append(self.plan())
            return back
        p = mock.patch.object(planrun.Runner, name, slow)
        p.start()
        with self.subTest(args):
            old = self.d._dispatch({'op': 'plan', 'args': dict(args, slice_s=0, got=self.got, _source='mcp')})[0]
            self.assertEqual(old['data']['lines'], ['a newer plan call took over'])
        self.at(65)
        got.append(self.plan())
        return got

    def test_a_cancelled_resync_takes_nothing(self):
        """It still reads the game when the next call comes. Report 2 stays with that one, and the full report, which
        took the news with it, is there for the one after."""
        first, second = self.overtaken('refresh', 'after', resync=True)
        self.assertEqual(self.heads(first), ['REPORT 2'])
        self.assertEqual(self.heads(second), ['FULL REPORT 3', 'REPORT 4'])

    def test_a_cancelled_call_for_the_report_takes_nothing(self):
        first, second = self.overtaken('early', 'before', now=True)
        self.assertEqual(self.heads(first), ['REPORT 2'])
        self.assertEqual(self.heads(second), ['REPORT 3', 'REPORT 4'])

    def test_an_overtaken_call_says_what_went_in(self):
        """Its changes are in, though the newer call has the report."""
        self.shake()
        self.at(5)
        real = planrun.Runner.early

        def early(runner, *given):
            self.d._plan_call = planops._Call(99, False, None, {}, False, False)
            runner.desk.settle(self.got, 99)
            return real(runner, *given)
        with mock.patch.object(planrun.Runner, 'early', early):
            lines = self.plan(arrives=False, now=True, orders=[{'verb': 'halt', 'ids': [1]}, {'verb': 'dance'}])
        self.assertEqual(lines, ["refused: order entry 2 not added: unknown verb 'dance'",
                                 'went in: order 1: %s' % self.book.orders[0].text, 'a newer plan call took over'])

    def test_a_cancelled_handshake_or_resync_throws_nothing_away(self):
        """The newer call has come and has taken nothing yet when the old one finishes its full report."""
        for args in ({'handshake': FIRST}, {'resync': True}):
            with self.subTest(args):
                self.d._plan = None
                self.full_report_overtaken(args)

    def full_report_overtaken(self, args):
        self.shake()
        self.at(5)
        self.d._plan.desk.publish('REPORT 2, waits', 5, True)
        real = planrun.Runner.full

        def full(runner, *given, **more):
            self.d._plan_call = planops._Call(99, False, None, {}, False, False)
            runner.desk.settle(self.got, 99)
            return real(runner, *given, **more)
        with mock.patch.object(planrun.Runner, 'full', full):
            self.assertEqual(self.plan(arrives=False, **args)[-1], 'a newer plan call took over')
        self.assertEqual(self.heads(self.d._plan.desk.collect(0, lambda: False, 99)['texts']),
                         ['REPORT 2', 'FULL REPORT 3'])

    def test_a_full_report_stands_for_the_lost_ones(self):
        self.shake()
        self.at(60)
        self.plan(arrives=False)
        self.assertEqual(self.heads(self.shake()), ['FULL REPORT 3'])
        self.assertEqual(self.plan(), 'pending')


class WakeTest(Case):
    def early(self):
        lines = self.plan()
        return None if lines == 'pending' else self.why(lines)

    def test_an_attack_wakes_and_puts_the_sync_time_off(self):
        self.shake()
        self.at(31, events=[dict(event('attacked', id=1, b=7), a=1, x=10, y=10)])
        self.assertEqual(self.early(), '1 Hoplites under attack (player 2) at (10, 10)')
        self.assertEqual(self.d._plan.desk.next_due, 91)

    def test_a_regular_report_follows_an_early_one_by_the_sync_time(self):
        self.shake()
        hit = dict(event('attacked', id=1, b=7), a=1, x=10, y=10)
        told = []
        for t in range(1, 131):
            self.at(t, events=[hit] if t % 11 == 0 else [])
            lines = self.plan()
            if lines != 'pending':
                self.assertNotIn('OUT OF SYNC', lines[0])
                told.append((t, bool(self.why(lines))))
        self.assertEqual(told, [(11, True), (71, False)])

    def test_an_unhanded_report_is_not_followed_by_another_early_one(self):
        self.shake()
        for t, x in ((10, 10), (25, 22), (40, 22)):         # in the open, then in Washington
            self.at(t, events=[dict(event('attacked', id=1, b=7), a=1, x=x, y=x)])
        self.assertEqual(self.d._plan.desk.unhanded, 1)
        self.assertIn('under attack', self.early())
        self.at(41)
        self.assertIn('under attack', self.early())     # the later ones were kept

    def test_rival_starts_your_wonder_wakes(self):
        self.shake()
        mine, nations = wonder(1, 5, 2031), {1: 'Romans', 2: 'Greeks'}
        self.at(1, wonders=[mine], nations=nations)
        self.at(2, wonders=[mine, wonder(2, 1)])
        self.at(12)
        self.assertEqual(self.early(), 'the Greeks started Pyramids, which you are building')
        self.at(40)
        self.assertIsNone(self.early())

    def test_overtaken_wakes_with_margin(self):
        told, v = [], race_view(0, 40, 20)
        self.view = replace(self.view, wonders=v.wonders, nations=v.nations)
        self.shake()
        for t in range(1, 50):
            v = race_view(t, 40, 20 + t)
            self.at(t, units=v.units, wonders=v.wonders, nations=v.nations)
            why = self.early()
            if why:
                told.append(why)
        self.assertEqual(len(told), 1, told)
        self.assertIn('the Greeks now finish Pyramids before you', told[0])

    def test_a_window_and_the_end_of_the_fight(self):
        self.shake()
        self.g.rpc.now['modal'] = True
        self.at(1)
        self.assertEqual(self.early(), 'a window waits for an answer (modal reads it)')
        self.at(2)
        self.assertIsNone(self.early())
        self.d._plan.reader.rows = [ROWS[0], dict(ROWS[1], defeated=True)]
        self.at(3)
        self.assertEqual(self.early(), 'the match is decided: victory')

    def test_an_empty_list_wakes_once(self):
        self.shake(orders=[{'verb': 'halt', 'ids': [1]}])
        self.at(1)
        self.at(11)
        self.assertEqual(self.early(), 'the order list is empty')
        self.at(60)
        self.assertNotIn('empty', ' '.join(self.plan()))


    def test_what_a_report_told_does_not_wake_again(self):
        """now, resync, a message: each report takes the held wakes with it."""
        def hit(t):
            self.at(t, events=[dict(event('attacked', id=1, b=7), a=1, x=10, y=10)])

        def message():
            self.d.inbox.post('hello')
            lines = self.plan()
            self.d.inbox.take()
            return lines
        self.shake()
        for t, ask in ((60, lambda: self.plan(now=True)), (180, lambda: self.plan(resync=True)), (300, message)):
            self.at(t)
            self.plan()
            hit(t + 5)
            self.assertIn('under attack', self.early())
            hit(t + 8)
            self.assertIsNone(self.early())             # too soon for another: held
            self.assertEqual(sum('under attack' in line for line in ask()), 1, t)
            self.at(t + 20)
            self.assertIsNone(self.early(), t)


class PersonTest(Case):
    """The window's line with its Hold button, and what the feed hears of the runner."""
    MOVE = {'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}

    def press(self, hold, source='viewer'):
        return self.d._dispatch({'op': 'plan_hold', 'args': {'hold': hold, '_source': source}})[0]

    def status(self):
        return self.d.plan_status()

    def told(self):
        return [(m['kind'], m['text']) for m in self.d.inbox.take()]

    def test_person_hold_beats_agent(self):
        self.shake()
        self.assertTrue(self.press(True)['ok'])
        lines = self.plan(hold=False, orders=[self.MOVE])
        self.assertIn('refused: hold: the person holds the orders; only the person can release them', lines)
        self.at(1)
        self.assertEqual((self.sent(), self.status()['by_person']), ([], True))
        self.assertTrue(self.press(False)['ok'])
        self.at(2)
        self.assertEqual(self.sent(), [[1]])

    def test_only_the_viewer_presses(self):
        self.shake()
        for source in ('mcp', 'cli', 'plan', 'host', 'hook', None):
            rep = self.press(True, source) if source else self.d._dispatch({'op': 'plan_hold', 'args': {'hold': True}})[0]
            self.assertFalse(rep['ok'], source)
        self.book.hold(by_person=True)
        for source in ('mcp', 'cli'):
            self.assertFalse(self.press(False, source)['ok'], source)
        self.assertTrue(self.book.held_by_person)

    def test_a_press_needs_a_plan_and_a_bool(self):
        self.assertIn('no standing orders', self.press(True)['error'])
        self.shake()
        self.assertFalse(self.press('yes')['ok'])
        self.assertFalse(self.book.held)

    def test_a_hold_counts_while_the_runner_holds_its_lock(self):
        self.shake()
        inside, go = threading.Event(), threading.Event()

        def busy():
            with self.d._plan.lock:
                inside.set()
                go.wait(10)
        holder = threading.Thread(target=busy, daemon=True)
        holder.start()
        self.addCleanup(holder.join, 5)
        self.addCleanup(go.set)
        self.assertTrue(inside.wait(5))
        got = []
        t = threading.Thread(target=lambda: got.append((self.status(), self.press(True), self.status())), daemon=True)
        t.start()
        t.join(2)
        self.assertEqual(len(got), 1, 'the press or the status waited for the lock')
        self.assertEqual((got[0][1]['ok'], got[0][2]['held']), (True, True))
        self.patch(planops, 'LOCK_S', 0.01)
        self.assertIn('press Go on again', self.press(False)['error'])
        self.assertTrue(self.book.held_by_person)

    def test_the_agent_is_told_of_a_press_once(self):
        self.shake()
        self.d.inbox.take()
        self.press(True)
        self.press(True)
        told = self.told()
        self.assertEqual([kind for kind, _ in told], ['hold'])
        self.assertIn('only they can release it', told[0][1])
        self.press(False)
        self.press(False)
        self.assertEqual([kind for kind, _ in self.told()], ['go_on'])

    def test_go_on_releases_the_agents_hold_too(self):
        self.shake(hold=True)
        self.assertEqual((self.status()['held'], self.status()['by_person']), (True, False))
        self.press(False)
        self.assertFalse(self.book.held)
        self.assertIn('your own hold', self.told()[-1][1])

    def test_the_person_makes_the_agents_hold_theirs(self):
        self.shake(hold=True)
        self.press(True)
        self.assertEqual((self.status()['held'], self.status()['by_person']), (True, True))
        self.assertIn('refused: hold: the person holds the orders; only the person can release them',
                      self.plan(hold=False, orders=[self.MOVE]))
        self.at(1)
        self.assertEqual(self.sent(), [])

    def test_the_match_ending_wakes_the_feed(self):
        self.shake()
        self.at(5)
        self.g.rpc.now['playing'] = False
        self.d._plan.step()
        self.assertEqual([r['args']['why'] for r in list(self.d.hub.recent) if r.get('op') == 'plan_wake'],
                         ['the match is over'])

    def test_status(self):
        self.assertIsNone(self.status())
        self.shake(rules=[{'rule': 'budget', 'keep': {'food': 50}}], orders=[self.MOVE, {'verb': 'halt', 'ids': [2]}])
        want = {'rules': 1, 'orders': 2, 'held': False, 'by_person': False, 'barred': ''}
        self.assertEqual(self.status(), want)
        self.book.orders[0].state = 'done'
        self.assertEqual(self.status()['orders'], 1)
        self.d.play_mode = 'lmh'
        self.assertEqual(self.status()['barred'], 'lmh')
        self.d.player = 'you'
        self.assertEqual(self.status()['barred'], 'you')
        self.d._plan.end(planrun.NEW_MATCH)
        self.assertIsNone(self.status())

    def test_a_wake_goes_to_the_feed_with_its_reason(self):
        self.shake()
        wakes = []
        self.patch(self.d.actions, 'record', lambda source, op, args, *a, **k:
                   wakes.append((source, args['why'])) if op == 'plan_wake' else None)
        self.at(31, events=[dict(event('attacked', id=1, b=7), a=1, x=10, y=10)])
        self.assertEqual(wakes, [('plan', '1 Hoplites under attack (player 2) at (10, 10)')])
        self.plan()
        self.at(60)                                 # a report at its sync time wakes nobody early
        self.assertEqual(len(wakes), 1)


class FeedTest(Case):
    """One row in the action log for each thing the runner sends, whichever path ran it."""

    def rows(self):
        return [r for r in list(self.d.hub.recent) if r.get('type') == 'action']

    def send(self, **args):
        before = len(self.rows())
        reply = self.d._plan_dispatch(planrun.plan.Send(1, Want(args, {}, '')), self.d._plan.key)
        return reply, self.rows()[before:]

    def test_explore_by_script_is_recorded(self):
        self.shake()
        self.patch(Daemon, 'op_eval', lambda d, *a, **k: {})
        self.patch(Daemon, '_limit_me', lambda d, g, what: 1)
        reply, rows = self.send(army=True, order='explore', x=5, y=6, ids=[1])
        self.assertTrue(reply['ok'], reply)
        self.assertEqual([(r['op'], r['source'], r['args']['order'], r['args']['plan']) for r in rows],
                         [('army', 'plan', 'explore', 'order 1')])

    def test_an_explore_no_unit_took_is_a_failure(self):
        self.shake(orders=[{'army': True, 'order': 'explore', 'x': 5, 'y': 6, 'ids': [1]}])
        self.patch(Daemon, 'op_eval', mock.Mock(side_effect=RuntimeError('no such unit')))
        self.patch(Daemon, '_limit_me', lambda d, g, what: 1)
        self.at(1)
        self.assertIn('no unit was ordered', self.rows()[-1]['result']['error'])
        self.assertEqual((self.book.orders[0].state, self.book.orders[0].why),
                         ('failed', 'explore: no unit was ordered: 1 (no such unit)'))

    def test_a_refused_army_order_is_recorded(self):
        self.shake()
        reply, rows = self.send(army=True, order='move', x=5, y=6, type='Nonexistent')
        self.assertFalse(reply['ok'])
        self.assertEqual([(r['op'], r['args']['plan']) for r in rows], [('army', 'order 1')])
        self.assertIn('no units of yours match', rows[0]['result']['error'])

    def test_a_send_is_logged_for_its_own_match(self):
        self.shake()
        key, before, self.d._plan = self.d._plan.key, len(self.rows()), None      # another handshake is at work
        self.d._plan_dispatch(planrun.plan.Send(1, Want({'verb': 'move', 'ids': [1], 'x': 5, 'y': 6}, {}, '')), key)
        self.assertEqual([r['args']['plan_match'] for r in self.rows()[before:]], [str(key)])

    def test_an_army_move_is_one_row(self):
        self.shake()
        reply, rows = self.send(army=True, order='move', x=5, y=6, ids=[1])
        self.assertTrue(reply['ok'], reply)
        self.assertEqual([(r['op'], r['args']['verb']) for r in rows], [('order', 'move')])

    def test_a_refused_order_is_one_row_of_its_match(self):
        self.shake()
        reply, rows = self.send(verb='dance', ids=[1])
        self.assertFalse(reply['ok'])
        self.assertEqual([(r['op'], r['args']['plan_match']) for r in rows], [('order', str(self.d._plan.key))])

    def test_outside_a_plan_the_log_stays(self):
        rep = self.d._dispatch({'op': 'army', 'args': {'order': 'move', 'x': 5, 'y': 6, 'type': 'Nonexistent',
                                                       '_source': 'mcp'}})[0]
        self.assertFalse(rep['ok'])
        self.assertEqual(self.rows(), [])


class SwitchTest(Case):
    ORDER = {'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}

    def busy(self):
        """Someone holds the runner's lock, as a tick does while the game is slow."""
        inside, go = threading.Event(), threading.Event()

        def hold():
            with self.d._plan.lock:
                inside.set()
                go.wait(10)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        self.assertTrue(inside.wait(5))

        def end():
            go.set()
            t.join(5)
        self.addCleanup(end)
        return end

    def test_a_hold_does_not_wait_for_a_slow_game(self):
        self.shake()
        self.busy()
        got = []
        t = threading.Thread(target=lambda: got.append(self.plan(hold=True)), daemon=True)
        t.start()
        t.join(2)
        self.assertEqual((got, self.book.held), (['pending'], True))

    def test_other_changes_wait_and_go_in_with_a_later_slice(self):
        self.patch(planops, 'LOCK_S', 0.01)
        self.shake()
        end = self.busy()
        got = []
        t = threading.Thread(target=lambda: got.append(self.plan(hold=True, orders=[self.ORDER])), daemon=True)
        t.start()
        t.join(2)
        self.assertEqual((got, self.book.held, self.book.orders), (['pending'], True, []))
        end()
        self.assertEqual(self.plan(cont=True), 'pending')
        self.assertEqual(self.plan(cont=True), 'pending')
        self.assertEqual(len(self.book.orders), 1)

    def test_a_message_or_a_newer_call_ends_the_wait_for_a_busy_runner(self):
        """Without slices, and in the first moments of the next slice."""
        self.patch(planops, 'LOCK_S', 60)
        self.shake()
        end = self.busy()
        for slice_s in (None, 1):
            for newer in (False, True):
                with self.subTest(slice_s=slice_s, newer=newer):
                    got = []
                    t = threading.Thread(target=lambda: got.append(self.plan(slice_s, hold=True, orders=[self.ORDER])),
                                         daemon=True)
                    last = self.d._plan_call
                    t.start()
                    while self.d._plan_call is last and t.is_alive():
                        time.sleep(0.001)
                    if newer:
                        self.d._plan_call = planops._Call(99, False, None, {}, False, False)
                    else:
                        self.d.inbox.post('hello')
                    t.join(2)
                    self.d.inbox.take()
                    self.assertEqual(got, [[('a newer plan call took over' if newer else 'a message for you') +
                                            ('; ' if newer else '; the runner is busy with the game: ') +
                                            'nothing of this call went in but the hold' +
                                            ('; send it again' if newer else '; answer, then send it again')]])
        end()
        self.assertEqual((self.book.held, self.book.orders), (True, []))

    def test_a_hold_stops_what_the_tick_decided(self):
        self.shake(orders=[self.ORDER])
        real = self.book.tick

        def tick(*args, **more):
            sends = real(*args, **more)
            self.book.hold()
            return sends
        self.book.tick = tick
        self.at(1)
        self.assertEqual((self.sent(), self.book.orders[0].state, self.book.orders[0].pending), ([], 'waiting', False))

    def test_switch_refusal_holds_and_recovers(self):
        self.d.sight = 'engine'
        self.shake()
        self.d.play_mode = 'lmh'
        self.plan(orders=[self.ORDER])
        self.at(1)
        self.assertEqual((self.sent(), self.book.orders[0].state), ([], 'waiting'))
        self.at(200)                                        # `within` does not count
        self.assertIn('HOLD: Play-by-LMH allows no orders; nothing is sent', self.plan())
        self.at(260)
        self.assertNotIn('HOLD', ' '.join(self.plan()))     # told once
        self.d.play_mode = 'wire'
        self.at(261)
        self.assertEqual((self.sent(), self.book.orders[0].state), ([[1]], 'under way'))
        self.at(320)
        self.assertIn('the hold is over: orders go out', self.plan())

    def test_a_switch_between_the_tick_and_the_send(self):
        """The dispatch itself refuses: the order is not blamed for it."""
        self.shake(orders=[self.ORDER])
        self.patch(Daemon, '_plan_barred', lambda d: '')
        self.d.play_mode = 'lmh'
        self.patch(Daemon, '_plan_blind', lambda d: False)
        self.at(1)
        self.assertEqual((self.sent(), self.book.orders[0].state, self.book.orders[0].pending), ([], 'waiting', False))
        self.assertIn('refused by Play-by-LMH', self.book.orders[0].why)
        self.d.play_mode = 'wire'
        self.at(2)
        self.assertEqual(self.sent(), [[1]])

    def test_nothing_is_read_when_the_switches_forbid_it(self):
        self.shake()
        reads = self.reads
        self.d.play_mode = 'lmh'
        self.at(30)
        self.at(70)
        self.assertEqual(self.reads, reads)
        self.assertEqual(self.plan(), ['REPORT 2: HOLD: Play-by-LMH allows no orders; the match is not read and nothing '
                                       'is sent'])
        self.d.play_mode = 'wire'
        self.at(71)
        self.assertEqual(self.reads, reads + 1)

    def test_what_came_while_nothing_was_read_is_counted_when_it_is_again(self):
        """Units trained in a time the switches keep the match from being read: their events never come."""
        self.shake(orders=[{'verb': 'train', 'type': 'Hoplite', 'count': 2, 'ids': [2000]}])
        self.at(1)
        order = self.book.orders[0]
        self.assertEqual(order.state, 'under way')
        new = lambda i: unit(i, type='Hoplite')                # noqa: E731
        self.at(5, units=self.view.units + [new(10)], events=[event('trained', 10, name='Hoplite', b=2000)])
        self.d.play_mode = 'lmh'
        self.at(30)
        self.view = replace(self.view, units=self.view.units + [new(11)])
        self.d.play_mode = 'wire'
        self.at(60)
        self.assertEqual((order.state, order.why), ('done', ''))

    def test_matrix_vision_off_in_a_pause_reads_the_match_again(self):
        self.d.sight = 'engine'
        self.shake()
        self.at(5)
        self.g.rpc.now['paused'] = True
        runner, reads = self.d._plan, self.reads
        for _ in range(3):
            runner.step()
        self.assertEqual(self.reads, reads)
        for n, sight in enumerate(('insight', 'engine'), 1):
            self.d.sight = sight
            for _ in range(3):
                runner.step()
            self.assertEqual(self.reads, reads + n)

    def test_you_play_refuses(self):
        self.shake(orders=[self.ORDER])
        self.d.player = 'you'
        self.at(1)
        self.assertEqual((self.sent(), self.book.orders[0].state), ([], 'waiting'))
        self.assertIn('HOLD: the person plays this game (You play); nothing is sent', self.plan(now=True))
        reply = self.d._plan_dispatch(planrun.plan.Send(1, Want(self.ORDER, {}, '')), self.d._plan.key)
        self.assertIn('You play', reply['held'])

    def test_a_rules_group_join_goes_to_the_group_op(self):
        seen = []
        with mock.patch.object(Daemon, '_dispatch', lambda s, req: seen.append(req) or ({'ok': True}, req['op'])):
            join = Want({'op': 'group', 'name': 'main', 'ids': [1], 'add': True}, {}, 'group main')
            self.assertEqual(self.d._plan_dispatch(planrun.plan.Send('army', join), 'k'), {'ok': True})
        self.assertEqual(seen, [{'op': 'group', 'args': {'name': 'main', 'ids': [1], 'add': True,
                                                          '_source': planops.SOURCE}}])

    def test_runner_source_is_not_trusted(self):
        self.assertNotIn(planops.SOURCE, AGENT_SOURCES)
        self.d.player = 'you'
        rep, source = self.d._dispatch({'op': 'order', 'args': dict(self.ORDER, _source=planops.SOURCE)})
        self.assertEqual((rep['ok'], source), (False, None))
        self.d.player, self.d.play_mode = 'agent', 'lmh'
        rep, source = self.d._dispatch({'op': 'order', 'args': dict(self.ORDER, _source=planops.SOURCE)})
        self.assertEqual((rep['ok'], source), (False, None))
        self.assertEqual(self.g.jobs, [])
        self.assertEqual(rules.MODE_TABLE['plan'], ('run',) * 6)

    def test_the_agents_hold(self):
        self.shake(orders=[self.ORDER])
        self.assertEqual(self.plan(hold=True), 'pending')
        self.at(1)
        self.assertEqual(self.sent(), [])
        self.plan(hold=False)
        self.at(2)
        self.assertEqual(self.sent(), [[1]])


class SendTest(Case):
    MOVES = [{'verb': 'move', 'ids': [i], 'x': 50, 'y': 50} for i in (1, 2)]

    def test_orders_go_out_and_are_marked(self):
        self.d.actions = mock.Mock()
        self.shake(orders=self.MOVES)
        self.at(1)
        self.assertEqual(self.sent(), [[1], [2]])
        source, op, args = self.d.actions.record.call_args_list[0].args[:3]
        self.assertEqual((source, op, args['plan']), ('plan', 'order', 'order 1'))
        self.assertIsNone(self.d._tl.plan_owner)

    def test_every_send_is_answered(self):
        self.shake(orders=self.MOVES)
        self.g.refuse = 'can_queue'
        self.at(1)
        self.assertEqual([(o.state, o.pending) for o in self.book.orders], [('waiting', False)] * 2)
        with mock.patch.object(self.d, '_dispatch', side_effect=OSError('broken')):
            self.at(2)
        self.assertEqual([(o.state, o.why) for o in self.book.orders], [('failed', 'OSError: broken')] * 2)

    def test_every_send_is_answered_when_a_check_fails(self):
        """The checks before a send ask the game too. What fails there was not sent, and goes out later."""
        for t, name in ((1, '_moved_on'), (11, 'ready'), (21, 'turn')):
            with self.subTest(name):
                self.shake(orders=self.MOVES)
                self.at(t)
                self.g.jobs.clear()
                n = [o.number for o in self.book.orders][-2:]
                self.plan(drop=n[:1], undo=True, orders=[dict(self.MOVES[0], ids=[3])])
                broken = OSError('the game does not answer')
                what = {'_moved_on': mock.patch.object(planrun.Runner, '_moved_on', side_effect=broken),
                        'ready': mock.patch.object(self.book, 'ready', side_effect=broken),
                        'turn': mock.patch.object(self.d._order_turns, 'runner', side_effect=broken)}[name]
                with what:
                    self.at(t + 1)
                self.assertEqual((self.sent(), self.book.orders[-1].state, self.book.orders[-1].pending),
                                 ([], 'waiting', False))
                told = ' '.join(self.plan(now=True))
                self.assertIn('undo of order %d was not sent' % n[0], told)
                self.assertIn('could not be read for a while (OSError: the game does not answer)', told)
                self.at(t + 2)
                self.assertEqual((self.sent(), self.book.orders[-1].state), ([[3]], 'under way'))
                self.plan(drop=['orders'])

    def test_an_order_sent_never_goes_out_twice(self):
        """The game took it, and working its answer into the book fails."""
        self.shake(orders=self.MOVES)
        real, broken = self.book._under, [True]

        def under(*args):
            if broken.pop() if broken else False:
                raise ZeroDivisionError('a bug')
            return real(*args)
        self.book._under = under
        self.at(1)
        self.at(2)
        self.at(3)
        self.assertEqual(self.sent(), [[1], [2]])
        self.assertEqual([(o.state, o.pending) for o in self.book.orders], [('failed', False), ('under way', False)])
        self.assertIn('it was sent, but its answer could not be worked in', self.book.orders[0].why)

    def test_the_undo_of_a_dropped_order_is_sent_and_answered(self):
        self.shake(orders=self.MOVES)
        self.at(1)
        self.plan(drop=[1], undo=True)
        self.at(2)
        self.assertEqual(self.sent(), [[1], [2], [1]])
        self.plan(drop=[2], undo=True)
        with mock.patch.object(Daemon, '_plan_dispatch', return_value={'ok': False, 'held': 'refused by a switch'}):
            self.at(3)
        self.assertIn('undo of order 2 was not sent: refused by a switch', self.plan(now=True))

    def test_a_drop_or_a_hold_between_the_tick_and_the_send(self):
        self.shake(orders=self.MOVES)
        real = Daemon._plan_dispatch

        def dispatch(d, send, key):
            self.book.change(drop=[2])
            return real(d, send, key)
        with mock.patch.object(Daemon, '_plan_dispatch', dispatch):
            self.at(1)
        self.assertEqual(self.sent(), [[1]])
        self.assertEqual([(o.state, o.pending) for o in self.book.orders], [('under way', False), ('dropped', False)])

    def test_a_new_match_between_the_tick_and_the_send(self):
        self.shake(orders=self.MOVES)
        real = Daemon._plan_dispatch

        def dispatch(d, send, key):
            self.g.pid = 4
            return real(d, send, key)
        with mock.patch.object(Daemon, '_plan_dispatch', dispatch):
            self.at(1)
        self.assertEqual(self.sent(), [[1]])
        self.assertEqual([(o.state, o.pending) for o in self.book.orders], [('under way', False), ('waiting', False)])

    def test_a_building_ordered_is_asked_anew(self):
        self.shake(orders=[{'verb': 'train', 'ids': [2000], 'type': 'Farm'}])
        self.at(1)
        self.assertEqual(self.d._plan.ask.forgot, [[2000]])

    def test_runner_survives_view_error(self):
        self.shake(orders=self.MOVES[:1])
        self.silent = 'the job timed out'
        self.at(1)
        self.assertEqual(self.sent(), [])
        self.silent = None
        self.at(2)
        self.assertEqual(self.sent(), [[1]])
        self.assertIn('the match could not be read for a while (the job timed out); every order is checked again',
                      self.plan(now=True))
        self.assertNotIn('could not be read', ' '.join(self.plan(now=True)))

    def test_a_game_that_stays_silent_is_out_of_sync(self):
        self.shake()
        clock = [1000.0]
        self.d._plan.desk._clock = lambda: clock[0]
        self.d._plan.desk._stamp = None
        self.silent = 'the game does not answer'
        for t in range(1, 8):
            clock[0] += 1
            self.at(t)
        self.assertEqual(self.plan(), ['OUT OF SYNC: report 2 was due at 1:00; the last is 1, from 0:00 (the game does '
                                       'not answer)'])

    def test_lost_events_check_every_order(self):
        self.shake(orders=self.MOVES[:1])
        self.at(1)
        self.lost = True
        with mock.patch.object(self.book, 'resync', wraps=self.book.resync) as resync:
            self.at(2)
        resync.assert_called_once()
        self.assertTrue(any(line.startswith('some events were lost') for line in self.plan(now=True)))

    def test_a_paused_match_is_left_alone(self):
        self.shake(orders=self.MOVES[:1])
        self.g.rpc.now['paused'] = True
        self.at(1)
        reads = self.reads
        self.at(1)
        self.assertEqual((self.sent(), self.reads), ([], reads))

    def test_online_the_steps_slow_down_while_the_reads_cost_too_much(self):
        self.shake()
        runner = self.d._plan
        self.g.rpc.now['mp'], runner.reader.job_ms = True, 8.0
        got = []
        for t in (1, 2, 3):
            self.at(t)
            got.append(runner.interval)
        runner.reader.job_ms = 1.0
        self.at(4)
        self.assertEqual(got + [runner.interval], [2.0, 4.0, 4.0, 1.0])


class DirectTest(Case):
    MOVE = {'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}

    def order(self, **args):
        rep = self.d.handle({'op': 'order', 'args': dict(args, _source='mcp')})
        self.assertTrue(rep['ok'], rep)

    def test_direct_order_reaches_book(self):
        self.shake(orders=[self.MOVE])
        self.at(1)
        self.order(verb='move', ids=[2], x=5, y=5)
        self.assertEqual(self.book.orders[0].state, 'under way')
        self.order(verb='move', ids='1', x=5, y=5)
        self.assertEqual((self.book.orders[0].state, self.book.orders[0].why), ('failed', 'replaced by a direct order'))
        self.assertEqual(self.book.holds(60)[0], {1, 2})     # frame 901 is 1:00

    def test_a_direct_build_ends_the_pause_of_its_site(self):
        self.view = replace(self.view, buildings=[house(2000), house(2002, built=False)])
        self.shake(orders=[{'verb': 'pause-build', 'target': 2002}])
        self.at(1)
        self.at(2)
        self.assertEqual((self.book.orders[0].state, self.book.paused_sites), ('done', {2002}))
        self.order(verb='move', ids=[2], x=5, y=5)
        self.assertEqual(self.book.paused_sites, {2002})
        self.order(verb='repair', ids=[3], target=2002)
        self.assertEqual(self.book.paused_sites, set())

    def test_a_direct_build_names_its_type_and_tile(self):
        self.shake()
        told = []
        self.patch(Daemon, '_plan_ordered', lambda d, ids, frame, site=None, build=None: told.append((site, build)))
        self.order(verb='build', type='Barracks', ids=[3], x=30, y=30)
        self.order(verb='move', ids=[3], x=30, y=30)
        self.assertEqual([(site, build and build[1:]) for site, build in told], [(None, ('Barracks', 30, 30)), (None, None)])

    def test_army_and_explore_reach_the_book_too(self):
        self.d.sight = 'engine'
        self.shake()
        told = []
        self.patch(Daemon, '_plan_ordered', lambda d, ids, frame, site=None, build=None: told.append(set(ids)))
        self.patch(Daemon, 'op_eval', lambda d, text, allow_sim=False: None)
        self.d.handle({'op': 'army', 'args': {'order': 'move', 'x': 5, 'y': 5}})
        self.d.handle({'op': 'army', 'args': {'order': 'explore', 'x': 5, 'y': 5, 'ids': [2]}})
        self.d.handle({'op': 'army', 'args': {'order': 'move', 'x': 5, 'y': 5, 'who': 2}})
        self.assertEqual(told, [{1, 2}, {2}])

    def test_direct_take_leaves_the_plans_units(self):
        self.assertEqual(self.d._plan_holds(), (set(), set()))
        self.shake(orders=[self.MOVE])
        self.at(1)
        self.assertEqual(self.d._plan_holds(), ({1}, set()))

    def test_the_runners_own_orders_are_not_direct(self):
        self.shake(orders=[self.MOVE])
        self.at(1)
        self.assertEqual(self.book._direct, {})

    def test_a_direct_order_between_the_tick_and_the_send(self):
        self.shake(orders=[self.MOVE, dict(self.MOVE, ids=[2, 3])])
        first = [True]
        real = Daemon._plan_dispatch

        def dispatch(d, send, key):
            reply = real(d, send, key)
            if first.pop() if first else False:
                self.book.direct({2}, 1)
            return reply
        with mock.patch.object(Daemon, '_plan_dispatch', dispatch):
            self.at(1)
        self.assertEqual(self.sent(), [[1], [3]])


class RuleTest(Case):
    def test_a_rules_orders_and_its_failure(self):
        calls = []

        def rule(seen, ask, settings, memo):
            calls.append(memo.get('replies'))
            if len(calls) > 2:
                raise KeyError('x')
            return Said([Want({'verb': 'halt', 'ids': [3]}, {}, 'halt')])
        self.pack = {'work': rule}
        self.shake(rules=[{'rule': 'work'}])
        self.at(1)
        self.at(2)
        self.assertEqual(self.sent(), [[3], [3]])
        self.assertEqual([kind for _w, kind in calls[1]], ['ok'])
        self.at(3)
        self.at(13)
        self.assertEqual(self.why(self.plan()), "rule work switched off: KeyError: 'x'")


class TurnsTest(unittest.TestCase):
    def test_a_waiting_direct_order_goes_first(self):
        turns, said, inside = Turns(), [], threading.Event()

        def direct():
            inside.set()
            with turns.direct():
                with turns.direct():
                    said.append('direct')

        def runner():
            with turns.runner(lambda: False) as got:
                said.append(('runner', got))
        with turns.direct():
            threads = [threading.Thread(target=runner), threading.Thread(target=direct)]
            for t in threads:
                t.start()
            inside.wait(5)
            while not turns._waiting:
                time.sleep(0.001)
        for t in threads:
            t.join(5)
        self.assertEqual(said, ['direct', ('runner', True)])

    def test_a_runner_that_should_stop_gets_no_turn(self):
        turns = Turns()
        with turns.direct():
            got = []
            t = threading.Thread(target=lambda: [got.append(x) for x in [turns.runner(lambda: True).__enter__()]])
            t.start()
            t.join(5)
        self.assertEqual(got, [False])


class ThreadTest(Case):
    threads = True

    def setUp(self):
        super().setUp()
        self.patch(planrun, 'STEP_S', 0.01)

    def until(self, test):
        end = time.time() + 5
        while not test():
            self.assertLess(time.time(), end, 'it did not happen')
            time.sleep(0.002)

    def runners(self):
        return [t for t in threading.enumerate() if t.name == 'plan-run' and t is self.d._plan.thread]

    def test_starts_once_and_stops_with_its_match(self):
        self.shake()
        runner = self.d._plan
        thread = runner.thread
        for _ in range(3):
            self.plan()
            runner.ensure()
        self.assertIs(runner.thread, thread)
        self.assertTrue(thread.is_alive() and thread.daemon)
        self.g.pid = 9
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(runner.reader.closed)
        runner.ensure()
        self.assertIs(runner.thread, thread)

    def test_stops_with_the_daemon(self):
        self.shake()
        thread = self.d._plan.thread
        self.d.exiting = True
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_an_exception_does_not_end_it(self):
        self.shake()
        runner = self.d._plan
        real, broken = self.book.tick, [3]

        def tick(*args, **more):
            if broken[0]:
                broken[0] -= 1
                raise ZeroDivisionError('a bug')
            return real(*args, **more)
        self.book.tick = tick
        self.plan(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}])

        def on():
            self.g.rpc.now['frame'] += 1
            return self.book.orders[0].state == 'under way'
        self.until(on)
        self.assertTrue(runner.thread.is_alive())

    def test_resync_starts_a_stopped_runner(self):
        self.shake()
        runner = self.d._plan
        with mock.patch.object(runner, 'stopping', lambda: True):
            runner.thread.join(5)
        old = runner.thread
        self.plan(resync=True)
        self.assertIsNot(runner.thread, old)
        self.assertTrue(runner.thread.is_alive())

    def test_the_runner_wakes_a_sleeping_call(self):
        self.shake()
        got = []
        t = threading.Thread(target=lambda: got.append(self.plan(slice_s=5)))
        t.start()
        self.g.rpc.now['frame'] = 61 * 15
        t.join(5)
        self.assertTrue(got[0][0].startswith('REPORT 2'), got)

    def test_a_direct_order_while_the_runner_sends(self):
        """Three orders to send; a direct one comes while the first is in the game: it goes next, the runner's order
        for the same unit is not sent any more, and nothing waits for ever."""
        self.shake()
        inside, go, jobs = threading.Event(), threading.Event(), []
        real = self.g.job

        def job(kind, args, ms):
            if kind == 'order':
                jobs.append(list(args['ids']))
                if len(jobs) == 1:
                    inside.set()
                    go.wait(5)
            return real(kind, args, ms)
        self.g.job = job
        self.plan(orders=[{'verb': 'move', 'ids': [i], 'x': 50, 'y': 50} for i in (1, 2, 3)])
        self.g.rpc.now['frame'] = 15
        self.assertTrue(inside.wait(5))
        reply = []
        t = threading.Thread(target=lambda: reply.append(self.d.handle(
            {'op': 'order', 'args': {'verb': 'move', 'ids': [2], 'x': 5, 'y': 5, '_source': 'mcp'}})))
        t.start()
        self.until(lambda: self.d._order_turns._waiting)
        self.assertEqual(self.plan(now=True)[0][:8], 'REPORT 2')        # a call is not held up meanwhile
        go.set()
        t.join(5)
        self.assertTrue(reply[0]['ok'], reply)
        self.until(lambda: len(jobs) == 3 and not any(o.pending for o in self.book.orders))
        self.assertEqual(jobs, [[1], [2], [3]])
        self.assertEqual([o.state for o in self.book.orders], ['under way', 'failed', 'under way'])
        self.assertEqual(self.book.orders[1].why, 'replaced by a direct order')


class RefusalKindTest(unittest.TestCase):
    def test_a_switchs_refusal_would_have_failed_the_order(self):
        """Why the reply says 'held' instead of leaving it to the words."""
        self.assertEqual(classify(rules.refusal('order', 'lmh', 'engine')), 'final')


class ClientTest(Case):
    """planclient.py against the op itself: each report comes once, by the tool and from a program."""

    def client_plan(self, client, **args):
        def send(sent, timeout):
            return self.d._dispatch({'op': 'plan', 'args': dict(sent, _source='mcp')})[0]
        rep, ticket = client.call(send, args)
        client.delivered(ticket)
        return rep['data']['lines']

    def reports(self, lines):
        return [line.split(',')[0] for line in lines if line.startswith(('REPORT', 'FULL REPORT'))]

    def test_a_busy_runner_answers_before_the_callers_give_up(self):
        """The engine's own line has to come, not the silent engine's."""
        self.assertLess(planops.LOCK_S, planclient.ANSWER_S)
        client = planclient.PlanClient()
        self.client_plan(client, handshake=FIRST)
        self.patch(planops, 'LOCK_S', 0.05)
        self.d._plan._stepping.acquire()
        self.addCleanup(self.d._plan._stepping.release)
        began = time.monotonic()
        lines = self.client_plan(client, resync=True)
        self.assertLess(time.monotonic() - began, 2)
        self.assertIn('RESYNC: the match cannot be read: the runner still waits for the game', lines)

    def test_each_report_once(self):
        client = planclient.PlanClient()
        self.assertEqual(self.reports(self.client_plan(client, handshake=FIRST)), ['FULL REPORT 1'])
        self.at(60)
        self.assertEqual(self.reports(self.client_plan(client)), ['REPORT 2'])
        self.assertEqual(self.reports(self.client_plan(client, now=True)), ['REPORT 3'])

    def test_a_program_takes_over_from_the_tool(self):
        client = planclient.PlanClient()
        self.client_plan(client, handshake=FIRST)
        self.at(60)
        self.d._code_plan = (planclient.PlanClient(client.got), time.monotonic() + 60, [])
        got = self.d.api_call('order.plan', {})
        self.assertEqual(self.reports(got['v']['lines']), ['REPORT 2'])
        client.adopt(client.newest, self.d._code_plan[0].got)
        self.assertEqual(self.reports(self.client_plan(client, now=True)), ['REPORT 3'])

    @unittest.skipUnless(codedeps.status()[0], codedeps.status()[1])
    def test_a_real_program(self):
        self.d._code_lock, self.d._code_call, self.d._code_plan = threading.Lock(), None, None
        res = self.d.op_run_code('const a = await order.plan({handshake: {every: 60}});\n'
                                 'const b = await order.plan({now: true});\n'
                                 'return [a.lines[0].slice(0, 16), b.lines[0].split(",")[0]];')
        self.assertEqual((res['value'], res['error']), (['HANDSHAKE: ready', 'REPORT 2'], None))
        self.assertEqual(res['plan_got'], 2)


if __name__ == '__main__':
    unittest.main()
