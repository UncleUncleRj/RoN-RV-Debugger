"""Frida's two hook forms (docs/developers.md "Hooks inside a function"): the {onEnter, onLeave} form overwrites [esp]
with its on-leave trampoline, so it goes only on a function's first byte; anywhere else the probe form (a plain
function). The record hook at Game::run+0x1AA had the {onEnter} form and overwrote Game::run_solo's Game *: a
Conquer the World campaign crashed at its second battle (2026-12-09)."""
import re
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP  # noqa: E402
from daemon import Daemon  # noqa: E402
import events  # noqa: E402
import game  # noqa: E402
from symbols import Symbols  # noqa: E402

S = Symbols.load(MAP)
AGENT = (Path(__file__).resolve().parents[1] / 'agent.js').read_text(encoding='utf-8')


class HookFormsTest(unittest.TestCase):
    def test_fixed_hooks_on_function_starts(self):
        # every fixed address agent.js hooks with the {onEnter, onLeave} form is a function's first byte
        fixed = dict(events.FNS)
        fixed.update(process=game.YOU_PROCESS, report=game.YOU_REPORT, profileSave=game.YOU_PROFILE_SAVE)
        inside = {k: S.name_at(va) for k, va in fixed.items() if not S.is_func_start(va)}
        self.assertEqual(inside, {})

    def test_record_hook_is_a_probe(self):
        # the record test is an instruction inside Game::run: agent.js attaches it with a plain function
        self.assertEqual(S.name_at(game.YOU_RECORD_TEST), 'Game::run+0x1AA')
        self.assertFalse(S.is_func_start(game.YOU_RECORD_TEST))
        self.assertRegex(AGENT, r'Interceptor\.attach\(va\(c\.recordTest\), function \(\) \{')
        self.assertNotRegex(AGENT, r'Interceptor\.attach\(va\(c\.recordTest\), \{')

    def test_trace_inside_a_function_is_a_probe(self):
        d = types.SimpleNamespace(sym=S)
        self.assertNotIn('probe', Daemon._inside_fn(d, 0x591EF0, {}))               # Game::do_frame
        self.assertTrue(Daemon._inside_fn(d, 0x591EF4, {})['probe'])                # Game::do_frame+0x4
        self.assertTrue(Daemon._inside_fn(d, 0x591EF4, {'count': True})['probe'])   # count takes it too
        with self.assertRaisesRegex(ValueError, r'Game::do_frame\+0x4'):
            Daemon._inside_fn(d, 0x591EF4, {}, ret=True)                            # no return value there
        # agent.js hook(): a probe attaches the plain function, the rest the object form
        self.assertIn('probe ? Interceptor.attach(target, enter)', AGENT)
        self.assertTrue(re.search(r'const wantRet = !!spec\.ret && !probe;', AGENT))


if __name__ == '__main__':
    unittest.main()
