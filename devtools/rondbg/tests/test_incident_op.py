"""The op incident (incidentops.py, incidentfiles.py): a severe problem's files, and the agent's guess written."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codeapi  # noqa: E402
import incident  # noqa: E402
import incidentfiles  # noqa: E402
import mcp_tools  # noqa: E402
import rondbg  # noqa: E402
from rules import MODE_TABLE, you_refusal  # noqa: E402
from test_daemon import Daemon, FakeGame, P, S  # noqa: E402


class IncidentOpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='incident-op-Usu\u00e1rio-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.d = Daemon(sym=S, types=P)
        self.d._book = self.book = incident.Book(self.tmp / 'run', clock=lambda: 1_800_000_000.0,
                                                 free_bytes=lambda p: 100 * 2 ** 30, player='agent')
        self.first = self.book.open('error', 'Out of memory', frame=45, game_time=None)
        self.last = self.book.open('mark', 'severe mark', frame=90, game_time=None)

    def ask(self, **args):
        rep = self.d.handle({'op': 'incident', 'args': dict(args, _source='mcp')})
        self.assertTrue(rep['ok'], rep.get('error'))
        return rep['data']['lines']

    def refused(self, **args):
        rep = self.d.handle({'op': 'incident', 'args': dict(args, _source='mcp')})
        self.assertFalse(rep['ok'])
        self.assertNotIn('trace', rep)
        return rep['error']

    def put(self, name, text, inc=None):
        ((inc or self.last).path / name).write_bytes(text.replace('\n', '\r\n').encode('utf-8'))

    def test_the_newest_and_its_incident_txt_by_default(self):
        self.put('dump.txt', 'x')
        lines = self.ask()
        self.assertEqual(lines[0], 'severe problem #2 (mark): %s; files: incident.txt, dump.txt' % self.last.path)
        self.assertEqual(lines[1], 'Incident 02: mark')
        self.assertIn('Text: Out of memory', self.ask(n=1))

    def test_another_file(self):
        self.put('match-log.txt', 'one\ntwo\n')
        self.assertEqual(self.ask(file='match-log.txt')[1:], ['one', 'two'])
        self.assertEqual(self.ask(file='dump.txt')[1:], ['no dump.txt: not made yet'])
        self.assertEqual(self.ask(file='guess.md')[1:], ['no guess.md: not written'])

    def test_a_long_file_is_cut_at_a_line_end(self):
        text = '\n'.join('line %05d' % i for i in range(3000))        # 32,999 characters
        self.put('dump.txt', text + '\n')
        for args, cap in (({}, 4000), ({'max': 100}, 100), ({'max': 99999}, 12000), ({'max': 0}, 1)):
            lines = self.ask(file='dump.txt', **args)
            kept = '\n'.join(lines[1:-1])
            self.assertLessEqual(len(kept), cap)
            self.assertTrue(text.startswith(kept))
            self.assertIn('%d more characters' % (len(text) - len(kept)), lines[-1])
            if cap > 1:
                self.assertRegex(lines[-2], r'^line \d{5}$')

    def test_find(self):
        self.put('dump.txt', 'Thread 1\nMain [loop\nthread 2\n')
        self.assertEqual(self.ask(file='dump.txt', find='THREAD \\d')[1:], ['Thread 1', 'thread 2'])
        self.assertEqual(self.ask(file='dump.txt', find='[loop')[1:], ['Main [loop'])      # no expression: the words
        self.assertEqual(self.ask(file='dump.txt', find='zzz')[1:], ["no line of dump.txt matches 'zzz'"])

    def test_other_files_are_refused(self):
        self.put('game.dmp', 'secret')
        for name in ('game.dmp', 'shot.png', '../timeline.txt', str(self.last.path / 'dump.txt'), 'DUMP.TXT'):
            self.assertIn('file must be one of incident.txt, dump.txt, match-log.txt, guess.md', self.refused(file=name))

    def test_a_guess_is_written_and_replaced(self):
        path = self.last.path / 'guess.md'
        self.assertEqual(self.ask(guess='# Incident 2\nThe mod\u2019s fault'), ['guess written: %s' % path])
        self.assertEqual(path.read_bytes().decode('utf-8'), '# Incident 2\r\nThe mod\u2019s fault\r\n')
        self.assertIn('Guess: written (guess.md)', self.ask())
        self.ask(n=2, guess='Second\r\nthought\r\n')
        self.assertEqual(path.read_bytes(), b'Second\r\nthought\r\n')
        self.assertEqual(self.ask(file='guess.md')[1:], ['Second', 'thought'])
        self.assertEqual(sorted(p.name for p in self.last.path.iterdir()), ['guess.md', 'incident.txt'])
        self.assertFalse((self.first.path / 'guess.md').exists())

    def test_a_guess_past_the_limit_note(self):
        self.last.guess_note = 'limit'
        self.last.write_incident_txt()
        self.ask(guess='The game')
        self.assertIn('Guess: written (guess.md)', self.ask())

    def test_a_guess_that_cannot_be_written(self):
        self.assertIn('empty', self.refused(guess=' \n'))
        self.assertIn('4001 characters; at most 4000', self.refused(guess='x' * 4001))
        with mock.patch.object(incidentfiles, '_write_atomic', side_effect=PermissionError(13, 'Permission denied')):
            self.assertEqual(self.refused(guess='x'), 'the guess was not written: Permission denied')
        self.assertFalse((self.last.path / 'guess.md').exists())

    def test_no_such_incident(self):
        self.assertEqual(self.refused(n=3), 'no severe problem #3 in this run: it has 1 to 2')
        self.assertIn('#0', self.refused(n=0, guess='x'))
        self.d._book = None
        for args in ({}, {'guess': 'x'}, {'n': 1}):
            self.assertEqual(self.refused(**args), 'no severe problem was saved in this run')

    def test_the_recorders_book_comes_first(self):
        self.d._book, self.d.recorder = None, mock.Mock(book=self.book)
        self.assertIn('Incident 02: mark', self.ask())

    def test_no_act_in_the_game(self):
        self.assertEqual(MODE_TABLE['incident'], ('run',) * 6)
        self.assertIsNone(you_refusal('incident', {'guess': 'x'}))
        game = self.d.game = FakeGame(playing=True)
        for player in ('you', 'agent'):
            self.d.player = player
            self.ask(guess='x')
        self.assertEqual(game.altered, [])


class WiringTest(unittest.TestCase):
    def test_the_function(self):
        self.assertEqual(codeapi.function_of('incident'), 'debug.incident')
        self.assertIn('debug.incident({n?, file?, find?, max?, guess?})', codeapi.index())
        self.assertNotIn('debug.incident', codeapi.index(play=True))
        spec = mcp_tools.BY_NAME['incident']['inputSchema']['properties']['file']
        self.assertEqual(spec['enum'], list(incidentfiles.FILES))

    def test_the_command(self):
        def request(*argv):
            return rondbg.to_request(rondbg.build_parser().parse_args(['incident', *argv]))[:2]
        self.assertEqual(request(), ('incident', {}))
        self.assertEqual(request('2', '--file', 'dump.txt', '--find', 'eip', '--chars', '900'),
                         ('incident', {'n': 2, 'file': 'dump.txt', 'find': 'eip', 'max': 900}))
        self.assertEqual(request('--guess', 'The mod'), ('incident', {'guess': 'The mod'}))
        with mock.patch.object(rondbg.sys, 'stdin', mock.Mock(read=lambda: 'a\nb')):
            self.assertEqual(request('--guess', '-'), ('incident', {'guess': 'a\nb'}))


if __name__ == '__main__':
    unittest.main()
