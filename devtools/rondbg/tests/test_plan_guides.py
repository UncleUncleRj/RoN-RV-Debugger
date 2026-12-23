"""The guides of the playing agent (agent/) against the engine: every example `plan` call, order and rule in them goes
through the real op `plan`, and every function, argument and wake text they name exists.

An example with a rule this engine does not have is skipped with that reason.
"""
import json
import re
import unittest
from pathlib import Path

import test_planops  # first: it sets the path and the tests' own state
import codeapi
import mcp_tools
import planops
import test_mcp
from planwords import read_entry, verb_of

HERE = Path(__file__).resolve()
ENGINE = HERE.parents[1]
AGENT = HERE.parents[3] / 'agent'
PLAYER = AGENT / '.claude' / 'agents' / 'ron-player.md'
RULES = planops.plan_rules()            # the real ones: the case below puts its own in their place

STRING = r'"(?:\\.|[^"\\])*"'
CALL = re.compile(r'\b(?:order\.)?plan\((?=\{)')
SNIPPET = re.compile(r'(?<!\()\{(?=(?:verb|rule|army): )')
FUNCTION = re.compile(r'\b(%s)\.([a-z_]+)\(' % '|'.join(codeapi.NAMESPACES))


def braces(text, start):
    """The {...} that starts at text[start], strings in it skipped."""
    depth = 0
    for m in re.finditer(STRING + r'|[{}]', text[start:]):
        depth += {'{': 1, '}': -1}.get(m.group(), 0)
        if not depth:
            return text[start:start + m.end()]
    raise AssertionError('no end: ' + text[start:start + 80])


def value(source):
    """A TypeScript object literal of plain values as Python."""
    return json.loads(re.sub(r'(%s)|([A-Za-z_]\w*)(?=\s*:)' % STRING,
                             lambda m: m.group(1) or '"%s"' % m.group(2), source))


def guides():
    return [(p.relative_to(AGENT).as_posix(), p.read_text(encoding='utf-8')) for p in sorted(AGENT.rglob('*.md'))]


def examples():
    """(where, the arguments of a plan call) of each example: a whole call, or an order or a rule on its own."""
    for name, text in guides():
        spans = []
        for m in CALL.finditer(text):
            source = braces(text, m.end())
            spans.append((m.end(), m.end() + len(source)))
            yield '%s: plan(%s)' % (name, source), value(source)
        for m in SNIPPET.finditer(text):
            if any(a <= m.start() < b for a, b in spans):
                continue
            source = braces(text, m.start())
            entry = value(source)
            yield '%s: %s' % (name, source), {'rules' if 'rule' in entry else 'orders': [entry]}


def missing(rules):
    """The rules this engine does not have yet."""
    try:
        import plancustom
        own = {plancustom.KIND}
    except ImportError:
        own = set()
    return sorted({r['rule'] for r in rules} - set(RULES) - own - {'budget'})


@unittest.skipUnless(PLAYER.is_file(), 'the agent folder is not in this checkout')
class GuideExamplesTest(test_planops.Case):
    pack = RULES

    def test_the_guides_have_examples(self):
        found = [args for _where, args in examples()]
        for key in ('handshake', 'rules', 'orders', 'drop', 'undo', 'hold', 'resync', 'now'):
            self.assertTrue(any(key in args for args in found), key)

    def test_every_example_goes_in(self):
        for where, args in examples():
            with self.subTest(where):
                lacks = missing(args.get('rules', ()))
                if lacks:
                    self.skipTest('no such rule yet: ' + ', '.join(lacks))
                self.d._plan = None
                self.d._plan_call = self.got = None
                if 'handshake' not in args:
                    self.shake(orders=[{'verb': 'halt', 'ids': [1]}] * 7)       # a number to drop
                    args = dict(args, now=True)                                 # the answer at once
                lines = self.plan(**args)
                self.assertNotEqual(lines, 'pending')
                self.assertEqual([ln for ln in lines if ln.startswith(('refused', 'NO HANDSHAKE', 'HANDSHAKE: no'))], [])

    def test_the_orders_have_the_fields_their_verb_needs(self):
        shown = test_mcp.PlanToolTest().shown()         # checked against the engine there
        for where, args in examples():
            for order in args.get('orders', ()):
                read, _after, _within, why = read_entry(order)
                self.assertEqual(why, '', where)
                if order.get('army') or verb_of(read) not in shown:
                    continue
                fields = frozenset(read) - {'verb', 'ids', 'take', 'queue'}
                self.assertIn(fields, shown[verb_of(read)], where)


@unittest.skipUnless(PLAYER.is_file(), 'the agent folder is not in this checkout')
class GuideWordsTest(unittest.TestCase):
    def test_functions_and_their_arguments_exist(self):
        tools = {t['name']: t['inputSchema'].get('properties', {}) for t in mcp_tools.TOOLS}
        for name, text in guides():
            for m in FUNCTION.finditer(text):
                space, function = m.groups()
                self.assertIn(function, codeapi.NAMESPACES[space], '%s: %s' % (name, m.group()))
                if text[m.end():m.end() + 1] != '{':
                    continue
                source = re.sub(STRING, '""', braces(text, m.end()))
                named = set(re.findall(r'[{,]\s*([a-z_]\w*)\s*(?=[:,}])', source))
                if '...' not in source:
                    self.assertEqual(sorted(named - set(tools[function])), [], '%s: %s%s' % (name, m.group(), source))

    def test_what_the_player_looks_for_is_what_the_engine_says(self):
        engine = '\n'.join(p.read_text(encoding='utf-8') for p in ENGINE.glob('*.py'))
        player = PLAYER.read_text(encoding='utf-8')
        for words in (', early: ', ' failed: ', ' stuck: ', 'idle:', 'nothing queued:', 'nothing new', 'no report yet',
                      'OUT OF SYNC', 'FULL REPORT', 'HANDSHAKE ENDED', 'under attack', 'an enemy army near ',
                      ' was lost', ': you may found one more city', 'a government can be chosen: ', ' Age reached',
                      'the order list is empty', 'a window waits for an answer', 'PLAY CHECK', 'a message for you',
                      'THE USER PRESSED HOLD', 'THE USER RESTARTED', 'THE USER ENDED THE GAME', 'ALLY REQUEST',
                      'GAME NOTICE', 'SEVERE PROBLEM', 'the game does not answer the engine',
                      'HANDOVER: your context is'):
            self.assertIn(words, player)
            self.assertIn(words.strip(), engine)
        self.assertIn('\n## Handover\n', player)        # the engine's HANDOVER line names it


if __name__ == '__main__':
    unittest.main()
