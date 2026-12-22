"""The status counts of battle frames (hooks/headless.js): a shown frame counts in shownScenes when a scene was
rendered since the flip before it, so it never outnumbers drawn. Runs the hooks' own counting under node."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402

NODE = shutil.which('node')


def counted(steps):
    """The counts after the steps: 'scene' is a scene render, 'flip' a shown frame, 'hidden' a flip not shown."""
    src = game.AGENT_SRC
    block = src[src.index('const hl = {'):src.index('const U = {};')]
    js = block + 'for (const s of %s) { if (s === "scene") countScene(); else countFlip(s === "flip"); }\n' % (
        json.dumps(steps))
    js += 'console.log(JSON.stringify([hl.drawn, hl.shownScenes, hl.flips, hl.presented]));'
    out = subprocess.run([NODE, '-e', js], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, 'Node is not on PATH')
class ShownScenesTest(unittest.TestCase):
    def test_menu_flips_are_not_battle_frames(self):
        self.assertEqual(counted(['flip'] * 3), [0, 0, 3, 3])

    def test_a_flip_after_a_scene_counts_once(self):
        self.assertEqual(counted(['flip', 'scene', 'flip', 'flip', 'scene', 'flip']), [2, 2, 4, 4])

    def test_two_scenes_before_one_flip_are_one_shown_frame(self):
        self.assertEqual(counted(['scene', 'scene', 'flip']), [2, 1, 1, 1])

    def test_a_flip_that_is_not_shown_uses_up_the_scene(self):
        self.assertEqual(counted(['scene', 'hidden', 'flip']), [1, 0, 2, 1])

    def test_the_hooks_count_through_these(self):
        self.assertIn('onEnter() { countScene();', game.AGENT_SRC)
        self.assertIn('countFlip(', game.AGENT_SRC.split('keep.push(Interceptor.attach(b.add(o.flip)')[1][:300])
        self.assertIn('shownScenes: hl.shownScenes', game.AGENT_SRC)


if __name__ == '__main__':
    unittest.main()
