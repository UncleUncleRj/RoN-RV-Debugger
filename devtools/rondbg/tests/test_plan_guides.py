"""The guides of the playing agent (agent/) against the engine: every example `plan` call, order and rule in them goes
through the real op `plan`, and every function, argument and wake text they name exists."""
import json
import re
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import test_planops  # first: it sets the path and the tests' own state
import codeapi
import guides as guide_files
import mcp_tools
import planops
import test_mcp
import test_plansoak_all
from ordertables import VERBS_ALL
from planwords import SITE_VERBS, read_entry, verb_of
from test_plan import house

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


def calls():
    """(where, space, function, its {...} or '') of each API function a guide names."""
    for name, text in guides():
        for m in FUNCTION.finditer(text):
            source = braces(text, m.end()) if text[m.end():m.end() + 1] == '{' else ''
            yield '%s: %s%s' % (name, m.group(), source), *m.groups(), source


@unittest.skipUnless(PLAYER.is_file(), 'the agent folder is not in this checkout')
class GuideExamplesTest(test_planops.Case):
    pack = RULES

    def setUp(self):
        """The messages and the play check the examples answer are there, and their lessons go into a copy."""
        super().setUp()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copy(AGENT / 'ronplay.md', folder)
        self.patch(guide_files, 'folder', lambda cwd=None: folder)
        self.d._play_check_answer = lambda: '1:00'
        for n in range(1, 21):
            self.d.inbox.post('message %d' % n)
        self.d.inbox.take()

    def test_the_guides_have_examples(self):
        found = [args for _where, args in examples()]
        for key in ('handshake', 'rules', 'orders', 'drop', 'undo', 'hold', 'resync', 'now'):
            self.assertTrue(any(key in args for args in found), key)
        for key in ('reply', 'check', 'lesson', 'notes'):
            self.assertTrue(any(key in args for args in found), key)

    @staticmethod
    def sites(args):
        """The building sites that an example's pauses and cancels name."""
        return [house(o['target'], built=False) for o in args.get('orders', ()) if o.get('verb') in SITE_VERBS]

    def test_every_example_goes_in(self):
        for where, args in examples():
            with self.subTest(where):
                self.d._plan = None
                self.d._plan_call = self.got = None
                self.view = replace(self.view, buildings=[house(2000), *self.sites(args)])
                if 'handshake' not in args:
                    self.shake(orders=[{'verb': 'halt', 'ids': [1]}] * 7)       # a number to drop
                    args = dict(args, now=True)                                 # the answer at once
                with mock.patch.object(planops, 'SLEEP_S', 0.0):            # an answer comes in one slice
                    lines = self.plan(**args)
                self.assertNotEqual(lines, 'pending')
                self.assertEqual([ln for ln in lines if 'not kept' in ln], [])
                self.assertEqual([ln for ln in lines if ln.startswith(('refused', 'NO HANDSHAKE', 'HANDSHAKE: no'))], [])

    def test_the_opening_of_the_soak_is_the_guides(self):
        first = next(args for where, args in examples() if where.startswith('.claude/agents/ron-player.md') and
                     'handshake' in args)
        self.assertEqual((test_plansoak_all.START, test_plansoak_all.FIRST), (first['rules'], first['orders']))

    def test_the_orders_have_the_fields_their_verb_needs(self):
        shown = test_mcp.PlanToolTest().shown()         # checked against the engine there
        for where, args in examples():
            for order in args.get('orders', ()):
                read, _after, _within, why = read_entry(order)
                self.assertEqual(why, '', where)
                if order.get('army') or verb_of(read) not in shown:
                    continue
                fields = frozenset(read) - {'verb', 'ids', 'take', 'queue'}
                if read.get('type') == 'Small City' and fields == {'type'}:      # the one type that needs no place
                    continue
                self.assertIn(fields, shown[verb_of(read)], where)


@unittest.skipUnless(PLAYER.is_file(), 'the agent folder is not in this checkout')
class GuideWordsTest(unittest.TestCase):
    def test_functions_and_their_arguments_exist(self):
        tools = {t['name']: t['inputSchema'].get('properties', {}) for t in mcp_tools.TOOLS}
        for where, space, function, source in calls():
            self.assertIn(function, codeapi.NAMESPACES[space], where)
            bare = re.sub(STRING, '""', source)
            named = set(re.findall(r'[{,]\s*([a-z_]\w*)\s*(?=[:,}])', bare))
            if '...' not in bare:
                self.assertEqual(sorted(named - set(tools[function])), [], where)

    def test_the_words_a_call_chooses_from_exist(self):
        """verb, order and every other argument with a fixed list: "atack" and "halp" are no such words."""
        tools = {t['name']: t['inputSchema'].get('properties', {}) for t in mcp_tools.TOOLS}
        found = set()
        for where, _space, function, source in calls():
            for key, words in re.findall(r'\b([a-z_]+): ((?:"[^"]*"\|?)+)', source):       # "help"|"refuse"
                known = tools[function].get(key, {}).get('enum')
                for word in re.findall(r'"([^"]*)"', words) if known else ():
                    self.assertIn(word, known, where)
                    if (function, key) == ('order', 'verb'):
                        self.assertIn(word, VERBS_ALL, where)
                    found.add((function, key))
        self.assertLessEqual({('order', 'verb'), ('diplomacy', 'verb')}, found)
        verbs = {v for t in tools.values() for v in t.get('verb', {}).get('enum', ())}
        for name, text in guides():                     # the skills write calls as order(verb="move", ...)
            for word in re.findall(r'\bverb="([^"]*)"', text):
                self.assertIn(word, verbs, name)

    def test_what_the_player_looks_for_is_what_the_engine_says(self):
        engine = '\n'.join(p.read_text(encoding='utf-8') for p in ENGINE.glob('*.py'))
        player = PLAYER.read_text(encoding='utf-8')
        for words in (', early: ', ' failed: ', ' stuck: ', 'idle Citizens', 'nothing new', 'no report yet', 'NO HANDSHAKE',
                      'OUT OF SYNC', 'FULL REPORT', 'HANDSHAKE ENDED', 'under attack', 'an enemy army near ',
                      ' was lost', ': you may found one more city', 'a government can be chosen: ', ' Age reached',
                      'the order list is empty', 'a window waits for an answer', 'PLAY CHECK', 'replaced by ',
                      ' switched off: ', 'the match is decided', 'the match is over', 'the game ended',
                      'a new match started', 'the engine started again', 'no finished ', 'no building offers ',
                      'no group named ',
                      'THE USER PRESSED HOLD', 'THE USER RESTARTED', 'THE USER ENDED THE GAME', 'ALLY REQUEST',
                      'GAME NOTICE', 'SEVERE PROBLEM', 'the game does not answer the engine',
                      'HANDOVER: your context is'):
            self.assertIn(words, player)
            self.assertIn(words.strip(), engine)
        self.assertIn('\n## Handover\n', player)        # the engine's HANDOVER line names it


if __name__ == '__main__':
    unittest.main()
