"""The strategy handbook (agent/strategy.md) as the agent reads it: one section at a time, by Grep."""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / 'agent'
PLAYER = AGENT / '.claude' / 'agents' / 'ron-player.md'
MOD_NATIONS = ('Romania',)              # as the mod's tribes file names it
SECTION_MAX = 1_800                     # characters: what one look-up costs


def text(path):
    return path.read_bytes().decode('utf-8').replace('\r\n', '\n')


def stock_nations():
    """TRIBES of the engine: the names the handshake's answer and the reports use."""
    for node in ast.parse(text(ROOT / 'devtools' / 'rondbg' / 'ctw.py')).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == 'TRIBES':
            return ast.literal_eval(node.value)
    raise AssertionError('ctw.py has no TRIBES')


def grep(name):
    """What the guide's pattern for a section finds, as ripgrep's multiline mode does."""
    return re.findall(r'^## %s[^#]*' % re.escape(name), text(AGENT / 'strategy.md'), re.M)


class StrategyTest(unittest.TestCase):
    def setUp(self):
        self.names = re.findall(r'^## (.+)$', text(AGENT / 'strategy.md'), re.M)

    def test_every_nation_has_its_section(self):
        nations = [n[len('nation '):] for n in self.names if n.startswith('nation ')]
        self.assertEqual(sorted(nations), sorted(stock_nations() + MOD_NATIONS))
        for nation in nations:
            for key in ('- powers: ', '- units: ', '- play: ', '- against: '):
                self.assertIn('\n' + key, grep('nation ' + nation)[0], nation)

    def test_one_grep_finds_one_whole_section(self):
        body = text(AGENT / 'strategy.md').split('\n## ', 1)[1]
        self.assertNotIn('#', body.replace('\n## ', ''), 'a # inside a section ends its Grep early')
        for name in self.names:
            found = grep(name)
            self.assertEqual(len(found), 1, name)
            self.assertLess(len(found[0]), SECTION_MAX, name)
            self.assertGreater(len(found[0].splitlines()), 2, name)

    def test_the_guides_name_sections_that_exist(self):
        for path in (PLAYER, AGENT / 'rules' / 'play.md', AGENT / 'strategy.md'):
            for name in re.findall(r'\^## ([^\[`]+)\[\^#\]\*', text(path)):
                self.assertIn(name, self.names, path.name)
        line = next(ln for ln in text(PLAYER).splitlines() if 'Later one section when it is due' in ln)
        later = re.findall(r'`([a-z ]+)`', line.split('Later one section', 1)[1])
        self.assertGreater(len(later), 8)
        for name in later:
            self.assertIn(name, self.names)

    def test_it_is_plain_text_with_its_credit(self):
        raw = (AGENT / 'strategy.md').read_bytes()
        self.assertTrue(raw.isascii())
        head = text(AGENT / 'strategy.md').split('\n## ', 1)[0]
        self.assertIn('Rise of Nations Wiki', head)
        self.assertIn('CC BY-SA', head)


if __name__ == '__main__':
    unittest.main()
