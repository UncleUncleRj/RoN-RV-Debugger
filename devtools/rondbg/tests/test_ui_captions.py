"""The app's toolbar names what Play and Matrix Vision make together in the engine's own words:
ui/js/viewer-app/switches.js CAPTIONS is rules.CAPTIONS, word for word, and both UIs offer the three Play
positions."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from rules import CAPTIONS, PLAY_MODES  # noqa: E402

APP = Path(__file__).resolve().parents[3]          # RoN-RV-Debugger (the engine's tests sit in devtools/rondbg)
SWITCHES_JS = APP / 'ui' / 'js' / 'viewer-app' / 'switches.js'
VIEWER_JS = Path(__file__).resolve().parents[1] / 'viewer' / 'markup.js'


@unittest.skipUnless(SWITCHES_JS.is_file(), 'the app UI is not beside this engine (an installed engine)')
class CaptionsTest(unittest.TestCase):
    def test_switches_js_captions_are_the_rules(self):
        text = SWITCHES_JS.read_text(encoding='utf-8')
        block = re.search(r'const CAPTIONS = \{(.*?)\};', text, re.S)
        self.assertIsNotNone(block, 'switches.js has no CAPTIONS table')
        js = dict(re.findall(r"'(\w+-\w+)': '([^']*)'", block.group(1)))
        self.assertEqual(js, {'%s-%s' % k: v for k, v in CAPTIONS.items()})

    def test_both_uis_offer_the_three_positions(self):
        for path in (APP / 'ui' / 'index.html', VIEWER_JS):
            modes = re.findall(r'<button[^>]*\bdata-mode="(\w+)"', path.read_text(encoding='utf-8'))
            self.assertEqual([m for m in modes if m in PLAY_MODES], list(PLAY_MODES), path.name)


if __name__ == '__main__':
    unittest.main()
