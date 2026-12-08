import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import incident  # noqa: E402

GB = 2 ** 30


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class BookTest(unittest.TestCase):
    def setUp(self):
        # a run folder whose path has non-ASCII letters (a user name such as Usuário): files keep the real name
        self.tmp = Path(tempfile.mkdtemp(prefix='incident-Usuário-'))
        self.run = self.tmp / 'runs' / '2026-12-08-001'
        self.run.mkdir(parents=True)
        self.clock = Clock()
        self.free = 100 * GB

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def book(self, **kw):
        args = dict(clock=self.clock, free_bytes=lambda p: self.free, player='you')
        args.update(kw)
        return incident.Book(self.run, **args)

    def folders(self):
        d = self.run / 'incidents'
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    def txt(self, inc):
        return (self.run / inc.folder).joinpath('incident.txt').read_text(encoding='utf-8')

    def test_kinds(self):
        self.assertEqual(incident.KINDS, ('crash', 'freeze', 'fatal', 'error', 'revived-crash', 'mark'))

    def test_repeat_makes_one_incident(self):
        b = self.book()
        first = b.open('error', 'Bad thing 7', frame=150, game_time='00:10', where='Unit::path')
        self.assertIsNotNone(first)
        for i in range(99):
            self.clock.t += 1 / 15
            self.assertIsNone(b.open('error', 'Bad thing 7', frame=151 + i, game_time='00:%02d' % (10 + i // 15),
                                     where='Unit::path'))
        self.assertEqual(self.folders(), ['01-00.10-error'])
        self.assertEqual(first.seen, 100)
        self.assertEqual(first.last, '00:16')
        self.assertIn('seen 100 times, last at 00:16', self.txt(first))
        self.assertIs(b.find('error', 'Bad thing 9', 'Unit::path'), first)

    def test_numbers_stripped_in_key(self):
        self.assertEqual(incident.key('error', 'Unit 12 lost at 0x4F', None),
                         incident.key('error', 'Unit 7 lost at 0x9F', None))
        self.assertNotEqual(incident.key('error', 'Unit 12 lost', 'A::f'), incident.key('error', 'Unit 12 lost', 'B::g'))
        self.assertNotEqual(incident.key('error', 'Unit lost', None), incident.key('fatal', 'Unit lost', None))
        b = self.book()
        self.assertIsNotNone(b.open('error', 'Unit 12 lost', frame=1, game_time='00:00'))
        self.assertIsNone(b.open('error', 'Unit 13 lost', frame=2, game_time='00:00'))
        self.assertIsNotNone(b.open('error', 'Unit 13 lost', frame=3, game_time='00:00', where='Other::place'))

    def test_marks_always_new(self):
        b = self.book()
        a = b.open('mark', 'marked by you', frame=15, game_time='00:01')
        c = b.open('mark', 'marked by you', frame=15, game_time='00:01')
        self.assertIsNotNone(a)
        self.assertIsNotNone(c)
        self.assertEqual((a.n, c.n), (1, 2))
        self.assertEqual(self.folders(), ['01-00.01-mark', '02-00.01-mark'])

    def test_cap_20(self):
        # docs/debug-sessions.md: 20 incidents per session; past it the folder holds incident.txt only
        b = self.book()
        incs = [b.open('error', 'trouble %s' % chr(65 + i), frame=i, game_time='00:00') for i in range(25)]
        self.assertTrue(all(incs))
        self.assertEqual(len(self.folders()), 25)
        self.assertEqual([b.may_dump(i) for i in incs[:20]], [None] * 20)
        self.assertEqual({b.may_dump(i) for i in incs[20:]}, {'limit'})
        self.assertEqual([i.capped for i in incs], [None] * 20 + ['limit'] * 5)

    def test_past_the_cap_incident_txt_only(self):
        # past a cap a new problem costs one small file: incident.txt saying why, every other file skipped
        b = self.book(max_incidents=1)
        b.open('error', 'first', frame=1, game_time='00:00')
        late = b.open('error', 'second', frame=2, game_time='00:00')
        self.assertEqual(late.capped, 'limit')
        self.assertEqual(set(late.files.values()), {'skipped (limit)'})
        self.assertEqual(sorted(p.name for p in late.path.iterdir()), ['incident.txt'])
        text = self.txt(late)
        self.assertIn("Limit: past the session's limit (1 incidents or 500 MB of dumps): this folder holds "
                      "incident.txt only", text)
        self.assertRegex(text, r'match-log\.txt +skipped \(limit\)')
        self.assertRegex(text, r'dump\.txt +skipped \(limit\)')
        # the dump bytes cap: an incident under 20 is capped too
        b2 = self.book()
        b2.add_dump_bytes(500 * 2 ** 20)
        self.assertEqual(b2.open('fatal', 'third', frame=3, game_time='00:00').capped, 'limit')
        # low disk
        self.free = 1 * GB
        low = self.book().open('crash', 'the game crashed', frame=4, game_time='00:00')
        self.assertEqual(low.capped, 'less than 2 GB free')
        self.assertIn("Limit: less than 2 GB free on the run folder's drive", self.txt(low))
        self.assertRegex(self.txt(low), r'installed\.txt +skipped \(less than 2 GB free\)')
        self.free = 100 * GB
        self.assertIsNone(self.book().open('error', 'fine', frame=5, game_time='00:00').capped)

    def test_dump_byte_cap(self):
        b = self.book()
        a = b.open('error', 'one', frame=1, game_time='00:00')
        self.assertIsNone(b.may_dump(a))
        b.add_dump_bytes(300 * 2 ** 20)
        self.assertIsNone(b.may_dump(a))
        b.add_dump_bytes(200 * 2 ** 20)
        self.assertEqual(b.dump_bytes, 500 * 2 ** 20)
        c = b.open('error', 'two', frame=2, game_time='00:00')
        self.assertEqual(b.may_dump(c), 'limit')

    def test_low_disk_skips_dump(self):
        self.free = 1 * GB
        b = self.book()
        a = b.open('freeze', 'freeze: no new frame for 5 s while the match plays', frame=None, game_time=None)
        self.assertEqual(b.may_dump(a), 'less than 2 GB free')
        self.assertEqual(a.capped, 'less than 2 GB free')
        self.assertEqual(self.folders(), ['01-xx.xx-freeze'])
        self.assertTrue((self.run / a.folder / 'incident.txt').exists())     # the folder's real (non-ASCII) name
        self.assertIn('Usuário', str(a.path))
        self.free = 2 * GB + 100 * 2 ** 20                                     # enough room once the dump is made
        self.assertIsNone(b.may_dump(a))

        def broken(p):
            raise OSError('no such drive')
        self.assertIsNone(self.book(free_bytes=broken).may_dump(a))          # unknown free space: the dump is small

    def test_folder_name(self):
        b = self.book()
        a = b.open('error', 'Something broke', frame=15 * 187, game_time='03:07', where='Map::load')
        self.assertEqual(a.folder, 'incidents\\01-03.07-error')
        self.assertEqual(a.path, self.run / 'incidents' / '01-03.07-error')
        self.assertTrue(a.path.is_dir())
        self.assertEqual((a.n, a.kind, a.text, a.where, a.frame, a.game_time, a.mode, a.seen, a.last),
                         (1, 'error', 'Something broke', 'Map::load', 15 * 187, '03:07', 'single', 1, '03:07'))
        self.assertRegex(a.wall, r'^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$')
        d = b.open('crash', 'the game crashed', frame=15 * 187, game_time=None)   # game time from the frame
        self.assertEqual(d.folder, 'incidents\\02-03.07-crash')
        with self.assertRaises(ValueError):
            b.open('boom', 'x', frame=1, game_time='00:00')

    def test_incident_without_dump(self):
        # the dump failed or never came (the game died, the engine was busy): incident.txt still says what is missing
        b = self.book()
        a = b.open('fatal', 'Out of memory 12', frame=300, game_time='00:20', where='Heap::grow', mode='multiplayer')
        raw = (a.path / 'incident.txt').read_bytes()
        self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))                   # CRLF only
        text = raw.decode('utf-8')
        self.assertIn('Kind: fatal', text)
        self.assertIn('Level: 3 (FATAL)', text)
        self.assertIn('Where: Heap::grow', text)
        self.assertIn('Mode: multiplayer debug', text)
        self.assertIn('Who played: the person', text)
        self.assertIn('Guess: no agent guess yet', text)
        self.assertRegex(text, r'dump\.txt +not made yet')
        self.assertRegex(text, r'game\.dmp +not made yet')
        a.files['dump.txt'] = 'not made: the game did not answer'
        a.write_incident_txt()
        self.assertIn('not made: the game did not answer', self.txt(a))
        (a.path / 'guess.md').write_text('# What happened', encoding='utf-8')
        a.write_incident_txt()
        self.assertIn('Guess: written (guess.md)', self.txt(a))


if __name__ == '__main__':
    unittest.main()
