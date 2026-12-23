"""sandbox.py: running an agent's TypeScript program in V8 against the bridge."""
import json
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402

OK, WHY = codedeps.status()
if OK:
    import sandbox  # noqa: E402


def answer(path, args):
    return {'v': None}


@unittest.skipUnless(OK, WHY)
class SandboxTest(unittest.TestCase):
    def test_returns_value_and_logs(self):
        r = sandbox.run('console.log("hi", {a:1}); return [1,2]', answer)
        self.assertIsNone(r.error)
        self.assertEqual(r.value, [1, 2])
        self.assertEqual(r.logs, ['hi {"a":1}'])

    def test_types_stripped(self):
        r = sandbox.run('interface U {id: number}; const u: U = {id: 3}; return u.id as number', answer)
        self.assertEqual(r.value, 3)

    def test_syntax_error_names_line(self):
        r = sandbox.run('const x: = 1', answer)
        self.assertTrue(r.error.startswith('line 1, col'), r.error)

    def test_no_host_globals(self):
        r = sandbox.run('return [typeof require, typeof fetch, typeof process, typeof XMLHttpRequest]', answer)
        self.assertEqual(r.value, ['undefined'] * 4)

    def test_busy_loop_times_out(self):
        r = sandbox.run('console.log("a"); while(true){}', answer, timeout_ms=500)
        self.assertTrue(r.timed_out)
        self.assertEqual(r.logs, ['a'])
        self.assertLess(r.ms, 2000)

    def test_busy_loop_after_a_call_times_out(self):
        r = sandbox.run('await game.state(); while(true){}', answer, timeout_ms=500)
        self.assertTrue(r.timed_out)
        self.assertLess(r.ms, 2000)

    def test_memory_limit(self):
        r = sandbox.run('const a = []; while (true) a.push(new Array(100000).fill(1));', answer, memory_mb=32)
        self.assertIn('memory', r.error)

    def test_bridge_calls_in_order(self):
        seen = []

        def slow(path, args):
            time.sleep(0.05)
            seen.append(path)
            return {'v': path}

        r = sandbox.run('return await Promise.all([game.state(), input.click({x:1,y:2}), units.units()])', slow)
        self.assertIsNone(r.error)
        self.assertEqual(seen, ['game.state', 'input.click', 'units.units'])
        self.assertEqual(r.value, seen)

    def test_no_call_starts_after_the_limit(self):
        # Each turn sends a click carrying the program's own elapsed time, then runs a builtin that no loop guard
        # can stop. The builtin running across the limit resumes the loop after it, while the run reads its
        # logs; that next click must not reach the bridge. The limit begins before the program's clock does, so
        # a click the bridge may see was sent under 1000 ms.
        sent = []

        def bridge(path, args):
            sent.append(args['x'])
            return {'v': None}

        r = sandbox.run('const t0 = Date.now();\n'
                        'while (true) {\n'
                        '  await input.click({x: Date.now() - t0, y: 0});\n'
                        '  /(a+)+$/.test("a".repeat(22) + "b");\n'
                        '}', bridge, timeout_ms=1000)
        time.sleep(1.0)     # a click that still started late would show here
        self.assertTrue(r.timed_out)
        self.assertGreaterEqual(len(sent), 2)
        self.assertLess(max(sent), 1000, sent)

    def test_bridge_gets_args(self):
        got = []
        sandbox.run('await input.click({x:1,y:2})', lambda p, a: got.append(a) or {'v': 1})
        self.assertEqual(got, [{'x': 1, 'y': 2}])

    def test_api_error_caught_and_uncaught(self):
        def refuse(path, args):
            return {'e': 'tile (1, 2) is off the map'}

        caught = sandbox.run('try { await units.tile({x:1,y:2}) } catch (e) { return [e instanceof ApiError, e.message] }',
                             refuse)
        self.assertEqual(caught.value, [True, 'tile (1, 2) is off the map'])
        uncaught = sandbox.run('await units.tile({x:1,y:2})', refuse)
        self.assertEqual(uncaught.error, 'tile (1, 2) is off the map')

    def test_bridge_exception_becomes_api_error(self):
        def broken(path, args):
            raise KeyError('x')

        r = sandbox.run('await game.state()', broken)
        self.assertEqual(r.error, "KeyError: 'x'")

    def test_fresh_context_each_run(self):
        sandbox.run('globalThis.leftover = 7', answer)
        self.assertEqual(sandbox.run('return typeof leftover', answer).value, 'undefined')

    def test_pending_names_the_call_still_running(self):
        def stuck(path, args):
            time.sleep(1.0)
            return {'v': 1}

        r = sandbox.run('await game.state()', stuck, timeout_ms=200)
        self.assertTrue(r.timed_out)
        self.assertLess(r.ms, 900)
        self.assertEqual(sandbox.pending(), 'game.state')
        deadline = time.monotonic() + 3
        while sandbox.pending() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(sandbox.pending())

    def test_pending_is_kept_for_each_owner(self):
        go = threading.Event()
        self.addCleanup(go.set)

        def stuck(path, args):
            go.wait(5)
            return {'v': 1}

        rule = object()
        sandbox.run('await units.units()', stuck, timeout_ms=100, owner=rule)
        self.assertEqual((sandbox.pending(rule), sandbox.pending(), sandbox.pending(object())),
                         ('units.units', None, None))
        sandbox.run('await game.state()', stuck, timeout_ms=100)
        self.assertEqual((sandbox.pending(rule), sandbox.pending()), ('units.units', 'game.state'))
        go.set()
        deadline = time.monotonic() + 3
        while (sandbox.pending() or sandbox.pending(rule)) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual((sandbox.pending(rule), sandbox.pending()), (None, None))

    def test_an_error_says_where_in_the_program(self):
        for code, at in (
                ('interface U {\n  id: number;\n}\nconst u: U = {id: 3};\nfor (const a of [1]) {\n  null.x;\n}',
                 'line 6, col 8'),
                ('await 0;\nconst f = async (n: number) => {\n  await 1;\n  throw new Error("q");\n};\nawait f(1);',
                 'line 4, col 9'),
                ('const n = nothing', 'line 1, col 11'),
                ('type A = number;\nconst a: A = 1;\nlet b = 2; let b = 3;', 'line 3, col 16'),
                ('const x = 1;\nawait game.state();', 'line 2, col 1'),
                ('throw "text"', '')):
            with self.subTest(code):
                r = sandbox.run(code, lambda path, args: {'e': 'no game'})
                self.assertTrue(r.error)
                self.assertEqual(r.at, at)

    def test_named_arguments_are_variables(self):
        r = sandbox.run('return [view.t, memo]', answer, args={'view': {'t': 3}, 'memo': None}, names=('view', 'memo'))
        self.assertEqual((r.value, r.error), ([3, None], None))
        r = sandbox.run('return view.x.y', answer, args={'view': {}}, names=('view',))
        self.assertEqual(r.at, 'line 1, col 15')

    def test_bridge_system_exit_is_an_error(self):
        def leaving(path, args):
            raise SystemExit(3)

        r = sandbox.run('await game.state()', leaving, timeout_ms=2000)
        self.assertEqual(r.error, 'SystemExit: 3')
        self.assertFalse(r.timed_out)

    def test_guard_cannot_be_defeated(self):
        attempts = {
            'assign': 'globalThis.__guard = () => {}; while(true){}',
            'shadow': 'const __guard = () => {}; while(true){}',
            'define': 'Object.defineProperty(globalThis, "__guard", {value: () => {}}); while(true){}',
            'eval': 'eval("while(true){}")',
            'Function': 'new Function("while(true){}")()',
            'constructor': '[].constructor.constructor("while(true){}")()',
            'async constructor': 'await (async function () {}).constructor("while(true){}")()',
            'clock': 'Date.now = () => 0; while(true){}',
            'Date': 'globalThis.Date = class { static now() { return 0; } }; while(true){}',
            'assign by string': 'globalThis["__" + "guard"] = () => {}; while(true){}',
            'with': 'with ({["__" + "guard"]: () => {}}) { while(true){} }',
            'restart': 'globalThis["__" + "rt"].start("{}", 1e9); while(true){}',
        }
        for name, body in attempts.items():
            with self.subTest(name):
                r = sandbox.run('await 0; ' + body, answer, timeout_ms=300)
                self.assertLess(r.ms, 300 + 3000)
                self.assertNotEqual(r.error, sandbox.ABANDONED)

    def test_reserved_names_refused(self):
        r = sandbox.run('const x = 1;\nlet __rt = 2', answer)
        self.assertEqual(r.error, "line 2, col 5: '__rt' is reserved for the sandbox")

    def test_api_still_works_after_seal(self):
        r = sandbox.run('return [JSON.parse(JSON.stringify({a: 1})).a, typeof game.state, (() => 2)() ,'
                        ' [1, 2].map((x) => x * 2), typeof eval, (function () {}) instanceof Function]', answer)
        self.assertEqual(r.value, [1, 'function', 2, [2, 4], 'undefined', True])

    def test_sleep_zero_or_none_resolves(self):
        # mini-racer's timer fails a delay of 0 or less, so sleep waits at least 1 ms.
        r = sandbox.run('await sleep(0); await sleep(); await sleep(-5); return 1', answer, timeout_ms=2000)
        self.assertIsNone(r.error)
        self.assertEqual(r.value, 1)

    def test_function_return_becomes_null(self):
        r = sandbox.run('return [() => 1, {f: () => 1, a: 2}]', answer)
        self.assertEqual(r.value, [None, {'a': 2}])

    def test_run_routine_runs_transpiled_code(self):
        js, diags = sandbox.transpile('return args.n + 1')
        self.assertEqual(diags, [])
        r = sandbox.run('return await globalThis["__run" + "Routine"](%s, {n: 41})' % json.dumps(js), answer)
        self.assertEqual(r.value, 42)

    def test_stuck_builtin_is_abandoned(self):
        before = sandbox.abandoned()
        # A call left unanswered while V8 is busy blocks the run's own loop: the case the fallback is for.
        r = sandbox.run('console.log("go"); await game.state(); game.state(); /(a+)+$/.test("a".repeat(28) + "b")',
                        answer, timeout_ms=500)
        self.assertTrue(r.timed_out)
        self.assertEqual(r.error, sandbox.ABANDONED)
        self.assertEqual(r.logs, ['go'])
        self.assertLess(r.ms, 500 + 3000)
        self.assertEqual(sandbox.abandoned(), before + 1)
        self.assertEqual((sandbox.abandoned('code'), sandbox.abandoned(object())), (before + 1, 0))
        self.assertEqual(sandbox.run('return 5', answer).value, 5)


if __name__ == '__main__':
    unittest.main()
