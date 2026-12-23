"""The pack's rules through the Book over ten game minutes of a small simulated match: nothing switches off, nothing
reads as stuck while the match goes on as it should, and the sends stay in proportion."""
import collections
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planrules  # noqa: E402
from test_planrules import (BUILD_TYPES, CAMP, CITY, FARM, MARKET, MINE, SALT, SILK, UNI, UNIT_TYPES, Ask,  # noqa: E402
                            house, unit, view)

TRAIN_S, BUILD_S = 40, 30
INCOME = {'food': 6, 'timber': 5, 'wealth': 3, 'metal': 3}
ROOM = {FARM: 1, CAMP: 4, MINE: 4}
RULES = [{'rule': 'citizens', 'to': 17}, {'rule': 'work'}, {'rule': 'scholars'}, {'rule': 'caravans'},
         {'rule': 'merchants'}, {'rule': 'trade', 'sell_above': {'timber': 1500}, 'buy_below': {'food': 100}}]
REFUSE_EVERY = 9            # every ninth send is refused


class Match:
    def __init__(self):
        self.t = 0
        self.stock = {'food': 400, 'timber': 400, 'wealth': 400, 'metal': 200, 'knowledge': 0, 'oil': 0}
        self.buildings = {b['id']: b for b in (house(2000, CITY), house(2001, MARKET, 24, 20),
                                              house(2002, UNI, 18, 20, room=7), house(2003, FARM, 16, 16, room=1))}
        self.units = {i: unit(i) for i in (1, 2, 3, 4)}
        self.queues = collections.defaultdict(list)     # building -> [[type, seconds left]]
        self.sites = {}                                 # building -> seconds left
        self.rally = {}
        self.next_unit, self.next_building = 5, 2004

    def view(self):
        for i, b in self.buildings.items():
            b['queued'] = len(self.queues[i])
        return view(t=self.t, units=[dict(u) for u in self.units.values()],
                    buildings=[dict(b) for b in self.buildings.values()], goods=[SILK, SALT], caravan_max=3,
                    treasury=self.stock, pop=len(self.units), pop_cap=200)

    def second(self):
        self.t += 1
        for r, v in INCOME.items():
            self.stock[r] += v
        for building, queue in self.queues.items():
            if queue:
                queue[0][1] -= 1
                if queue[0][1] <= 0:
                    self.born(queue.pop(0)[0], building)
        for site in list(self.sites):
            self.sites[site] -= 1
            if self.sites[site] <= 0:
                del self.sites[site]
                self.buildings[site]['built'] = True
                for u in self.units.values():
                    if u['builds'] == (1, site):
                        u.update(job='gather', builds=None, at=site)

    def born(self, name, building):
        b, i = self.buildings[building], self.next_unit
        self.next_unit += 1
        u = unit(i, name, b['x'], b['y'])
        if name == 'Scholar':
            u.update(idle=False, job='gather', at=building, inside=True)
        elif name == 'Caravan':
            u.update(idle=False, job='other')
        elif name == 'Merchant' and building in self.rally:
            u.update(idle=False, job='move', goal=self.rally[building])
        self.units[i] = u

    def carry_out(self, want):
        """The order, done as the game would."""
        args = want.args
        verb = args['verb']
        if verb != 'use':
            for r, v in want.cost.items():
                self.stock[r] -= v
        if verb == 'train':
            self.queues[args['ids'][0]].append([args['type'], TRAIN_S])
        elif verb == 'rally':
            self.rally[args['ids'][0]] = args['x'], args['y']
        elif verb == 'gather':
            self.units[args['ids'][0]].update(idle=False, job='gather', at=args['target'])
        elif verb == 'build':
            site = args.get('target')
            if site is None:
                site, self.next_building = self.next_building, self.next_building + 1
                kind = BUILD_TYPES[args['type']]
                self.buildings[site] = house(site, kind, args['x'], args['y'], built=False, room=ROOM[kind])
                self.sites[site] = BUILD_S
            for i in args['ids']:
                self.units[i].update(idle=False, job='build', builds=(1, site))
        else:
            what, resource = args['button'].split()
            sign = 1 if what == 'buy' else -1
            self.stock[resource] += sign * 100
            self.stock['wealth'] -= sign * 120


class SoakTest(unittest.TestCase):
    def test_ten_minutes(self):
        match, ask, book = Match(), Ask(), plan.Book(planrules.all_rules())
        ask.spots = {0: [(x, y) for y in (10, 26, 30) for x in range(10, 32, 2)]}
        self.assertEqual(book.change(rules=RULES), [])
        stuck, sends, refused = set(), collections.Counter(), collections.Counter()
        for _ in range(600):
            v = match.view()
            for n, s in enumerate(book.tick(ask.see(v), ask)):
                sends[s.owner] += 1
                if sum(sends.values()) % REFUSE_EVERY == 0:
                    refused[s.owner] += 1
                    book.answered(s, {'ok': False, 'error': 'refused: no'}, v)
                    continue
                match.carry_out(s.want)
                book.answered(s, {'ok': True, 'data': {'lines': ['sent'], 'sent': s.want.args.get('ids') or []}}, v)
            stuck |= {(name, said.stuck, int(match.t)) for name, said in book.said.items() if said.stuck}
            match.second()
        self.assertEqual(list(book.rules_on), [r['rule'] for r in RULES])
        self.assertEqual(book.take_wakes(), [])
        self.assertEqual(sorted(stuck, key=lambda s: s[2])[:5], [])
        have = collections.Counter(u['type'] for u in match.units.values())
        self.assertEqual((have['Citizen'], have['Scholar'], have['Caravan'], have['Merchant']), (17, 7, 3, 2))
        self.assertEqual([u['id'] for u in match.units.values() if u['type'] == 'Citizen' and u['idle']], [])
        builds = len(match.buildings) - 4
        most = {'citizens': 13, 'scholars': 7, 'caravans': 3, 'merchants': 4, 'work': 30 + builds, 'trade': 61}
        for name, useful in most.items():
            self.assertGreater(sends[name], 0, name)
            self.assertLessEqual(sends[name], useful + refused[name], name)


if __name__ == '__main__':
    unittest.main()
