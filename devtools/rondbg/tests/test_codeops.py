import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402
import resultcap  # noqa: E402
import sandbox  # noqa: E402
from daemon import Daemon  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import MODE_TABLE, YOU_ALLOWED  # noqa: E402
from test_daemon import FakeGame, P, S  # noqa: E402

HAVE_V8 = codedeps.status()[0]
LEFT_OUT = 'order.plan: %d of its answers left out, too long to add here; return or log what you need of them'


def _wait_no_pending(limit_s=10):
    end = time.time() + limit_s
    while sandbox.pending() and time.time() < end:
        time.sleep(0.05)


class GameTimeLineTest(unittest.TestCase):
    def test_four_cases(self):
        import codeops
        self.assertEqual(codeops._game_time_line(None, None), 'game time: no game running')
        self.assertEqual(codeops._game_time_line(None, 90),
                         'game time: the game started during the program (frame 90 now)')
        self.assertEqual(codeops._game_time_line(90, None), 'game time: the game stopped during the program')
        self.assertEqual(codeops._game_time_line(0, 30), 'game time: +2 s (30 frames)')

    def test_restart_is_not_negative(self):
        import codeops
        self.assertEqual(codeops._game_time_line(30000, 45),
                         'game time: the game restarted during the program (frame 45 now)')


class CodeOpsRulesTest(unittest.TestCase):
    def test_always_allowed(self):
        for op in ('run_code', 'api_reference'):
            self.assertEqual(MODE_TABLE[op], ('run',) * 6, op)
            self.assertIn(op, YOU_ALLOWED)

    def test_cli_run_sends_the_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'p.ts'
            f.write_text('return "é"', encoding='utf-8')
            op, args, timeout = to_request(build_parser().parse_args(['run', str(f), '--timeout', '5000']))
        self.assertEqual((op, args), ('run_code', {'code': 'return "é"', 'timeout_ms': 5000}))
        self.assertGreater(timeout, 5)

    def test_cli_api_reference(self):
        import guides
        for argv, args in (([], {}), (['--name', 'units'], {'name': 'units'}),
                           (['--guide', 'keys', '--find', 'oil'], {'guide': 'keys', 'find': 'oil'})):
            op, sent, _ = to_request(build_parser().parse_args(['api-reference'] + argv))
            self.assertEqual((op, sent), ('api_reference', dict(args, guides=guides.folder())))


class ApiReferenceTest(unittest.TestCase):
    AGENT = Path(__file__).resolve().parents[3] / 'agent'

    def ask(self, deps=(True, ''), **args):
        import codeops
        args.setdefault('guides', str(self.AGENT))
        with mock.patch.object(codedeps, 'status', return_value=deps):
            return codeops.CodeOps().op_api_reference(**args)['lines']

    def test_nothing_asked_is_the_index_and_the_sections(self):
        import codeapi
        lines = self.ask()
        self.assertEqual(lines[0], codeapi.index())
        self.assertTrue(any(line.startswith('strategy.md: opening | ') and '| nation Aztecs | Maya |' in line
                            for line in lines), lines[1:])
        self.assertIn('api_reference({name: "units.roster"})', lines[-1])

    def test_name(self):
        self.assertIn('function roster(', self.ask(name='units.roster')[0])
        wrong = self.ask(name='units.rooster')[0]
        self.assertIn('nearest: units.roster', wrong)
        self.assertIn('Namespaces: game, units, order, input, debug, atlas, memory, sweep, rule', wrong)
        self.assertIn('function plan(', self.ask(name='order.plan')[0])     # 'plan' is the tool's text: test_mcp
        self.assertEqual(self.ask(name='look'), ['look is a tool of its own, not a function of a program'])

    def test_guide(self):
        head, text = self.ask(guide='nation Americans')
        self.assertEqual(head, 'strategy.md > nation Americans:')
        self.assertIn('powers:', text)
        self.assertEqual(self.ask(guide='defend')[2:], ['also: strategy.md > defend'])
        wrong = self.ask(guide='zzz')
        self.assertIn("no section 'zzz'", wrong[0])
        self.assertTrue(wrong[1].startswith('ronplay.md: start | '))

    def test_find(self):
        self.assertIn('strategy.md > ', '\n'.join(self.ask(find='oil well')))
        self.assertEqual(self.ask(find='zzzz'), ["no line of the guides matches 'zzzz'"])

    def test_the_guides_need_nothing_of_code_mode(self):
        missing = (False, 'Code Mode needs mini-racer')
        self.assertIn('powers:', self.ask(missing, guide='nation Romans')[1])
        listed = '\n'.join(self.ask(missing))
        self.assertIn('nation Romans', listed)
        self.assertNotIn('order.', listed)
        with self.assertRaisesRegex(RuntimeError, 'mini-racer'):
            self.ask(missing, name='units')

    def test_no_folder(self):
        import guides
        with mock.patch.object(guides, 'folder', return_value=None):
            self.assertEqual(self.ask(guide='keys', guides=None), ['no guide files found (no ronplay.md)'])
            self.assertNotIn('Guides:', '\n'.join(self.ask(guides=None)))


