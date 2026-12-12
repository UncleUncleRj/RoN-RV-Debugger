"""You play: the daemon's wiring of the Recorder (made at the start, fed, finished), the person's events on its
timeline, and the capture rate while it runs (docs/you-play.md, docs/debug-sessions.md). The Recorder here is
FakeRecorder; the real one is tested in the test_recorder_* files."""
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
import daemon as daemon_mod  # noqa: E402
import eventops  # noqa: E402
import recorderops  # noqa: E402
from daemon import Daemon  # noqa: E402
from _you_fixtures import P, S, StartGame  # noqa: E402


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
    """The Recorder the daemon makes, recording what it is given; `made` lists every one made."""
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
    """A patch of sys.modules: the daemon's `import youplay` gets FakeRecorder, and `import commands` a stand-in
    decoder."""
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
    """The daemon makes, feeds, marks and finishes a FakeRecorder for every start, the person's and the agent's."""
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
        # memory there waits forever and takes the engine with it, so the event is handed to another thread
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


if __name__ == '__main__':
    unittest.main()
