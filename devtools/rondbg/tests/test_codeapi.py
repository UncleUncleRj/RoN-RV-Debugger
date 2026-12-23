import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codeapi  # noqa: E402
import codedeps  # noqa: E402
import mcp_tools  # noqa: E402


class CodeApiTest(unittest.TestCase):
    def test_every_tool_in_one_namespace(self):
        named = [n for names in codeapi.NAMESPACES.values() for n in names]
        named += list(codeapi.VISIBLE + codeapi.DROPPED + codeapi.CODE_TOOLS)
        self.assertEqual(len(named), len(set(named)))
        self.assertEqual(set(named), set(mcp_tools.BY_NAME))

    def test_the_roster_is_a_units_function(self):
        self.assertEqual(codeapi.function_of('roster'), 'units.roster')
        d = codeapi.declarations()
        for part in ('function roster(args?: {', 'city?: string;', 'job?: string;', 'id?: number;', 'max?: number;'):
            self.assertIn(part, d)

    def test_plan_in_code_mode(self):
        self.assertEqual(codeapi.function_of('plan'), 'order.plan')
        d = codeapi.declarations()
        for part in ('function plan(args?: {', 'rules?: Record<string, unknown>[];', 'drop?: unknown[];',
                     'first?: number[];', 'handshake?: Record<string, unknown>;'):
            self.assertIn(part, d)
        self.assertIn('order.plan', codeapi.PREAMBLE)
        self.assertIn('plan: (a) => __call("order.plan", a)', codeapi.prelude_js())

    def test_declaration_of_click(self):
        d = codeapi.declarations()
        self.assertIn('function click(args: {', d)
        self.assertIn('x: number;', d)
        self.assertIn('button?: "left" | "right";', d)

    def test_declaration_of_status_like_noargs(self):
        self.assertIn('function hooks(args?: {}): Promise<any>;', codeapi.declarations())

    def test_reference_cheaper_than_tool_list(self):
        self.assertLess(len(codeapi.reference()), len(json.dumps(mcp_tools.listing())) // 2)

    def test_reference_states_the_sandbox_rules(self):
        ref = codeapi.reference()
        for phrase in ('strict mode', '`eval`', 'Function constructors', 'sleep(ms)', 'setTimeout',
                       'becomes null', 'declare function sleep(ms: number): Promise<void>;'):
            self.assertIn(phrase, ref)

    def test_help_line_runs_past_eg(self):
        self.assertIn('/** Read a state path by rise.pdb names, e.g. "game.frame",', codeapi.declarations())

    def test_round_trip_names(self):
        for names in codeapi.NAMESPACES.values():
            for t in names:
                self.assertEqual(codeapi.tool_of(codeapi.function_of(t)), t)
        self.assertEqual(codeapi.function_of('start'), 'game.start')
        self.assertIsNone(codeapi.tool_of('game.nope'))
        self.assertIsNone(codeapi.tool_of('look'))

    @unittest.skipUnless(codedeps.status()[0], codedeps.status()[1])
    def test_reference_transpiles(self):
        ctx = codedeps.mini_racer().MiniRacer()
        ctx.eval('var module = {exports: {}}, exports = module.exports;')
        ctx.eval(codedeps.typescript_js().read_text(encoding='utf-8'))
        ctx.eval('var ts = module.exports;')
        src = codeapi.declarations() + '\n' + codeapi.prelude_js()
        out = ctx.eval('(function(s){var r = ts.transpileModule(s, {reportDiagnostics: true, '
                       'compilerOptions: {target: ts.ScriptTarget.ES2022}}); '
                       'return JSON.stringify(r.diagnostics.map(function(d){'
                       'return ts.flattenDiagnosticMessageText(d.messageText, " ");}));})(%s)' % json.dumps(src))
        self.assertEqual(json.loads(out), [])


if __name__ == '__main__':
    unittest.main()