class RunCodeOwnStateTest(unittest.TestCase):
    """run_code's own request state (switch mode, by-hand flag, quiet, source) is what its after_op reads, whatever
    the program's calls set: here a call is made to run on the program's own thread, which today's sandbox never does."""

    def test_a_call_on_the_programs_thread_leaves_run_codes_state(self):
        d = Daemon(sym=S, types=P)
        d.game = FakeGame(playing=True)

        def run_inline(code, bridge, timeout_ms=60000, args=None):
            bridge('input.key', {'key': 'a', 'why': 'test'})
            return sandbox.RunResult(value=1)
        seen = []
        real_after = d.after_op

        def spy(op, args, data, error, t0):
            seen.append((op, d._tl.by_hand, d._tl.mode, d._tl.quiet, d.source))
            return real_after(op, args, data, error, t0)
        with mock.patch.object(codedeps, 'status', lambda: (True, '')), \
                mock.patch.object(sandbox, 'run', run_inline), mock.patch.object(d, 'after_op', spy):
            rep = d.handle({'op': 'run_code', 'args': {'code': 'x', '_source': 'mcp'}})
        self.assertTrue(rep['ok'], rep)
        self.assertEqual([s[0] for s in seen], ['key', 'run_code'])
        self.assertEqual(seen[0][1], 'test')                        # the key press was a by-hand step
        self.assertEqual(seen[1][1:], (None, 'run', False, 'mcp'))  # run_code's own state came back


