"""playerrun.py: one stand-alone player's run, what ends it early, and the loop over the runs."""
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

import _test_state  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agentuse  # noqa: E402
import playerrun  # noqa: E402
import winproc  # noqa: E402
from playerrun import HANDOVER_BRIEF, Result, Stopped, Watch, play  # noqa: E402

OVER = Result('HANDOVER', None, 15)
QUICK = Result('HANDOVER', None, 3)
FAILED = Result('', 'API Error: 529', 0)
REPORT = Result('Won at 41:10.\nThe person wants a rematch.', None, 9)


class WordsTest(unittest.TestCase):
    def test_the_handover_word(self):
        for text in ('HANDOVER', ' handover.\n', '**HANDOVER**', '`Handover`', '"HANDOVER."', '\u201cHANDOVER\u201d'):
            self.assertTrue(playerrun.is_handover(text), text)
        for text in ('', 'HANDOVER now', 'I hand over', 'HANDOVER: notes', 'Won at 41:10.\nHANDOVER'):
            self.assertFalse(playerrun.is_handover(text), text)
        # a summary below the word is still a handover: taken for a report, it ended the players mid-match
        for text in ('HANDOVER\n\nThe match is at 31:20, Enlightenment Age.', '**HANDOVER**\r\n- Annapolis is raided'):
            self.assertTrue(playerrun.is_handover(text), text)

    def test_results(self):
        def got(d, code=0, err=b''):
            return playerrun.result_of(code, d if isinstance(d, bytes) else json.dumps(d).encode('utf-8'), err)
        self.assertEqual(got({'result': ' Won ', 'is_error': False, 'num_turns': 7}), Result('Won', None, 7))
        self.assertEqual(got(b'a warning\n{"result": "Won", "num_turns": 7}\n'), Result('Won', None, 7))
        self.assertEqual(got({'result': 'API Error:\n529.', 'is_error': True, 'num_turns': 2}).reason, 'API Error: 529')
        self.assertEqual(got({'result': 'Not logged in'}, code=1).reason, 'Not logged in')
        self.assertEqual(got(b'', 1, b'x' * 400 + b'unknown option\r\n').reason, 'x' * 286 + 'unknown option')
        self.assertIn('exit code 1', got(b'', 1).reason)
        self.assertTrue(got(b'').reason)                    # no JSON: a failure whatever the exit code
        self.assertTrue(got(b'[1]').reason)


class LoopTest(unittest.TestCase):
    def play(self, *results, brief='go'):
        """Run the loop over these results -> (exit code, the lines printed); the briefs in self.briefs."""
        left, said = list(results), []
        self.briefs, self.slept = [], []

        def run(brief, n):
            self.briefs.append(brief)
            self.assertEqual(n, len(self.briefs))
            return left.pop(0)
        code = play(run, brief, said.append, self.slept.append)
        self.assertEqual(left, [])
        return code, said

    def test_a_report_ends_it(self):
        self.assertEqual(self.play(REPORT), (0, [REPORT.text]))
        self.assertEqual(self.briefs, ['go'])
        self.assertEqual(self.play(Result('', None, 5)), (0, [playerrun.NO_WORDS]))

    def test_a_handover_starts_the_next_at_once(self):
        self.assertEqual(self.play(OVER, OVER, REPORT), (0, [REPORT.text]))
        self.assertEqual((self.briefs, self.slept), (['go', HANDOVER_BRIEF, HANDOVER_BRIEF], []))

    def test_the_first_run_fails(self):
        self.assertEqual(self.play(FAILED),
                         (2, ['NO SOLO PLAYER: API Error: 529. Use the ron-player agent.']))

    def test_a_later_failure_is_tried_once_more(self):
        self.assertEqual(self.play(OVER, FAILED, OVER, FAILED, REPORT), (0, [REPORT.text]))
        self.assertEqual((self.briefs[1:], self.slept), ([HANDOVER_BRIEF] * 4, [5.0, 5.0]))
        self.assertEqual(self.play(OVER, FAILED, FAILED), (1, [
            'PLAYER STOPPED: API Error: 529. Start play again, or use the ron-player agent.']))
        self.assertEqual(self.slept, [5.0])

    def test_three_quick_handovers_in_a_row(self):
        line = 'PLAYER STOPPED: three players in a row handed over at once.'
        self.assertEqual(self.play(QUICK, QUICK, QUICK), (1, [line]))
        self.assertEqual(self.play(QUICK, QUICK, OVER, QUICK, QUICK, REPORT), (0, [REPORT.text]))
        self.assertEqual(self.play(QUICK, QUICK, Result('HANDOVER', None, 4), REPORT), (0, [REPORT.text]))


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.now, self.engine, self.gone = 0.0, True, False
        self.watch = Watch([], lambda: self.engine, clock=lambda: self.now, exited=lambda handles: self.gone)

    def test_the_caller_is_gone(self):
        self.watch.check()
        self.gone = True
        with self.assertRaises(Stopped) as got:
            self.watch.check()
        self.assertEqual((got.exception.code, got.exception.line), (3, None))

    def test_the_engine_is_away_too_long(self):
        self.engine = False
        self.watch.check()
        self.now = 29.0
        self.watch.check()
        self.engine = True                                  # it was only restarted
        self.watch.check()
        self.engine, self.now = False, 31.0
        self.watch.check()
        self.now = 61.0
        with self.assertRaises(Stopped) as got:
            self.watch.check()
        self.assertEqual((got.exception.code, got.exception.line),
                         (1, 'PLAYER STOPPED: the engine is not running.'))


