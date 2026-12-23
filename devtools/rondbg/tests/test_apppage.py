"""The viewer page in a browser: what apppage.py serves of ui/, and hostroutes.py's answers without the app's host."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import appmode  # noqa: E402
import apppage  # noqa: E402
import common  # noqa: E402
import hostroutes  # noqa: E402


class PageFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ui = self.root / 'ui'
        (self.ui / 'js').mkdir(parents=True)
        (self.root / 'secret.js').write_text('no', encoding='utf-8')
        (self.ui / 'js' / 'a.js').write_text('a', encoding='utf-8')
        (self.ui / 'js' / 'a.py').write_text('a', encoding='utf-8')
        (self.ui / '.hidden.js').write_text('a', encoding='utf-8')
        (self.ui / 'index.html').write_text('<meta name="rvdbg-mode" content="window">', encoding='utf-8')
        patch = mock.patch.object(apppage, 'UI_DIR', self.ui)
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_files_of_the_page(self):
        self.assertEqual(apppage.find('/js/a.js'), self.ui / 'js' / 'a.js')
        self.assertEqual(apppage.find('/'), self.ui / 'index.html')
        for path in ('/js', '/js/', '/js/a.py', '/js/none.js', '/.hidden.js', '/../secret.js', '/js/../../secret.js',
                     '/..%2Fsecret.js', '/js\\a.js', '/C:/secret.js', '//secret.js/a.js'):
            with self.subTest(path=path):
                self.assertIsNone(apppage.find(path))

    def test_index_names_the_mode(self):
        self.assertEqual(apppage.read(apppage.find('/')),
                         ('text/html; charset=utf-8', b'<meta name="rvdbg-mode" content="standalone">'))

    def test_version_follows_the_files(self):
        before = apppage.version()
        self.assertEqual(apppage.version(), before)
        (self.ui / 'js' / 'a.js').write_text('longer', encoding='utf-8')
        self.assertNotEqual(apppage.version(), before)          # an open tab reloads
        with mock.patch.object(appmode, 'APP', True):
            self.assertIsNone(apppage.version())

    def test_every_file_of_the_real_page_has_a_type(self):
        real = Path(apppage.__file__).resolve().parents[2] / 'ui'
        if not real.is_dir():
            self.skipTest('the app UI is not beside this engine (an installed engine)')
        for file in real.rglob('*'):
            if file.is_file() and 'vendor' not in file.parts:
                self.assertIn(file.suffix, apppage.TYPES, file)


class HostRoutesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name).resolve() / 'runs'
        self.incident = self.runs / '001' / 'incidents' / 'one'
        self.incident.mkdir(parents=True)
        for patch in (mock.patch.object(common, 'runs_root', lambda: self.runs),
                      mock.patch.object(appmode, 'STATE', Path(tmp.name)),
                      mock.patch.object(os, 'startfile', create=True)):
            self.opened = patch.start()
            self.addCleanup(patch.stop)

    def open(self, **body):
        return hostroutes.write('POST', '/host/open', body)[0]

    def test_opens_only_its_own_folders(self):
        for body, folder in (({'what': 'run', 'path': str(self.runs / '001')}, self.runs / '001'),
                             ({'what': 'incident', 'path': str(self.incident)}, self.incident),
                             ({'what': 'runs'}, self.runs), ({'what': 'logs'}, appmode.STATE)):
            with self.subTest(body=body):
                self.assertEqual(self.open(**body), 200)
                self.opened.assert_called_with(folder)
        self.opened.reset_mock()
        for body in ({'what': 'run', 'path': str(self.runs)}, {'what': 'run', 'path': 'C:\\Windows'}, {'what': 'run'},
                     {'what': 'run', 'path': str(self.runs / '002')}, {'what': 'run', 'path': '001'},
                     {'what': 'run', 'path': str(self.runs / 'x' / '..' / '001')},
                     {'what': 'incident', 'path': str(self.runs / '001')}, {'what': 'incident'},
                     {'what': 'incident', 'path': 'C:\\Windows\\incidents\\one'}, {'what': 'workspace'}, {}):
            with self.subTest(body=body):
                self.assertEqual(self.open(**body), 400)
        self.opened.assert_not_called()

    def test_prefs_are_kept_and_a_broken_file_is_none(self):
        self.assertEqual(hostroutes.get('/host/prefs'), (200, {}))
        self.assertEqual(hostroutes.write('PUT', '/host/prefs', {'whoPlays': 'you'})[0], 200)
        self.assertEqual(hostroutes.get('/host/prefs'), (200, {'whoPlays': 'you'}))
        self.assertEqual(hostroutes.write('PUT', '/host/prefs', None)[0], 400)
        appmode.state_path(hostroutes.PREFS_FILE).write_text('{"a"', encoding='utf-8')
        self.assertEqual(hostroutes.get('/host/prefs'), (200, {}))

    def test_the_programs_routes_are_not_here(self):
        self.assertEqual(hostroutes.get('/host/setup')[0], 404)
        self.assertEqual(hostroutes.write('POST', '/host/agent/start', {})[0], 404)


if __name__ == '__main__':
    unittest.main()