@unittest.skipUnless(HAVE_V8, 'mini-racer or the TypeScript compiler is missing')
class CodeOpsTest(unittest.TestCase):
    def setUp(self):
        self.d = Daemon(sym=S, types=P)

    def tearDown(self):
        _wait_no_pending()

    def run_code(self, code, **kw):
        rep = self.d.handle({'op': 'run_code', 'args': dict(kw, code=code, _source='mcp')})
        self.assertTrue(rep['ok'], rep)
        return rep

    def test_run_returns_toon(self):
        data = self.d.op_run_code('return [{id:1,t:"a"},{id:2,t:"b"}]')
        self.assertEqual(data['lines'][0], '[2]{id,t}:')
        self.assertEqual(data['lines'][-1], 'game time: no game running')
        self.assertIsNone(data['error'])

    def test_api_call_goes_through_dispatch(self):
        seen = []
        real = self.d.dispatch

        def spy(req):
            seen.append(req)
            return real(req)
        with mock.patch.object(self.d, 'dispatch', spy):
            self.run_code('try { await game.state(); } catch (e) {} return 1')
        self.assertEqual([(r['op'], r['args'].get('_source')) for r in seen], [('state', 'mcp')])

    def test_api_refusal_is_api_error(self):
        self.d.game = FakeGame(playing=True)
        self.d.play_mode = 'wire'
        want = self.d.handle({'op': 'click', 'args': {'x': 1, 'y': 1, '_source': 'mcp'}})['error']
        rep = self.run_code('try { await input.click({x:1,y:1}); return "ran"; } '
                            'catch (e) { return e.name + ": " + e.message; }')
        self.assertEqual(rep['data']['value'], 'ApiError: ' + want)

    def test_you_play_gates_each_call(self):
        self.d.player = 'you'
        self.d.game = FakeGame(playing=True)
        rep = self.run_code('try { await input.click({x:1,y:1}); return "ran"; } catch (e) { return e.message; }')
        self.assertIn('You play', rep['data']['value'])
        self.assertEqual(self.d.game.rpc.jobs, [])

    def test_schema_error_is_api_error(self):
        rep = self.run_code('try { await input.click({x:"a", y:1}); } catch (e) { return e.message; }')
        self.assertEqual(rep['data']['value'], 'x must be an integer')

    def test_messages_once_per_program(self):
        self.d.inbox.post('Build a farm')
        nested = []
        real = self.d.dispatch

        def spy(req):
            rep = real(req)
            nested.append(rep)
            return rep
        with mock.patch.object(self.d, 'dispatch', spy):
            rep = self.run_code('for (const q of ["a", "b", "c"]) { await atlas.atlas({query: q}).catch(() => 0); } '
                                'return 3')
        self.assertEqual(len(nested), 3)
        self.assertFalse([r for r in nested if 'messages' in r])
        self.assertEqual(len([m for m in rep['messages'] if 'Build a farm' in m]), 1)
        self.assertEqual(self.d.inbox.unread(), [])

    def test_next_program_waits_for_pending_op(self):
        self.d.op_atlas = lambda **kw: time.sleep(2) or {'lines': ['slow']}
        rep = self.run_code('await atlas.atlas({query: "x"}); return 1', timeout_ms=300)
        self.assertIn('stopped at the 300 ms limit', rep['data']['lines'])
        rep = self.d.handle({'op': 'run_code', 'args': {'code': 'return 1', '_source': 'mcp'}})
        self.assertFalse(rep['ok'])
        self.assertIn('still finishing', rep['error'])
        self.assertIn('atlas.atlas', rep['error'])

    def test_timeout_bounds(self):
        for ms, why in ((0, 'at least 1'), (600001, 'at most 600000 (10 minutes)')):
            rep = self.d.handle({'op': 'run_code', 'args': {'code': 'return 1', 'timeout_ms': ms, '_source': 'mcp'}})
            self.assertFalse(rep['ok'], ms)
            self.assertIn(why, rep['error'])
        self.assertEqual(self.run_code('return 1', timeout_ms=600000)['data']['value'], 1)

    def test_unknown_function(self):
        # a program cannot name __call (the sandbox reserves it), so the bridge is asked directly
        self.assertEqual(self.d.api_call('nope.x', {}), {'e': 'no such function: nope.x'})
        self.assertEqual(self.d.api_call('game.look', {}), {'e': 'no such function: game.look'})

    def test_api_reference(self):
        lines = self.d.handle({'op': 'api_reference', 'args': {'_source': 'mcp'}})['data']['lines']
        self.assertIn('game.start({', lines[0])


