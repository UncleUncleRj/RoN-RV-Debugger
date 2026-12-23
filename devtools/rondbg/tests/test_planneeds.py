"""planneeds in the plan book: an order that waits for research, and a line's name for its next level."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import plan  # noqa: E402
from _pack_fixtures import Ask as PackAsk, house, unit, view  # noqa: E402

BARTER = 'Barter (Commerce 1); you have Commerce 0'
LEVELS = ('Barter', 'Coinage')


class Ask(PackAsk):
    """The pack's game, where a Market needs Barter until it is in."""
    def __init__(self):
        super().__init__()
        self.prices.update({n: {'food': 40} for n in ('Barter', 'Coinage')})

    def needs(self, name, verb):
        if name == 'Market' and self.research('Barter') != 'done':
            return BARTER, [self.resolve('Barter', 'research')]
        return '', []

    def under_way(self, type_index):
        return type_index == self.resolve('Barter', 'research') and self.research('Barter') == 'under way'

    def line_level(self, words, taken=()):
        if words != 'Commerce':
            return None
        left = [n for n in LEVELS if self.research(n) != 'done' and n not in taken]
        return (left[0], '%s (Commerce %d)' % (left[0], LEVELS.index(left[0]) + 1)) if left else ()


class NeedsTest(unittest.TestCase):
    def setUp(self):
        self.ask, self.book = Ask(), plan.Book({})

    def add(self, *entries):
        self.assertEqual(self.book.change(orders=list(entries)), [])
        return self.book.orders[-len(entries):]

    def tick(self, t=0.0, **more):
        v = view(t=t, units=[unit(1), unit(2)], buildings=[house(2000, 'Library', 20, 20)], **more)
        self.ask.see(v)
        return self.book.tick(v, self.ask)

    MARKET = {'verb': 'build', 'type': 'Market', 'city': 'Washington'}

    def test_it_says_what_it_needs_and_is_not_sent(self):
        o, = self.add(self.MARKET)
        self.assertEqual((self.tick(), o.state, o.why, o.claim), ([], 'waiting', 'needs ' + BARTER, None))

    def test_with_nobody_after_the_research_it_fails_as_any_other(self):
        o, = self.add(self.MARKET)
        for t in (0, 60, 119):
            self.tick(t)
        self.assertEqual(o.state, 'waiting')
        self.tick(121)
        self.assertEqual((o.state, o.why), ('failed', 'not started in 120 s: needs ' + BARTER))

    def test_it_waits_longer_for_research_under_way_and_then_goes(self):
        o, = self.add(self.MARKET)
        self.ask.states['Barter'] = 'under way'
        for t in range(0, 500, 50):
            self.assertEqual(self.tick(t), [])
        self.assertEqual((o.state, o.why), ('waiting', 'needs %s, on its way' % BARTER))
        self.ask.states['Barter'] = 'done'
        self.assertEqual([s.want.args['type'] for s in self.tick(500)], ['Market'])

    def test_an_order_or_a_rule_after_the_research_counts_as_on_its_way(self):
        o, _research = self.add(self.MARKET, {'verb': 'research', 'type': 'Barter'})
        self.tick(treasury={'food': 0})
        self.assertTrue(o.why.endswith('on its way'))
        self.book = plan.Book({})
        o, = self.add(self.MARKET)
        self.book._techs.kept['research'] = {'Barter'}
        self.tick()
        self.assertTrue(o.why.endswith('on its way'))

    def test_a_line_is_its_next_level_and_stays_it(self):
        a, b = self.add({'verb': 'research', 'type': 'Commerce'}, {'verb': 'research', 'type': 'Commerce'})
        self.tick(treasury={'food': 0})
        self.assertEqual([(o.args['type'], o.text) for o in (a, b)],
                         [('Barter', 'Barter (Commerce 1)'), ('Coinage', 'Coinage (Commerce 2)')])
        self.ask.states['Barter'] = 'done'
        self.tick(1, treasury={'food': 0})
        self.assertEqual((a.args['type'], a.state), ('Barter', 'done'))

    def test_a_line_with_nothing_left_is_done(self):
        self.ask.states.update({n: 'done' for n in LEVELS})
        o, = self.add({'verb': 'research', 'type': 'Commerce'})
        self.tick()
        self.assertEqual((o.state, o.why), ('done', 'already researched'))


if __name__ == '__main__':
    unittest.main()
