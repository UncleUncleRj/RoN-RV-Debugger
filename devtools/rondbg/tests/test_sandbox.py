"""sandbox.py: running an agent's TypeScript program in V8 against the bridge."""
import sys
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


if __name__ == '__main__':
    unittest.main()
