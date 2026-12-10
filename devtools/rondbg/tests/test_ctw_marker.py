"""ctw.clear_start_marker: the plugin loader's safe-start marker after a Conquer the World start, which never draws
the main menu (docs/open-items.md)."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import ctw  # noqa: E402


class ClearStartMarkerTest(unittest.TestCase):
    def setUp(self):
        self.game = Path(tempfile.mkdtemp(prefix='ctw-marker-'))
        self.addCleanup(shutil.rmtree, self.game, True)

    def marker(self, text):
        (self.game / 'plugins').mkdir(exist_ok=True)
        m = self.game / 'plugins' / '.start-marker'
        m.write_bytes(text)
        return m

    def test_a_start_that_loaded_every_plugin_has_its_marker_deleted(self):
        m = self.marker(b'loaded\r\n')
        self.assertTrue(ctw.clear_start_marker(self.game))
        self.assertFalse(m.exists())

    def test_a_start_still_loading_keeps_its_marker(self):
        for text in (b'starting\r\n', b'loading RON Revived\r\n', b''):
            m = self.marker(text)
            self.assertFalse(ctw.clear_start_marker(self.game), text)
            self.assertTrue(m.exists(), text)

    def test_no_marker_or_no_plugins_folder(self):
        self.assertFalse(ctw.clear_start_marker(self.game))
        (self.game / 'plugins').mkdir()
        self.assertFalse(ctw.clear_start_marker(self.game))


if __name__ == '__main__':
    unittest.main()
