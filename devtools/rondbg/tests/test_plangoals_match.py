"""Goals over a small simulated match in which each Citizen brings in what he gathers: an order for metal that nobody
gathers goes out in the end, one that nothing can bring fails soon, and the rules go on beside a goal."""
import collections
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planrules  # noqa: E402
from _pack_fixtures import unit  # noqa: E402
from planwords import GoalMean  # noqa: E402
from test_plansoak_all import LOSE_AT, Match  # noqa: E402

BASE = {'food': 1, 'timber': 1, 'wealth': 0, 'metal': 0, 'knowledge': 0, 'oil': 0}       # a second, from the cities
EACH = 0.25                                                                             # and from each gatherer
BARRACKS = {'verb': 'build', 'type': 'Barracks', 'x': 36, 'y': 20}


class Village(Match):
    """Eight Citizens at two camps and one at the farm; a Barracks costs metal and there is no Mine."""

    def __init__(self, buildable=None):
        super().__init__()
        self.lost = len(LOSE_AT)            # nobody dies in this one
        self.stock = dict({r: 0 for r in BASE}, food=100, timber=100)
        self.prices['Barracks'] = {'metal': 200, 'timber': 50}
        self.prices['Factory'] = {'metal': 20}
        self.buildable = buildable or self.buildable
        camps = [self.put("Woodcutter's Camp", x, 16, 0) for x in (24, 28)]
        self.units = {i: unit(i, idle=False, job='gather', at=camps[i % 2], gathers='timber') for i in range(1, 9)}
        self.units[9] = unit(9, idle=False, job='gather', at=2002, gathers='food')

    def income(self):
        at_work = collections.Counter(u['gathers'] for u in self.units.values() if u['job'] == 'gather')
        return {r: n + EACH * at_work[r] for r, n in BASE.items()}

    def at(self, resource):
        return sorted(i for i, u in self.units.items() if u['gathers'] == resource)

    def count(self, name):
        return sum(b['type'] == name for b in self.buildings.values())


def play(match, book, seconds, until=lambda: False, each=lambda: None):
    """The match against the Book: {owner: [args sent]}."""
    sent = collections.defaultdict(list)
    for _ in range(seconds):
        if until():
            break
        v = match.view_now()
        for s in book.tick(v, match):
            match.carry_out(s.want)
            book.answered(s, {'ok': True, 'data': {'lines': [], 'sent': s.want.args.get('ids') or []}}, v)
            sent['goal' if isinstance(s.owner, GoalMean) else s.owner].append(s.want.args)
        each()
        match.second()
    return sent


class MatchTest(unittest.TestCase):
    def book(self, orders, rules=()):
        book = plan.Book(planrules.all_rules())
        self.assertEqual(book.change(orders=orders, rules=list(rules)), [])
        return book

    def test_metal_without_a_mine(self):
        match, book = Village(), self.book([BARRACKS])
        before, most = match.at('timber'), []
        play(match, book, 500, lambda: book.orders[0].state != 'waiting', lambda: most.append(len(match.at('metal'))))
        self.assertEqual((book.orders[0].state, match.count('Barracks')), ('under way', 1))
        self.assertEqual(max(most), 4)                      # half of the woodcutters
        self.assertLess(match.t, 330)                       # 200 metal at one a second, the Mine and the walk
        play(match, book, 80)
        self.assertEqual(book.orders[0].state, 'done')
        self.assertEqual(match.at('metal'), [])
        self.assertGreaterEqual(len(set(match.at('timber')) & set(before)), 6)     # two of them built the Barracks
        self.assertEqual(book.take_wakes(), [])

    def test_metal_that_nothing_brings(self):
        match = Village(buildable=['Farm', "Woodcutter's Camp", 'Barracks'])
        book = self.book([BARRACKS])
        play(match, book, 100, lambda: book.orders[0].state != 'waiting')
        self.assertEqual((match.t, book.orders[0].state, book.orders[0].why),
                         (31, 'failed', 'no way to get metal: no Market, no Mine to be had now'))

    def test_the_rules_build_on_beside_a_goal(self):
        """The Temple takes timber that is over; the Factory would take the metal that is kept back."""
        match = Village()
        match.stock['timber'] = 300
        book = self.book([BARRACKS], [{'rule': 'work'}, {'rule': 'buildings', 'types': ['Temple', 'Factory'],
                                                         'cities': ['Washington']}])
        sent = play(match, book, 500, lambda: book.orders[0].state != 'waiting')
        self.assertEqual(book.orders[0].state, 'under way')
        self.assertEqual((match.count('Temple'), match.count('Factory')), (1, 0))
        self.assertTrue(sent['goal'])
        self.assertLessEqual(match.count('Mine'), 2)


if __name__ == '__main__':
    unittest.main()
