"""The Recorder's severe problems and their incident folders: what is severe, one folder per incident, RON
Revived's crash files, the cap, and the report's stack."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import youplay  # noqa: E402
from _recorder_fixtures import RecorderCase  # noqa: E402


class RecorderIncidentTest(RecorderCase):
    """Severe problems and their incident folders (docs/debug-sessions.md "Severe problems", "The incident
    folder")."""
    def test_recent_problems_behind_the_count(self):
        # the window's debug card lists the problem lines its count counts: the latest few, a repeat counted on one
        self.make()
        self.you('match', 0, on=True)
        self.you('error', 40, level=1, text='Safe to Ignore: PROBABLY a warning')
        self.you('error', 41, level=1, text='Safe to Ignore: PROBABLY a warning')
        got = self.rec.recent_problems()
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]['kind'], got[0]['n'], got[0]['text']),
                         ('warning', 2, 'WARNING: Safe to Ignore: PROBABLY a warning'))
        self.assertEqual(got[0]['at'], youplay.game_time(41))
        for i in range(youplay.RECENT_PROBLEMS + 2):
            self.you('error', 50 + i, level=1, text='other %d' % i)
        got = self.rec.recent_problems()
        self.assertEqual(len(got), youplay.RECENT_PROBLEMS)
        self.assertEqual(got[-1]['text'], 'WARNING: other %d' % (youplay.RECENT_PROBLEMS + 1))
        self.assertEqual(self.rec.card()['warnings'], 2 + youplay.RECENT_PROBLEMS + 2)

    def test_level2_is_severe_level1_is_line(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (10, 20, 30):
            self.frames_tick(f, 0.25)
        self.you('error', 40, level=1, text='Safe to Ignore: PROBABLY a warning', caller=0x401000)
        self.assertEqual(self.incident_dirs(), [])
        self.assertEqual(len(self.kinds('warning')), 1)
        self.assertEqual(self.severe, [])
        self.you('error', 41, level=2, text='Something broke', caller=0x401000)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])
        folder = self.run_dir / 'incidents' / '01-00.02-error'
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['before', 'incident.txt', 'installed.txt', 'match-log.txt', 'match.txt', 'shot.png'])
        self.assertEqual(sorted(p.name for p in (folder / 'before').iterdir()), ['01.jpg', '02.jpg', '03.jpg'])
        self.assertEqual(self.shot_files(), [])                     # the shot went into the incident, not shots\
        self.assertEqual((folder / 'match.txt').read_bytes(), b'Match: Quick Battle\r\n')
        self.assertEqual((folder / 'installed.txt').read_bytes(), b'Plugins\r\n  RON Revived\r\n')
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        for want in ('Kind: error', 'Text: Something broke', 'Level: 2 (ERROR)', 'Who played: the person',
                     'Guess: no agent guess yet'):
            self.assertIn(want, text)
        self.assertRegex(text, r'shot\.png +written, 1920x1080')
        self.assertRegex(text, r'before\\ +3 frames \(frames 10\.\.30\)')
        self.assertRegex(text, r'match-log\.txt +written')
        self.assertEqual([i.folder for i in self.severe], ['incidents\\01-00.02-error'])
        self.assertEqual(self.posted, ['[Debugger] warning: Safe to Ignore: PROBABLY a warning',
                                       '[Debugger] severe problem saved (error)'])
        self.clock.t += 3
        self.you('error', 90, level=3, text='Fatal thing', caller=0x401000)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error', '02-00.06-fatal'])
        self.assertIn('Level: 3 (FATAL)',
                      (self.run_dir / 'incidents' / '02-00.06-fatal' / 'incident.txt').read_text(encoding='utf-8'))
        self.assertEqual(len(self.kinds('severe')), 2)
        self.assertEqual(self.kinds('error'), [])
        self.assertEqual(self.rec.card()['warnings'], 3)            # the card counts severe lines among its warnings

    def test_severe_line_names_folder(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        for i in range(100):                                     # an ERROR report every frame
            self.clock.t += 1 / 15
            self.you('error', 30 + i, level=2, text='Bad thing %d' % i, caller=0x401000)
        sev = self.kinds('severe')
        self.assertTrue(sev[0].endswith('ERROR: Bad thing 0 -> incidents\\01-00.02-error'), sev[0])
        self.assertLessEqual(len(self.lines()), 12, self.lines())   # the repeats fold
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])  # one folder, one agent message, one line posted
        self.assertEqual(len(self.severe), 1)
        self.assertEqual(len(self.posted), 1)
        self.you('pause', 200, on=True)
        folded = [ln for ln in self.kinds('severe') if re.search(r'error again -> incidents\\01-00\.02-error \(x98\)$',
                                                                   ln)]
        self.assertTrue(folded, self.lines())
        self.assertIn('This problem: seen 100 times, last at 00:08',
                      (self.run_dir / 'incidents' / '01-00.02-error' / 'incident.txt').read_text(encoding='utf-8'))
        self.rec.mark('key')                                     # an ordinary mark stays a mark, in shots\
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])
        self.assertTrue(self.shot_files()[0].endswith('-mark.png'))
        self.rec.mark('button', severe=True)                     # the severe mark: always a new incident
        self.rec.mark('button', severe=True)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error', '02-00.13-mark', '03-00.13-mark'])
        self.assertTrue(self.kinds('severe')[-1].endswith('-> incidents\\03-00.13-mark'))
        self.assertEqual(self.rec.mark('key', severe=True), 'saved in incidents\\04-00.13-mark')

    def test_crash_folder_new_file_is_severe(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        (crash / 'crash_20261201_100000.txt').write_text('an older report', encoding='utf-8')
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.frames_tick(30)
        self.assertEqual(self.incident_dirs(), [])               # a report from before the session: not new
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005 at ron_camera.dll+0x1234',
                                                          encoding='utf-8')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)
        self.clock.t += 1
        self.rec.tick()
        self.assertEqual(self.incident_dirs(), ['01-00.02-revived-crash'])
        folder = self.run_dir / 'incidents' / '01-00.02-revived-crash'
        self.assertEqual(sorted(p.name for p in (folder / 'revived-crash').iterdir()),
                         ['crash_20261208_101500.dmp', 'crash_20261208_101500.txt'])
        self.assertTrue((folder / 'before').is_dir())
        self.assertFalse((folder / 'shot.png').exists())          # the game has died: the frames before only
        self.assertEqual(self.shots.png_calls, [])
        sev = self.kinds('severe')
        self.assertEqual(len(sev), 1)
        self.assertIn('RON Revived wrote a crash report: crash_20261208_101500', sev[0])
        self.assertRegex((folder / 'incident.txt').read_text(encoding='utf-8'), r'revived-crash\\ +2 files copied')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\1' * 600)     # the dump grows: copied again
        self.clock.t += 1
        self.rec.tick()
        self.assertEqual((folder / 'revived-crash' / 'crash_20261208_101500.dmp').stat().st_size, 604)
        self.assertEqual(len(self.kinds('severe')), 1)
        self.assertEqual(len(self.severe), 1)

    def test_crash_and_freeze_are_severe(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30, 45, 60):
            self.frames_tick(f, 0.25)
        for _ in range(6):
            self.clock.t += 1
            self.rec.tick()
        self.assertEqual(self.incident_dirs(), ['01-00.04-freeze'])
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': 'access violation',
                           't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-00.04-freeze', '02-00.04-crash'])
        self.assertEqual(self.shots.png_calls, [])
        self.assertEqual([i.kind for i in self.severe], ['freeze', 'crash'])

    def test_detached_after_filter_is_same_incident(self):
        # the crash caught in UnhandledExceptionFilter makes the incident (the daemon dumps it); the process ending
        # after it is the same crash: counted, no second folder, on_severe once
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30):
            self.frames_tick(f, 0.25)
        text = 'the game crashed: exception 0xC0000005 (access violation) in riseofnations.exe'
        inc = self.rec.crash_filter(text, 'riseofnations.exe')
        self.assertEqual(self.incident_dirs(), ['01-00.02-crash'])
        self.assertFalse(inc.dump_pending.is_set())             # the daemon's dump sets it
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                           't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-00.02-crash'])
        self.assertEqual(inc.seen, 2)
        self.assertEqual([i.kind for i in self.severe], ['crash'])
        txt = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertIn('Where: riseofnations.exe', txt)
        self.assertIn('seen 2 times', txt)
        self.assertTrue(any('crash again -> incidents\\01-00.02-crash' in ln for ln in self.lines()))
        self.assertFalse(self.rec.match)                        # the match closed with the crash

    def test_revived_files_join_the_crash_incident(self):
        # RON Revived's filter writes its report and minidump after ours released the game; the process then ends:
        # the files go into the crash incident's revived-crash\, no incident of their own, even when no tick saw them
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)
        self.clock.t += 0.5
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                           't': self.clock.t})
        self.rec.finish('the game closed')
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash'])
        got = inc.path / 'revived-crash'
        self.assertEqual(sorted(p.name for p in got.iterdir()), ['crash_20261208_101500.dmp',
                                                                 'crash_20261208_101500.txt'])
        self.assertRegex((inc.path / 'incident.txt').read_text(encoding='utf-8'), r'revived-crash\\ +2 files copied')
        self.assertEqual([i.kind for i in self.severe], ['crash'])

    def test_revived_files_seen_by_the_tick_join_the_crash_too(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        self.clock.t += 1
        self.rec.tick()
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)       # written later
        self.rec.finish('the game closed')                     # finish looks one last time
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash'])
        self.assertEqual(sorted(p.name for p in (inc.path / 'revived-crash').iterdir()),
                         ['crash_20261208_101500.dmp', 'crash_20261208_101500.txt'])

    def test_revived_files_long_after_a_crash_are_their_own(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        self.frames_tick(30, youplay.REVIVED_JOIN_S + 1)        # the game went on (a caught exception)
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash', '02-00.02-revived-crash'])
        self.assertFalse((inc.path / 'revived-crash').exists())

    def test_past_the_cap_incident_txt_only(self):
        # docs/debug-sessions.md "Severe problems": past the cap a new problem's folder holds incident.txt only;
        # no game reads (match.txt), no log copies, no shot; the line still names the folder, on_severe still runs
        reads = []
        self.make(match_text=lambda: reads.append('match') or 'Match\r\n',
                  installed_text=lambda: reads.append('installed') or 'Plugins\r\n')
        self.rec.book.max_incidents = 1
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='First trouble', caller=0)
        self.assertEqual(reads, ['match', 'installed'])
        self.clock.t += 40
        self.frames_tick(30)
        self.you('error', 40, level=3, text='Second trouble', caller=0)
        self.assertEqual(reads, ['match', 'installed'])         # no game read for the second
        folder = self.run_dir / 'incidents' / '02-00.02-fatal'
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['incident.txt'])
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        self.assertIn('this folder holds incident.txt only', text)
        self.assertRegex(text, r'shot\.png +skipped \(limit\)')
        self.assertTrue(self.kinds('severe')[-1].endswith('-> incidents\\02-00.02-fatal (limit: incident.txt only)'))
        self.assertEqual([i.n for i in self.severe], [1, 2])     # the daemon still gets it (the line, the agent)
        self.assertEqual(len(self.posted), 2)
        self.assertEqual(self.rec.n_shots, 1)

    def test_early_incident_adopted(self):
        # a crash before the Recorder existed (loading): the daemon opened it in the session's Book; the Recorder
        # takes that Book, names the incident in its timeline and its summary, and the later detached counts in
        import incident
        book = incident.Book(self.run_dir, clock=self.clock, free_bytes=lambda p: 100 * 2 ** 30, player='you')
        early = book.open('crash', 'the game crashed: exception 0xC0000005 (access violation) in plugin.dll',
                          frame=None, game_time=None, where='plugin.dll')
        early.early = True
        rec = self.make(book=book)
        self.assertIs(rec.book, book)
        rec.adopt_early()
        rec.adopt_early()                                        # once
        lines = [ln for ln in self.kinds('severe') if 'before the session' in ln]
        self.assertEqual(len(lines), 1)
        self.assertIn('-> incidents\\01-xx.xx-crash', lines[0])
        rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                      't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-xx.xx-crash'])
        self.assertEqual(early.seen, 2)
        text = rec.finish('the start failed').read_text(encoding='utf-8')
        self.assertIn('Incidents: 1', text)
        self.assertRegex(text, r'01  crash +--:--  incidents\\01-xx\.xx-crash')

    def test_severe_callbacks_failing_keep_the_folder(self):
        def boom(*_a):
            raise RuntimeError('the game did not answer')
        self.make(match_text=boom, installed_text=None, on_severe=boom, post_line=boom)
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=3, text='Out of memory', caller=0)
        folder = self.run_dir / 'incidents' / '01-00.01-fatal'
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'match\.txt +not written: RuntimeError: the game did not answer')
        self.assertRegex(text, r'installed\.txt +not written \(no reader\)')
        self.assertRegex(text, r'dump\.txt +not made yet')
        self.assertTrue((folder / 'match-log.txt').exists())
        self.assertTrue(any('severe problem not handed on' in ln for ln in self.kinds('note')), self.lines())

    def test_report_stack_reaches_the_incident(self):
        # hooks/you-play.js takes the stack and registers at a level 2/3 report (the box is answered after it): the
        # incident keeps them for the daemon's dump.txt
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        stack = [0x00A2E550, 0x0057F1A3, 0x06001234]
        regs = {'eax': 1, 'ecx': 0x0A1B2C30, 'esp': 0x0019F000, 'eip': 0x00A2E550}
        self.you('error', 20, level=2, text='Unit lost its path', caller=0, stack=stack, regs=regs, threadId=4242)
        self.assertEqual(len(self.severe), 1)
        self.assertEqual(self.severe[0].report_stack, {'thread_id': 4242, 'level': 2, 'text': 'Unit lost its path',
                                                       'frames': stack, 'regs': regs})
        self.clock.t += 3
        self.you('error', 60, level=3, text='No stack sent', caller=0)                  # older agent: none
        self.assertIsNone(self.severe[1].report_stack)
        self.clock.t += 3
        self.you('error', 61, level=1, text='a warning', caller=0, stack=stack)        # level 1: no incident
        self.assertEqual(len(self.severe), 2)


if __name__ == '__main__':
    unittest.main()
