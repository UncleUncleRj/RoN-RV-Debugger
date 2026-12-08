"""Errors on screen (docs/debug-sessions.md): the lines for the game's message log, throttled and folded
(youplay.LineGate), cut to one short line, and the daemon's _post_line that hands them to agent.js's dbgline."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import gametext  # noqa: E402
import youplay  # noqa: E402
from youplay import LineGate, line_text  # noqa: E402

MORE = ' (+%d more, see the timeline)'


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class LineGateTest(unittest.TestCase):
    def test_line_throttle_and_fold(self):
        c = Clock()
        gate = LineGate(c)
        posted = []
        for i in range(31):                             # 31 identical lines in 1 s (digits apart: one problem)
            c.t = 100 + i / 31
            line = gate.offer('[Debugger] script: ERROR: Line %d: unknown name' % (i + 1))
            if line:
                posted.append(line)
        self.assertEqual(posted, ['[Debugger] script: ERROR: Line 1: unknown name'])
        c.t = 102.0                                     # the next distinct line, after 2 s
        self.assertEqual(gate.offer('[Debugger] plugin: loader.log: load failed'),
                         '[Debugger] plugin: loader.log: load failed' + MORE % 30)
        c.t = 104.5
        self.assertIsNone(gate.offer('[Debugger] script: ERROR: Line 9: unknown name'))   # once per 30 s
        self.assertIsNone(gate.flush())                 # only the same text waits: not before its 30 s
        c.t = 130.0
        self.assertEqual(gate.offer('[Debugger] script: ERROR: Line 3: unknown name'),
                         '[Debugger] script: ERROR: Line 3: unknown name' + MORE % 1)

    def test_flush_shows_a_held_line(self):
        c = Clock()
        gate = LineGate(c)
        self.assertEqual(gate.offer('[Debugger] warning: a'), '[Debugger] warning: a')
        c.t += 0.5
        self.assertIsNone(gate.offer('[Debugger] warning: b'))
        c.t += 0.5
        self.assertIsNone(gate.offer('[Debugger] warning: c'))
        self.assertIsNone(gate.flush())                 # within 2 s
        c.t += 1.0
        self.assertEqual(gate.flush(), '[Debugger] warning: c' + MORE % 1)      # the newest held line, b counted
        self.assertIsNone(gate.flush())
        c.t += 1.0
        self.assertIsNone(gate.offer('[Debugger] warning: a'))                  # a: still within its 30 s
        c.t += 40
        self.assertEqual(gate.flush(), '[Debugger] (+1 more, see the timeline)')   # its 30 s over: the count
        self.assertIsNone(gate.flush())

    def test_line_cut_120(self):
        msg = 'x' * 300
        line = line_text('warning', msg)
        self.assertEqual(len(line), 120)
        self.assertTrue(line.startswith('[Debugger] warning: xxx'))
        self.assertTrue(line.endswith('...'))
        self.assertEqual(line_text('script', 'ERROR:\r\n  Line 12:\tbad'), '[Debugger] script: ERROR: Line 12: bad')
        c = Clock()
        gate = LineGate(c)
        gate.offer(line_text('warning', 'first'))
        gate.offer(line_text('warning', 'second'))
        c.t += 3
        folded = gate.offer(line)                       # the fold note fits in the 120 characters too
        self.assertEqual(len(folded), 120)
        self.assertTrue(folded.endswith('...' + MORE % 1), folded)


class FakeRpc:
    def __init__(self):
        self.lines = []

    def dbgline(self, text, cfg):
        self.lines.append(text)
        return {'queued': len(self.lines)}

    def status(self):
        return {'playing': 1, 'mp': False}


class DaemonLineTest(unittest.TestCase):
    def daemon(self, game_lines=True, mp=False):
        from daemon import Daemon
        d = Daemon.__new__(Daemon)
        d.rpc = FakeRpc()
        sym = SimpleNamespace(addr=lambda name: 0x1000)
        d.game = SimpleNamespace(rpc=d.rpc, sym=sym, alive=lambda: True)
        d.sym = sym
        d.recorder = SimpleNamespace(mp=mp)
        d.game_lines = game_lines
        d._line_gate = LineGate(Clock())
        return d

    def test_game_lines_off(self):
        d = self.daemon(game_lines=False)
        d._post_line('[Debugger] warning: x')
        self.assertIsNone(d._line_flush())
        self.assertEqual(d.rpc.lines, [])
        d = self.daemon(game_lines=True)
        d._post_line('[Debugger] warning: x')
        d._post_line('[Debugger] warning: y')          # within 2 s: held
        self.assertEqual(d.rpc.lines, ['[Debugger] warning: x'])

    def test_line_in_multiplayer_mode(self):
        d = self.daemon(mp=True)                        # the one game call the multiplayer debug mode keeps
        d._post_line('[Debugger] box: Rise of Nations: Out of memory')
        self.assertEqual(d.rpc.lines, ['[Debugger] box: Rise of Nations: Out of memory'])

    def test_line_config(self):
        from common import MAP
        from symbols import Symbols
        cfg = gametext.line_config(Symbols.load(MAP))
        self.assertEqual(cfg['fn'], 0x007E9A50)         # MessageWin::add_simple_message(String const &, int, int)
        self.assertEqual(cfg['msgwin'], 0x00E8F820)     # message_win, the object itself
        self.assertEqual(cfg['tell'], 0x604)
        self.assertEqual((cfg['duration'], cfg['ping']), (-3, 0))
        for k in ('string_wctor', 'string_default', 'string_dup', 'string_dtor'):
            self.assertGreater(cfg[k], 0x400000, k)
        self.assertEqual(youplay.LINE_MAX, 120)


class AgentSourceTest(unittest.TestCase):
    """agent.js's dbgline: the rpc only queues; the game thread adds the line at Game::loop's onEnter. And the
    stack of a severe report, taken in the Error::report hook before its box."""

    def setUp(self):
        self.src = (Path(youplay.__file__).parent / 'agent.js').read_text(encoding='utf-8')

    def part(self, start, end):
        return self.src[self.src.index(start):self.src.index(end, self.src.index(start))]

    def test_dbgline_posts_from_game_loop_only(self):
        queue = self.part('function dbglineQueue(text, cfg)', 'function dbglineDrain()')
        self.assertNotIn('NativeFunction', queue)                  # the rpc thread never calls the game
        self.assertEqual(self.src.count('dbglineDrain()'), 2)      # its definition and the Game::loop hook
        self.assertIn('onEnter() { st.loopCalls++; playRearm(); if (you.on) youLoop(); if (dl.q.length) dbglineDrain(); '
                      'pump(); },', self.src)
        drain = self.part('function dbglineDrain()', '// ---- end of Errors on screen')
        self.assertIn('win.add(c.tell).readU8() === 0', drain)     # dropped when the window does not tell
        self.assertLess(drain.index('string_dup'), drain.index('va(c.fn)'))       # an owned String goes in
        self.assertIn("'void', ['pointer', 'pointer', 'int', 'int'], 'thiscall')(win, s, c.duration, c.ping)", drain)
        self.assertLess(drain.index('va(c.fn)'), drain.index('dtor(s);'))         # ours closed after the call

    def test_report_stack_taken_in_the_report_hook(self):
        hook = self.part('// Error::report(int, String const &msg', 'out.error = true;')
        self.assertIn('if (youWantsStack(level, caller, text)) Object.assign(m, youReportStack(this.context));', hook)
        fn = self.part('function youReportStack(ctx)', 'threadId: Process.getCurrentThreadId()')
        self.assertLess(fn.index('Backtracer.ACCURATE'), fn.index('Backtracer.FUZZY'))   # accurate, fuzzy fallback
        self.assertIn('limit: YOU_STACK_MAX - 1', fn)
        self.assertIn('return {stack: stack, regs: regs, threadId: Process.getCurrentThreadId()};', self.src)
        self.assertIn('const YOU_STACK_MAX = 48;', self.src)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_report_stack_once_per_report_per_session(self):
        # youWantsStack under node: the first report of each distinct problem gets its stack, later repeats none,
        # however much later (not once a second); numbers in the text do not make a report new; a capped set
        fn = self.part('function youWantsStack(level, caller, text)', '\n}\n') + '\n}\n'
        harness = ('const you = {stacked: new Set()};\nconst YOU_STACKS = 3;\n' + fn +
                   'const got = [youWantsStack(2, 4198400, "Unit 12 lost"), youWantsStack(2, 4198400, "Unit 12 lost"),'
                   ' youWantsStack(2, 4198400, "Unit 77 lost"), youWantsStack(3, 4198400, "Unit 12 lost"),'
                   ' youWantsStack(1, 4198400, "a warning"), youWantsStack(2, 4202496, "Unit 12 lost"),'
                   ' youWantsStack(2, 4206592, "Other"), youWantsStack(2, 4206592, "Other")];\n'
                   'console.log(JSON.stringify({got: got, size: you.stacked.size}));\n')
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'stack_harness.js'
            script.write_text(harness, encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # first, repeat, same text but other numbers, level 3 is another problem, a warning never, another call
        # site, then the set is full (YOU_STACKS 3 here): no more stacks
        self.assertEqual(r['got'], [True, False, False, True, False, True, False, False])
        self.assertEqual(r['size'], 3)


if __name__ == '__main__':
    unittest.main()
