import datetime
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from settings import (Backup, autostart, del_ini, diff, get_ini, ini_has_keys, ini_value, listing,  # noqa: E402
                      new_run_dir, set_ini)

RISE2 = b'[RISE OF NATIONS]\r\nWindowed Width=3840\r\nFullscreen=2\r\nSound Enabled=1\r\n'
AUTO = b'[CONTROL]\r\nUSEAUTOSTART=0\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\nSEED=0\r\n[OPTIONS]\r\nx=1\r\n'


class IniTest(unittest.TestCase):
    def test_set_existing_keeps_bytes(self):
        out = set_ini(RISE2, 'RISE OF NATIONS', 'fullscreen', '0')
        self.assertEqual(out, RISE2.replace(b'Fullscreen=2', b'Fullscreen=0'))

    def test_add_missing_key_with_crlf(self):
        out = set_ini(RISE2, 'RISE OF NATIONS', 'SkipIntroMovies', '1')
        self.assertIn(b'Sound Enabled=1\r\nSkipIntroMovies=1\r\n', out)
        self.assertNotIn(b'\n\n', out.replace(b'\r\n', b'\n').replace(b'\n', b'\n'))

    def test_add_missing_section(self):
        out = set_ini(RISE2, 'OTHER', 'K', 'V')
        self.assertTrue(out.endswith(b'[OTHER]\r\nK=V\r\n'))

    def test_autostart(self):
        out = autostart(AUTO, {'SEED': '42', 'numberofplayers': '1'})
        self.assertEqual(get_ini(out, 'CONTROL', 'USEAUTOSTART'), '1')
        self.assertEqual(get_ini(out, 'DEFAULT', 'SEED'), '42')
        self.assertEqual(get_ini(out, 'DEFAULT', 'numberofplayers'), '1')
        self.assertEqual(get_ini(out, 'OPTIONS', 'x'), '1')


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.folder, self.marker, self.store = t / 'user', t / 'restore.json', t / 'backup'
        self.folder.mkdir()
        (self.folder / 'rise2.ini').write_bytes(RISE2)

    def tearDown(self):
        self.tmp.cleanup()

    def test_restore_byte_identical(self):
        b = Backup(self.folder, self.marker, self.store)
        b.save(['rise2.ini', 'autostart.ini'])
        b.write('rise2.ini', b'changed')
        b.write('autostart.ini', b'new file')
        done = b.restore()
        self.assertEqual((self.folder / 'rise2.ini').read_bytes(), RISE2)
        self.assertFalse((self.folder / 'autostart.ini').exists())
        self.assertFalse(self.marker.exists())
        self.assertEqual(len(done), 2)

    def test_keys_put_back_and_the_rest_kept(self):
        # You play: only the start's own keys go back; what the game or the person wrote meanwhile stays
        rise = b'[RISE OF NATIONS]\r\nAllowLogs=0\r\nSomething=else\r\n'
        (self.folder / 'rise.ini').write_bytes(rise)
        b = Backup(self.folder, self.marker, self.store)
        b.save([], keys={'rise.ini': ('RISE OF NATIONS', ['AllowLogs', 'RecordGameDirectory'])})
        data = set_ini(set_ini(rise, 'RISE OF NATIONS', 'AllowLogs', '1'), 'RISE OF NATIONS',
                       'RecordGameDirectory', 'C:\\run\\recording')
        b.write('rise.ini', data + b'Volume=3\r\n')           # the game adds a key of its own
        done = b.restore()
        after = (self.folder / 'rise.ini').read_bytes()
        self.assertEqual(after, rise + b'Volume=3\r\n')
        self.assertEqual(done, ['rise.ini (AllowLogs, RecordGameDirectory put back)'])

    def test_keys_of_a_file_that_was_not_there(self):
        b = Backup(self.folder, self.marker, self.store)
        b.save([], keys={'rise.ini': ('RISE OF NATIONS', ['AllowLogs'])})
        b.write('rise.ini', b'[RISE OF NATIONS]\r\nAllowLogs=1\r\n')
        self.assertEqual(Backup.recover(self.marker), ['rise.ini (removed)'])   # crash path: the marker alone
        self.assertFalse((self.folder / 'rise.ini').exists())
        b = Backup(self.folder, self.marker, self.store)
        b.save([], keys={'rise.ini': ('RISE OF NATIONS', ['AllowLogs'])})
        b.write('rise.ini', b'[RISE OF NATIONS]\r\nAllowLogs=1\r\nVolume=3\r\n')
        b.restore()
        self.assertEqual((self.folder / 'rise.ini').read_bytes(), b'[RISE OF NATIONS]\r\nVolume=3\r\n')

    def test_del_ini_and_ini_value(self):
        self.assertEqual(del_ini(RISE2, 'rise of nations', 'FULLSCREEN'), RISE2.replace(b'Fullscreen=2\r\n', b''))
        self.assertEqual(del_ini(RISE2, 'OTHER', 'Fullscreen'), RISE2)
        self.assertTrue(ini_has_keys(RISE2))
        self.assertFalse(ini_has_keys(b'[RISE OF NATIONS]\r\n\r\n'))
        self.assertEqual(ini_value('C:\\Users\\A\\run'), 'C:\\Users\\A\\run')
        with self.assertRaises(UnicodeEncodeError):
            ini_value('C:\\Users\\\U0001F600')                   # no code page has bytes for it

    def test_recover_after_crash(self):
        Backup(self.folder, self.marker, self.store).save(['rise2.ini'])
        (self.folder / 'rise2.ini').write_bytes(b'half-written run')
        # a new daemon process finds the marker
        self.assertEqual(Backup.recover(self.marker), ['rise2.ini'])
        self.assertEqual((self.folder / 'rise2.ini').read_bytes(), RISE2)
        self.assertEqual(Backup.recover(self.marker), [])

    def test_restore_only_own_run(self):
        a = Backup(self.folder, self.marker, self.store)
        a.save(['rise2.ini'], run='run-A')
        (self.folder / 'rise2.ini').write_bytes(b'run A settings')
        old = Backup(self.folder, self.marker, self.store)
        old.run = 'run-OLD'                                   # a late finalize of an earlier run
        self.assertEqual(old.restore(), [])
        self.assertTrue(self.marker.exists())
        self.assertEqual(a.restore(), ['rise2.ini'])
        self.assertEqual((self.folder / 'rise2.ini').read_bytes(), RISE2)

    def test_no_restore_under_a_running_game(self):
        b = Backup(self.folder, self.marker, self.store)
        b.save(['rise2.ini'], run='run-A')
        b.set_pid(4242)
        (self.folder / 'rise2.ini').write_bytes(b'test settings')
        with self.assertRaises(RuntimeError) as cm:
            Backup.recover(self.marker, is_running=lambda pid: pid == 4242)
        self.assertIn('pid 4242', str(cm.exception))
        self.assertTrue(self.marker.exists())
        self.assertEqual(Backup.recover(self.marker, is_running=lambda pid: False), ['rise2.ini'])
        self.assertEqual((self.folder / 'rise2.ini').read_bytes(), RISE2)

    def test_refuses_second_save(self):
        b = Backup(self.folder, self.marker, self.store)
        b.save(['rise2.ini'])
        with self.assertRaises(RuntimeError):
            b.save(['rise2.ini'])

    def test_listing_diff(self):
        a = listing(self.folder)
        (self.folder / 'new.txt').write_text('x')
        (self.folder / 'rise2.ini').write_bytes(b'other')
        added, changed, removed = diff(a, listing(self.folder))
        self.assertEqual((added, changed, removed), (['new.txt'], ['rise2.ini'], []))

    def test_run_dir_numbering(self):
        d = datetime.date(2026, 11, 24)
        a = new_run_dir(self.folder / 'runs', d)
        b = new_run_dir(self.folder / 'runs', d)
        self.assertEqual((a.name, b.name), ('2026-11-24-001', '2026-11-24-002'))


if __name__ == '__main__':
    unittest.main()
