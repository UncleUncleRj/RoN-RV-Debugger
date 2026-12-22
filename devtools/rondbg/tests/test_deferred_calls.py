"""The deferred calls (hooks/deferred-calls.js, hooks/campaign.js) call the game as a click would: every game function
they run is made by gameFn, with exceptions 'propagate'. With Frida's default ('steal') the C++ exceptions the game
throws and catches itself (Compiler::compile behind a diplomacy offer's script) ended campaign ally / peace and the
end window's QUIT_CTW press with "the game raised an exception inside the ctw_click"."""
import re
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import game  # noqa: E402

PARTS = ('deferred-calls', 'campaign')


def part(name):
    return (game.AGENT_DIR / (name + '.js')).read_text(encoding='utf-8')


def function_body(text, name):
    """The text of `function name(...) { ... }`, braces matched."""
    m = re.search(r'^function ' + re.escape(name) + r'\(', text, re.M)
    if not m:
        return None
    i = text.index('{', m.end())
    depth = 0
    for j in range(i, len(text)):
        depth += {'{': 1, '}': -1}.get(text[j], 0)
        if depth == 0:
            return text[m.start():j + 1]
    return None


class DeferredCallsTest(unittest.TestCase):
    def test_game_fn_propagates_exceptions(self):
        body = function_body(part('deferred-calls'), 'gameFn')
        self.assertIsNotNone(body, 'gameFn is gone from deferred-calls.js')
        self.assertRegex(body, r"exceptions:\s*'propagate'")
        self.assertRegex(body, r"abi:\s*abi \|\| 'thiscall'")

    def test_thiscalls_go_through_game_fn(self):
        # a thiscall NativeFunction outside gameFn would steal the game's own exceptions again
        for name in PARTS:
            text = part(name)
            game_fn = function_body(text, 'gameFn') or ''
            rest = text.replace(game_fn, '')
            with self.subTest(part=name):
                hits = [ln.strip() for ln in rest.splitlines()
                        if 'new NativeFunction(' in ln and "'thiscall'" in ln]
                self.assertEqual(hits, [])

    def test_press_and_campaign_calls_use_game_fn(self):
        self.assertIn('gameFn(fn,', function_body(part('deferred-calls'), 'pressRun'))
        self.assertIn('gameFn(va(v)', function_body(part('campaign'), 'cwFn'))

    def test_joined_script_has_one_game_fn(self):
        self.assertEqual(len(re.findall(r'^function gameFn\(', game.AGENT_SRC, re.M)), 1)


if __name__ == '__main__':
    unittest.main()
