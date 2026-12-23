"""playercli.py and rondbg.py: the commands play and tell."""
import contextlib
import io
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import _test_state  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import planclient  # noqa: E402
import playercli  # noqa: E402
import playerfiles  # noqa: E402
import playerrun  # noqa: E402
import rondbg  # noqa: E402

RUN_FILE = playerfiles.player_dir() / 'run.json'


class PlayTest(unittest.TestCase):
    def setUp(self):
        self.sent, self.briefs, self.ends = [], [], [playerrun.Result('Won.', None, 9)]
        self.prepared, self.reply = [], {'ok': True, 'data': {}}
        case = self

        class Runner:
            def __init__(self, launch, slot, watch, started, folder, overdue):
                self.started, case.overdue = started, overdue

            def __call__(self, brief, n):
                case.assertTrue(RUN_FILE.exists())
                case.briefs.append(brief)
                self.started('session-%d' % n)
                end = case.ends.pop(0)
                if isinstance(end, BaseException):
                    raise end
                return end
        for target, name, value in (
                (playerfiles, 'pack_folder', lambda given: given or 'pack'),
                (playerfiles, 'prepare', lambda folder, model: self.prepared.append((folder, model))),
                (playerrun, 'Runner', Runner), (playercli, 'piped_brief', lambda: ''),
                (rondbg, 'request', lambda *a: self.sent.append(a) or self.reply)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = rondbg.main(list(argv))
        return code, out.getvalue()

    def test_the_report_is_all_it_prints(self):
        self.ends.insert(0, playerrun.Result('HANDOVER', None, 15))
        self.assertEqual(self.run_cli('play', '--model', 'haiku', '--brief', 'A quick match'), (0, 'Won.\n'))
        self.assertEqual(self.briefs, ['A quick match', playerrun.HANDOVER_BRIEF])
        self.assertEqual(self.prepared, [('pack', 'haiku')])
        self.assertEqual(self.sent[0][:2], ('player_event', {'kind': 'started', 'session': 'session-1',
                                                             '_source': 'hook'}))
        self.assertFalse(RUN_FILE.exists())

    def test_the_runner_asks_the_engine_whether_a_player_ignores_its_handover(self):
        self.run_cli('play', '--model', 'haiku')
        self.assertFalse(self.overdue('session-1'))
        self.assertEqual(self.sent[-1][:2], ('player_event', {'kind': 'overdue', 'session': 'session-1',
                                                              '_source': 'hook'}))
        self.reply = {'ok': True, 'data': {'overdue': True}}
        self.assertTrue(self.overdue('session-1'))
        self.reply = {'ok': False, 'error': 'no engine'}
        self.assertFalse(self.overdue('session-1'))

    def test_the_brief_from_stdin_or_the_default(self):
        with mock.patch.object(playercli, 'piped_brief', lambda: 'from the pipe'):
            self.run_cli('play', '--model', 'haiku')
        self.ends = [playerrun.Result('Won.', None, 9)]
        self.run_cli('play', '--model', 'haiku', '--folder', 'mine')
        self.assertEqual(self.briefs, ['from the pipe', 'A match is running. Play it to its end.'])
        self.assertEqual(self.prepared[1], ('mine', 'haiku'))

    def test_an_engine_that_does_not_answer_is_not_fatal(self):
        for error in (planclient.NoReply('error: no reply'), OSError('reset'), ValueError('not json')):
            self.ends = [playerrun.Result('Won.', None, 9)]
            with mock.patch.object(rondbg, 'request', mock.Mock(side_effect=error)):
                self.assertEqual(self.run_cli('play', '--model', 'haiku'), (0, 'Won.\n'))

    def test_nothing_to_run_with(self):
        with mock.patch.object(playerfiles, 'prepare', mock.Mock(side_effect=playerfiles.NoPlayer('no sheet'))):
            self.assertEqual(self.run_cli('play', '--model', 'haiku'),
                             (2, 'NO SOLO PLAYER: no sheet. Use the ron-player agent.\n'))
        self.assertFalse(RUN_FILE.exists())
        with self.assertRaises(SystemExit):
            self.run_cli('play')                            # no model named

    def test_stopped_from_outside(self):
        self.ends = [playerrun.Stopped(3)]
        self.assertEqual(self.run_cli('play', '--model', 'haiku'), (3, ''))
        self.ends = [playerrun.Stopped(1, 'PLAYER STOPPED: the engine is not running.')]
        self.assertEqual(self.run_cli('play', '--model', 'haiku'),
                         (1, 'PLAYER STOPPED: the engine is not running.\n'))
        self.ends = [KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            self.run_cli('play', '--model', 'haiku')
        self.assertFalse(RUN_FILE.exists())                 # however it ends

    def test_one_at_a_time(self):
        with mock.patch.object(playercli.playerslot.Slot, 'claim', lambda self: 4711):
            self.assertEqual(self.run_cli('play', '--model', 'haiku'),
                             (1, 'A PLAYER ALREADY RUNS (pid 4711): hands off, or play --stop first.\n'))
        self.assertEqual(self.briefs, [])

    def test_stop(self):
        self.assertEqual(self.run_cli('play', '--stop'), (0, 'no player runs\n'))
        for done, got in ((True, (0, 'player stopped\n')), (None, (1, 'the player could not be stopped\n'))):
            with mock.patch.object(playercli.playerslot.Slot, 'stop', lambda self, d=done: d):
                self.assertEqual(self.run_cli('play', '--stop'), got)
        self.assertEqual(self.sent, [])


class BriefTest(unittest.TestCase):
    def pipe(self, data, close):
        r, w = os.pipe()
        os.write(w, data)
        stream = types.SimpleNamespace(isatty=lambda: False, fileno=lambda: r)
        self.addCleanup(os.close, r)
        if close:
            os.close(w)
        else:
            self.addCleanup(os.close, w)
        return stream

    def test_piped(self):
        self.assertEqual(playercli.piped_brief(self.pipe('Zoë plays\r\n'.encode('utf-8'), True)), 'Zoë plays')
        self.assertEqual(playercli.piped_brief(self.pipe(b'', True)), '')

    def test_a_pipe_left_open_does_not_hold_it_up(self):
        self.assertEqual(playercli.piped_brief(self.pipe(b'go', False), wait_s=0.2), 'go')

    def test_a_terminal_or_no_stdin(self):
        self.assertEqual(playercli.piped_brief(types.SimpleNamespace(isatty=lambda: True)), '')
        with mock.patch.object(sys, 'stdin', None):
            self.assertEqual(playercli.piped_brief(), '')
        self.assertEqual(playercli.piped_brief(io.StringIO('x')), '')           # a stream with no file under it


class TellTest(unittest.TestCase):
    def test_tell(self):
        rep = {'ok': True, 'data': {'lines': ['message 3 kept for the player']}}
        for reply, code, text in ((rep, 0, 'message 3 kept for the player\n'),
                                  ({'ok': False, 'error': 'an empty message'}, 1, 'error: an empty message\n')):
            out = io.StringIO()
            with mock.patch.object(rondbg, 'request', return_value=reply) as request, contextlib.redirect_stdout(out):
                self.assertEqual(rondbg.main(['tell', 'more Farms']), code)
            self.assertEqual(request.call_args.args[:2],
                             ('player_event', {'kind': 'tell', 'text': 'more Farms', '_source': 'hook'}))
            self.assertEqual(out.getvalue(), text)


if __name__ == '__main__':
    unittest.main()
