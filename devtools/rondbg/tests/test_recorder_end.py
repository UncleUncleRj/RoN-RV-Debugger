"""The end of a recording: finish, run.json's who-plays, the summary, and the match log's sections."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from _recorder_fixtures import RecorderCase  # noqa: E402


class RecorderEndTest(RecorderCase):
    """The end of a recording: finish, run.json's who-plays, the summary and the match log."""
    def test_finish_without_match(self):
        self.make()
        path = self.rec.finish('game closed')
        self.assertEqual(path, self.run_dir / 'summary.txt')
        text = path.read_text(encoding='utf-8')
        self.assertIn('no match played', text)
        self.assertIn('Random Land Map', text)
        self.assertIn('game closed', text)
        self.assertEqual(self.said, ["The person's game ended (game closed); logs in %s; read summary.txt first; "
                                     "review only when the person asks." % self.run_dir])
        info = json.loads((self.run_dir / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual((info['player'], info['recording'], info['how_ended']), ('you', True, 'game closed'))
        self.assertEqual(info['pid'], 1)
        self.assertEqual(self.rec.card()['ended'], 'game closed')

    def test_session_names_who_plays(self):
        # docs/debug-sessions.md "Debug sessions": the Recorder runs for every start, the agent's games too
        self.make()
        self.assertEqual(self.kinds('note')[0].split(None, 3)[3], 'Debug session: the person plays')
        self.rec.finish('test over')
        self.assertTrue(self.rec.summary_path.read_text(encoding='utf-8').startswith(
            'Debug session %s: the person played; the agent did not act.' % self.run_dir.name))
        self.assertEqual(self.rec.run_info()['player'], 'you')
        (self.run_dir / 'timeline.txt').unlink()
        self.said.clear()
        self.make(player='agent')
        self.assertEqual(self.kinds('note')[0].split(None, 3)[3], 'Debug session: the agent plays')
        self.rec.mark('agent')
        self.assertIn('marked by the agent', '\n'.join(self.kinds('mark')))
        self.rec.finish('stopped')
        self.assertTrue(self.rec.summary_path.read_text(encoding='utf-8').startswith(
            'Debug session %s: the agent played.' % self.run_dir.name))
        info = json.loads((self.run_dir / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(info['player'], 'agent')
        self.assertEqual(self.said, [])           # the agent is not told its own game ended as if it were the person's
        with self.assertRaises(ValueError):
            self.make(player='robot')

    def test_finish_is_idempotent(self):
        self.make()
        self.you('match', 0, on=True)
        a = self.rec.finish('End pressed')
        n = len(self.lines())
        b = self.rec.finish('game exited: process-terminated')
        self.assertEqual(a, b)
        self.assertEqual(len(self.said), 1)
        self.assertIn('End pressed', self.said[0])
        self.assertEqual(len(self.lines()), n)
        self.you('error', 50, level=2, text='after the end', caller=0)
        self.assertEqual(len(self.lines()), n)

    def test_summary_lists_shots_with_lines(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Unit lost its path', caller=0)
        self.clock.t += 5
        self.frames_tick(80)
        self.rec.mark()
        self.you('match', 300, on=False)
        card = self.rec.card()
        self.assertEqual((card['shots'], card['warnings'], card['ended']), (2, 1, None))
        self.assertIn('marked by you', card['last'])
        text = self.rec.finish('game closed').read_text(encoding='utf-8')
        self.assertIn('incidents\\01-00.01-error\\shot.png', text)
        self.assertIn('Unit lost its path', text)
        self.assertIn('shots\\80-mark.png', text)
        self.assertIn('matches: 1', text.lower())
        self.assertRegex(text, r'severe\s+1')

    def test_match_log_sections(self):
        self.gamelog.write_bytes(b'gamelog line before the session\r\n')
        cam = self.game / 'plugins' / 'RON Revived' / 'ron_camera.log'
        cam.write_bytes(b'camera line before the session\r\n')
        self.make()
        self.rec.on_event({'type': 'log', 'frame': None, 'src': 'G', 'text': 'debug line at the menus'})
        self.rec.note('a note at the menus')
        self.you('match', 0, on=True)
        self.rec.on_event({'type': 'log', 'frame': 5, 'src': 'G', 'text': 'debug line in the match'})
        with open(self.gamelog, 'ab') as fh:
            fh.write(b'gamelog line in the match\r\n')
        with open(cam, 'ab') as fh:
            fh.write(b'camera line in the match\r\n')
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Something broke', caller=0)
        text = (self.run_dir / 'incidents' / '01-00.01-error' / 'match-log.txt').read_text(encoding='utf-8')
        heads = [ln for ln in text.splitlines() if ln.startswith('== ')]
        self.assertEqual(heads, ['== Timeline ==', '== Debug output ==', '== Game log (gamelog.txt) ==',
                                 '== Plugin logs =='])
        part = {h: text.split(h, 1)[1] for h in heads}
        self.assertIn('match started (1)', part['== Timeline =='].split('== Debug output ==')[0])
        self.assertIn('ERROR: Something broke', part['== Timeline =='].split('== Debug output ==')[0])
        self.assertNotIn('a note at the menus', text)
        self.assertIn('debug line in the match', part['== Debug output =='])
        self.assertNotIn('debug line at the menus', text)
        self.assertIn('gamelog line in the match', part['== Game log (gamelog.txt) =='])
        self.assertNotIn('gamelog line before the session', text)
        self.assertIn('-- ron_camera.log --', part['== Plugin logs =='])
        self.assertIn('camera line in the match', part['== Plugin logs =='])
        self.assertNotIn('camera line before the session', text)

    def test_summary_lists_incidents(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Unit lost its path', caller=0)
        self.clock.t += 5
        self.frames_tick(80)
        self.rec.mark('button', severe=True)
        (self.run_dir / 'incidents' / '02-00.05-mark' / 'guess.md').write_text('# What happened', encoding='utf-8')
        text = self.rec.finish('game closed').read_text(encoding='utf-8')
        self.assertIn('Incidents: 2', text)
        self.assertRegex(text, r'01  error +00:01  incidents\\01-00\.01-error  seen once, guess not written')
        self.assertRegex(text, r'02  mark +00:05  incidents\\02-00\.05-mark  seen once, guess written')
        info = json.loads((self.run_dir / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(info['incidents'], [{'n': 1, 'kind': 'error', 'folder': 'incidents\\01-00.01-error'},
                                             {'n': 2, 'kind': 'mark', 'folder': 'incidents\\02-00.05-mark'}])
        self.assertEqual(self.rec.run_info()['incidents'], info['incidents'])


if __name__ == '__main__':
    unittest.main()
