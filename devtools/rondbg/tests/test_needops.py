"""needops: the technologies a player lacks for a type, asked of a game that is made up here."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import needops  # noqa: E402
import orderwords  # noqa: E402
import techlines  # noqa: E402
from ordertables import FN, LEADERS_VA  # noqa: E402

CLASSICAL, WRITTEN, MATHEMATICS, BARTER, COINAGE, CITY_STATE, RELIGION = 0x220, 0x227, 0x228, 0x22E, 0x22F, 0x235, 0x250
MARKET, GRANARY, MONASTERY = 0x1B4, 0x1AF, 0x1C0
NAMES = {CLASSICAL: 'Classical Age', WRITTEN: 'Written Word', MATHEMATICS: 'Mathematics', BARTER: 'Barter',
         COINAGE: 'Coinage', CITY_STATE: 'City State', RELIGION: 'Religion'}
PREQS = {MARKET: (BARTER,), GRANARY: (MATHEMATICS, CLASSICAL), MONASTERY: (RELIGION,),
         needops.TRADE_BONUS: (COINAGE,)}


class Game:
    base = 0x400000

    def __init__(self, had=(), excepted=()):
        self.had, self.excepted, self.calls = set(had), set(excepted), 0

    def job(self, name, a, _ms):
        self.calls += 1
        this, *rest = a['values']
        if a['va'] == needops.HAS_PREQ:
            assert this == hex(LEADERS_VA)
            return {'ret': str(int(rest[0] in self.excepted or self.had >= set(PREQS.get(rest[0], ()))))}
        if a['va'] == needops.GET_PREQ:
            preqs = PREQS[int(this, 16)]
            return {'ret': str(preqs[rest[0]] if rest[0] < len(preqs) else -1)}
        assert a['va'] == FN['has_tech']
        return {'ret': str(int(rest[0] in self.had))}


class Engine(needops.NeedOps):
    counts = {'science': 1, 'commerce': 0, 'civic': 0, 'military': 0}

    def _type_ptr(self, g, t):
        return t                    # so the made-up get_preq knows the type by its pointer

    def _tech_base(self, g, t):
        return NAMES.get(t)

    def _techs(self, g):
        return techlines.Techs([['Classical Age'], ['Written Word', 'Mathematics'], ['Barter', 'Coinage'],
                                ['City State', 'Empire']])

    def _leader_techs(self, g, who):
        return 0, self.counts


class NeedsTest(unittest.TestCase):
    def needs(self, t, **game):
        return Engine().tech_needs(Game(**game), t, 0)

    def test_a_level_with_the_one_you_have(self):
        self.assertEqual(self.needs(MARKET), ('Barter (Commerce 1); you have Commerce 0', [BARTER]))

    def test_only_what_is_missing(self):
        self.assertEqual(self.needs(GRANARY, had=[WRITTEN]),
                         ('Mathematics (Science 2), Classical Age; you have Science 1, Ancient Age',
                          [MATHEMATICS, CLASSICAL]))
        self.assertEqual(self.needs(GRANARY, had=[MATHEMATICS]),
                         ('Classical Age; you have Ancient Age', [CLASSICAL]))
        self.assertEqual(self.needs(MONASTERY), ('Religion', [RELIGION]))

    def test_nothing_missing_is_one_question(self):
        g = Game(had=[BARTER])
        self.assertEqual((Engine().tech_needs(g, MARKET, 0), g.calls), (('', []), 1))

    def test_a_nation_that_needs_it_not(self):
        self.assertEqual(self.needs(MARKET, excepted=[MARKET]), ('', []))

    def test_buying_and_selling_needs_more_than_the_market(self):
        self.assertEqual(Engine().trade_needs(Game(had=[BARTER]), 0),
                         'buying and selling needs Coinage (Commerce 2); you have Commerce 0')
        self.assertEqual(Engine().trade_needs(Game(had=[BARTER, COINAGE]), 0), '')

    def test_what_allows_one_more_city(self):
        self.assertEqual(Engine().city_needs(Game(), 0), 'City State (Civic 1)')

    def test_a_game_that_cannot_be_read_says_nothing(self):
        class Broken(Game):
            def job(self, *_a):
                raise RuntimeError('gone')
        self.assertEqual(Engine().tech_needs(Broken(), MARKET, 0), ('', []))

    def test_the_refusals_say_it(self):
        say = orderwords.refusal
        self.assertEqual(say('avail', 'Market', needs='Barter (Commerce 1); you have Commerce 0'),
                         'refused: Market needs Barter (Commerce 1); you have Commerce 0')
        self.assertEqual(say('avail', 'Market'), 'refused: Market is not available to you (prerequisites, age or nation)')
        self.assertEqual(say('city_limit', 'Small City', needs='City State (Civic 1)'),
                         'refused: Small City: you are at your city limit; City State (Civic 1) raises it')


if __name__ == '__main__':
    unittest.main()