class RunnerTest(unittest.TestCase):
    """The Runner over real processes: a Python program stands in for Claude Code."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='playerrun-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sessions, self.updates = [], []
        self.slot = types.SimpleNamespace(update=lambda *a: self.updates.append(a))
        self.check = lambda: None

    def runner(self, code, **more):
        launch = types.SimpleNamespace(folder=self.tmp, env=None,
                                       command=lambda session: [sys.executable, '-c', code, session])
        return playerrun.Runner(launch, self.slot, types.SimpleNamespace(check=lambda: self.check()),
                                self.sessions.append, self.tmp, **more)

    def log(self):
        return (self.tmp / 'runs.log').read_text(encoding='utf-8')

    def test_a_run(self):
        code = ('import json, sys; brief = sys.stdin.buffer.read().decode("utf-8"); '
                'print(json.dumps({"result": brief + "|" + sys.argv[1], "num_turns": 4}))')
        got = self.runner(code)('Zoë plays', 2)
        session = self.sessions[0]
        self.assertTrue(agentuse._UUID.fullmatch(session))
        self.assertEqual(got, Result('Zoë plays|' + session, None, 4))
        self.assertEqual(self.updates[0][1:], (session, 2))
        self.assertRegex(self.log(), r'run 2  %s  report  turns 4\n' % session)

    def test_a_failed_run_gives_its_last_words(self):
        got = self.runner('import sys; sys.exit("error: unknown option")')('go', 1)
        self.assertEqual(got.reason, 'error: unknown option')
        self.assertIn('failed: error: unknown option', self.log())

    def test_a_program_that_cannot_start(self):
        run = self.runner('')
        run.launch.command = lambda session: [str(self.tmp / 'gone.exe')]
        self.assertIn('did not start', run('go', 1).reason)

    def test_a_stop_ends_the_player(self):
        def check():
            raise Stopped(3)
        self.check, tick = check, playerrun.TICK_S
        self.addCleanup(setattr, playerrun, 'TICK_S', tick)
        playerrun.TICK_S = 0.2
        with self.assertRaises(Stopped):
            self.runner('import time; time.sleep(60)')('go', 1)
        self.assertFalse(winproc.alive(self.updates[0][0]))
        self.assertIn('stopped: the caller is gone', self.log())

    def test_one_that_ignores_its_handover_is_ended_and_counts_as_handed_over(self):
        for name, value in (('TICK_S', 0.1), ('OVERDUE_TICKS', 2)):
            self.addCleanup(setattr, playerrun, name, getattr(playerrun, name))
            setattr(playerrun, name, value)
        asked = []
        run = self.runner('import time; time.sleep(60)', overdue=lambda s: asked.append(s) or len(asked) == 2)
        got = run('go', 3)
        self.assertTrue(playerrun.is_handover(got.text))
        self.assertEqual((got.reason, got.turns >= playerrun.QUICK_TURNS), (None, True))
        self.assertEqual(asked, self.sessions * 2)
        self.assertFalse(winproc.alive(self.updates[0][0]))
        self.assertRegex(self.log(), r'run 3  \S+  handover, ended by the runner  turns -\n')


if __name__ == '__main__':
    unittest.main()