class ProgramPlanTest(unittest.TestCase):
    """order.plan inside a program: the engine's side of it takes the daemon's slices itself."""

    def setUp(self):
        import codeops

        self.sent, self.replies, self.now = [], [], 100.0
        outer = self

        class Ops(codeops.CodeOps):
            def __init__(self):
                self._tl, self._code_call = threading.local(), None
                self._code_lock, self._code_plan = threading.Lock(), None

            def _sweep_holds(self, path):
                return None

            def _frame_now(self):
                return None

            def dispatch(self, req):
                outer.sent.append(req['args'])
                rep = outer.replies.pop(0) if len(outer.replies) > 1 else outer.replies[0]
                return rep() if callable(rep) else rep

        self.ops = Ops()
        p = mock.patch.object(codeops.time, 'monotonic', lambda: self.now)
        p.start()
        self.addCleanup(p.stop)

    def program(self, code, **args):
        import codeops

        def run(code, bridge, timeout_ms=60000, args=None):
            out = self.calls(bridge)
            return sandbox.RunResult(value=out, error=self.failed, timed_out=False)
        with mock.patch.object(codeops.codedeps, 'status', lambda: (True, '')), \
                mock.patch.object(codeops.sandbox, 'run', run), mock.patch.object(codeops.sandbox, 'pending',
                                                                                  lambda: None):
            return self.ops.op_run_code('x', **args)

    failed = None

    def test_its_calls_carry_got(self):
        self.replies = [{'ok': True, 'data': {'pending': True, 'call': 4}},
                        {'ok': True, 'data': {'lines': ['one'], 'call': 4}},
                        {'ok': True, 'data': {'lines': ['two'], 'call': 5}}]
        self.calls = lambda bridge: [bridge('order.plan', {}), bridge('order.plan', {'now': True})]
        res = self.program('x', got=3)
        self.assertEqual(res['value'], [{'v': {'lines': ['one'], 'call': 4}}, {'v': {'lines': ['two'], 'call': 5}}])
        self.assertEqual([a.get('got') for a in self.sent], [3, 3, 4])
        self.assertEqual(self.sent[0]['_source'], 'mcp')
        self.assertEqual(res['plan_got'], 5)

    REPORT = ['REPORT 2, 0:00 to 1:00', '1:00 Ancient Age | food 500, pop "10"', 'idle: #3 at (10, 10)']

    def test_a_report_the_program_drops_comes_with_run_codes_answer(self):
        self.replies = [{'ok': True, 'data': {'lines': self.REPORT, 'call': 4}}]

        def drops(bridge):
            bridge('order.plan', {})
            return 'ok'
        for self.failed in (None, 'TypeError: x'):
            self.calls = drops
            res = self.program('x', got=3)
            text = '\n'.join(res['lines'])
            for line in self.REPORT:
                self.assertEqual(text.count(line), 1, (line, text))
            self.assertEqual(res['plan_got'], 4)

    def test_a_report_the_program_returns_or_logs_comes_once(self):
        self.replies = [{'ok': True, 'data': {'lines': self.REPORT, 'call': 4}}]
        for calls in (lambda bridge: bridge('order.plan', {})['v']['lines'],
                      lambda bridge: '\n'.join(bridge('order.plan', {})['v']['lines'])):
            self.calls = calls
            self.assertNotIn('order.plan answered:', self.program('x')['lines'])

    def test_a_report_only_partly_returned_comes_whole(self):
        self.replies = [{'ok': True, 'data': {'lines': self.REPORT, 'call': 4}}]
        self.calls = lambda bridge: bridge('order.plan', {})['v']['lines'][0]
        lines = self.program('x')['lines']
        at = lines.index('order.plan answered:')
        self.assertEqual(lines[at + 1:at + 4], self.REPORT)

    def answers(self, *sizes):
        """A program that calls order.plan once for each size and drops the answers, of that many characters."""
        self.replies = [{'ok': True, 'data': {'lines': ['REPORT %d' % n, chr(96 + n) * size], 'call': n}}
                        for n, size in enumerate(sizes, 1)]
        self.calls = lambda bridge: [bridge('order.plan', {}) for _size in sizes] and 'ok'
        return self.program('x', got=0)

    def test_added_reports_are_capped_and_the_newest_stay(self):
        res = self.answers(5000, 5000, 5000, 5000)
        text = '\n'.join(res['lines'])
        self.assertLessEqual(len(text), resultcap.LIMIT + 200)
        self.assertEqual([n for n in range(1, 5) if 'REPORT %d' % n in res['lines']], [3, 4])
        self.assertIn(LEFT_OUT % 2, res['lines'])
        self.assertEqual(res['plan_got'], 4)

    def test_a_report_left_out_is_not_counted_as_received(self):
        res = self.answers(100, resultcap.LIMIT)            # the last one alone is too long
        self.assertNotIn('REPORT 2', res['lines'])
        self.assertIn('REPORT 1', res['lines'])
        self.assertIn(LEFT_OUT % 1, res['lines'])
        self.assertEqual(res['plan_got'], 1)                # so the engine gives the second again

    def test_a_program_without_plan_says_nothing(self):
        self.replies = [{'ok': True, 'data': {}}]
        self.calls = lambda bridge: 1
        self.assertNotIn('plan_got', self.program('x'))

    def test_it_returns_before_the_programs_limit(self):
        def tick():
            self.now += self.sent[-1]['slice_s']
            return {'ok': True, 'data': {'pending': True, 'call': 1}}
        self.replies = [tick]
        self.calls = lambda bridge: bridge('order.plan', {})
        res = self.program('x', timeout_ms=20000)
        self.assertEqual(res['value'], {'v': {'lines': [
            'no report yet: this program\'s time is nearly up; call order.plan({}) again, or give run_code a longer '
            'timeout_ms']}})
        self.assertLessEqual(self.now - 100.0, 20 - 5)
        self.assertNotIn('plan_got', res)

    def test_a_short_limit_still_sends_the_changes(self):
        self.replies = [{'ok': True, 'data': {'pending': True, 'call': 1}}]
        self.calls = lambda bridge: bridge('order.plan', {'hold': True})
        self.program('x', timeout_ms=1000)
        self.assertEqual([(a['hold'], a['slice_s']) for a in self.sent], [(True, 0)])


if __name__ == '__main__':
    unittest.main()
