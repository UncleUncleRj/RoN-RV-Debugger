"""Every rule of the pack at once, for twenty game minutes of a small simulated match of a nation with a unit of its
own: trainings and builds take their time, money comes in, some sends are refused and a builder is lost; an age is
locked for a while and a spell of no money comes. No rule switches off, nothing reads as stuck, nothing is claimed or
bought twice, the sends stay in proportion and the nation grows. And two matches that must read as stuck: a building
never offered, and a population limit nothing raises. And the opening of a match with the rules the guide starts with,
where buildings wait for technologies: nothing reads as stuck in it, but what nothing will ever open does, and so does
a Barracks lost later on."""
import collections
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
from planpick import WHY  # noqa: E402
import planrules  # noqa: E402
from _pack_fixtures import BUILDINGS, TECHS, UNITS, Ask, house, offer, unit, view  # noqa: E402

SECONDS = 1200
TRAIN_S, BUILD_S, RESEARCH_S, REPAIR_S = 30, 35, 40, 20
INCOME = {'food': 6, 'timber': 6, 'wealth': 4, 'metal': 4, 'knowledge': 3}
REFUSE_EVERY = 13
LOSE_AT = (60, 200)        # a builder dies at the first build under way from then on
DAMAGE_AT = 500
LOCKED_S = 300              # until then the age is not to be had
POOR = (600, 700)           # no money in the stock and none coming
UNITS.update({'Scholar': 0x34, 'Caravan': 0x3B, 'Merchant': 0x3D})
BARRACKS_UNITS = ('Umpakati', 'Bowmen', 'Scout')
OFFERS = {'Small City': ('Citizen',), 'University': ('Scholar',), 'Market': ('Caravan', 'Merchant'),
          'Barracks': BARRACKS_UNITS}
ROOM = {'Farm': 1, "Woodcutter's Camp": 4, 'Mine': 4, 'University': 7}
GATHERERS = {'Farm': 'food', "Woodcutter's Camp": 'timber', 'Mine': 'metal'}
SILK = {'type': 'Silk', 'x': 30, 'y': 20}
RULES = [{'rule': 'citizens', 'to': 24}, {'rule': 'repair'}, {'rule': 'work'}, {'rule': 'cities'}, {'rule': 'scholars'}, {'rule': 'caravans'},
         {'rule': 'merchants'}, {'rule': 'trade', 'sell_above': {'timber': 2000}, 'buy_below': {'food': 80}},
         {'rule': 'buildings'}, {'rule': 'towers'}, {'rule': 'research'}, {'rule': 'upgrades'},
         {'rule': 'pop-cap'}, {'rule': 'army', 'mix': {'Hoplites': 2, 'Bowmen': 1}, 'to': 9, 'group': 'A'},
         {'rule': 'scout'}]


class Match(Ask):
    def __init__(self, locked=()):
        """locked: technology lines never offered."""
        super().__init__()
        self.locked = locked
        self.t, self.pop_cap, self.stock = 0, 30, dict({r: 150 for r in INCOME}, oil=0)
        self.buildings = {}
        for name, x, y, city in (('Small City', 20, 20, 0), ('Small City', 80, 80, 1), ('Farm', 16, 16, 0)):
            self.put(name, x, y, city)
        self.units = {i: unit(i) for i in (1, 2, 3, 4)}
        self.queues = collections.defaultdict(list)     # building -> [[unit or technology name, seconds left]]
        self.sites, self.repairs, self.lost, self.next_unit = {}, {}, 0, 5
        self.spots = {c: [(x + dx, y + dy) for dy in (-10, -5, 5, 10) for dx in range(-10, 11, 5)]
                      for c, x, y in ((0, 20, 20), (1, 80, 80))}
        self.far = {0: [(36, y) for y in range(10, 31, 4)], 1: [(96, y) for y in range(70, 91, 4)]}
        self.prices.update({n: {'food': 40} for n in UNITS})
        self.prices['Scholar'] = {'wealth': 40}

    def put(self, name, x, y, city, built=True):
        oid = max(self.buildings, default=1999) + 1
        self.buildings[oid] = house(oid, name, x, y, city, built, room=ROOM.get(name))
        return oid

    # -- what the rules ask -------------------------------------------------------------------------------------------
    def queueable(self, building_id):
        kind = self.buildings[building_id]['type']
        if kind == 'Library':
            return [self.button(n) for n, (_t, line, _level) in TECHS.items()
                    if line and line not in self.locked and self.states.get(n) != 'done' and self.open_tech(n)]
        if kind == 'Temple':
            return [self.button(n) for n in ('Religion', 'Taxation') if self.states.get(n) != 'done']
        return [offer(n, 'unit') for n in OFFERS.get(kind, ())]

    def button(self, name):
        busy = self.states.get(name) == 'under way'
        if TECHS[name][1] == 'Age' and self.age_locked():
            return offer(name, ok=False, why='not available to you yet')
        return offer(name, ok=not busy, why='being researched' if busy else None)

    def age_locked(self):
        return self.t < LOCKED_S

    def open_tech(self, name):
        """The next of its line only."""
        _t, line, level = TECHS[name]
        return all(self.states.get(n) == 'done' for n, (_i, other, lower) in TECHS.items()
                   if other == line and lower < level)

    def menu(self):
        """Two cities are what the game allows."""
        return [dict(m, ok=False, why=WHY['other']) if m['name'] == 'Small City' else m for m in super().menu()]

    def site(self, name, city_index, outside=False, skip=()):
        taken = {(b['x'], b['y']) for b in self.buildings.values()}
        return super().site(name, city_index, outside, tuple(skip) + tuple(taken))

    def market(self, building_id):
        return {'%s %s' % (verb, r): {'price': 120, 'ok': True} for verb in ('buy', 'sell') for r in ('food', 'timber')}

    # -- the match ----------------------------------------------------------------------------------------------------
    def income(self):
        """{resource: what comes in a second}"""
        return INCOME

    def view_now(self):
        for i, b in self.buildings.items():
            b['queued'] = len(self.queues[i])
        v = view(t=self.t, units=[dict(u) for u in self.units.values()],
                 buildings=[dict(b) for b in self.buildings.values()], cities=2, treasury=self.stock,
                 pop=len(self.units), pop_cap=self.pop_cap, per_min={r: n * 60 for r, n in self.income().items()})
        return self.see(replace(v, goods=[SILK], caravan_max=3))

    def second(self):
        self.t += 1
        if self.t == POOR[0]:
            self.stock.update({r: 0 for r in self.stock})
        for r, n in self.income().items():
            if not POOR[0] <= self.t < POOR[1]:
                self.stock[r] += n
        for building, queue in self.queues.items():
            if queue:
                queue[0][1] -= 1
                if queue[0][1] <= 0:
                    self.came(queue.pop(0)[0], building)
        for site in list(self.sites):
            builders = [u for u in self.units.values() if u['builds'] == (1, site)]
            self.sites[site] -= bool(builders)
            if self.sites[site] <= 0:
                del self.sites[site]
                b = self.buildings[site]
                b['built'] = True
                for u in builders:
                    u.update(builds=None, at=site if b['type'] in GATHERERS else None,
                             job='gather' if b['type'] in GATHERERS else 'idle', idle=b['type'] not in GATHERERS,
                             gathers=GATHERERS.get(b['type']))
        for oid in list(self.repairs):
            self.repairs[oid][0] -= 1
            if self.repairs[oid][0] <= 0:
                self.buildings[oid].update(hp=100, hurt=False)
                for i in self.repairs.pop(oid)[1]:
                    if i in self.units:
                        self.units[i].update(idle=True, job='idle', builds=None)
        if self.lost < len(LOSE_AT) and self.t >= LOSE_AT[self.lost]:
            gone = next((i for i, u in self.units.items() if u['builds']), None)
            if gone:
                del self.units[gone]
                self.lost += 1
        if self.t == DAMAGE_AT:
            self.buildings[2000].update(hp=40, hurt=True)
            free = next(u for u in self.units.values() if u['type'] == 'Citizen' and u['job'] == 'gather')
            free.update(idle=True, job='idle', at=None, gathers=None)         # one hand is free to repair it

    def came(self, name, building):
        if name in TECHS:
            self.states[name] = 'done'
            if TECHS[name][1] == 'Military':
                self.pop_cap += 25
            return
        b, i = self.buildings[building], self.next_unit
        self.next_unit += 1
        u = unit(i, name, b['x'], b['y'])
        if name == 'Scholar':
            u.update(idle=False, job='gather', at=building, inside=True, military=False)
        elif name in ('Caravan', 'Merchant'):
            u.update(idle=False, job='move', military=False, goal=(SILK['x'], SILK['y']) if name == 'Merchant' else None)
        elif name != 'Citizen':
            u.update(idle=False, job='other')
        self.units[i] = u

    def carry_out(self, want):
        """The order, done as the game would."""
        args = want.args
        verb = args.get('verb') or args['op']
        if verb not in ('use', 'build'):
            for r, n in want.cost.items():
                self.stock[r] -= n
        if verb == 'train':
            self.queues[args['ids'][0]].append([args['type'], TRAIN_S])
        elif verb == 'research':
            self.states[args['type']] = 'under way'
            self.queues[args['ids'][0]].append([args['type'], RESEARCH_S])
        elif verb == 'gather':
            for i in args['ids']:
                self.units[i].update(idle=False, job='gather', at=args['target'],
                                     gathers=GATHERERS.get(self.buildings[args['target']]['type']))
        elif verb == 'repair':
            _left, there = self.repairs.get(args['target'], (0, []))
            self.repairs[args['target']] = [REPAIR_S, there + args['ids']]
            for i in args['ids']:
                self.units[i].update(idle=False, job='repair', builds=(1, args['target']))
        elif verb == 'group':
            for i in args['ids']:
                self.units[i]['group'] = args['name']
        elif verb == 'build':
            site = args.get('target')
            if site is None:
                for r, n in want.cost.items():
                    self.stock[r] -= n
                city = 0 if args['x'] < 50 else 1
                site = self.put(args['type'], args['x'], args['y'], city, built=False)
                self.sites[site] = BUILD_S
            for i in args['ids']:
                self.units[i].update(idle=False, job='build', builds=(1, site), at=None, gathers=None)
        elif verb == 'use':
            what, resource = args['button'].split()
            sign = 1 if what == 'buy' else -1
            self.stock[resource] += sign * 100
            self.stock['wealth'] -= sign * 120


def play(match, rules, seconds, orders=()):
    """The match against a Book with these rules: (the Book, {(rule, stuck text): first second}, what was claimed or
    bought twice, sends a rule, refused sends a rule)."""
    book = plan.Book(planrules.all_rules())
    assert book.change(rules=rules, orders=list(orders)) == []
    stuck, double, sends, refused = {}, [], collections.Counter(), collections.Counter()
    passing = set()         # what was refused and not taken since: a refusal that passes does not hit it again
    for _ in range(seconds):
        v = match.view_now()
        for s in book.tick(v, match):
            sends[s.owner] += 1
            if sum(sends.values()) % REFUSE_EVERY == 0 and s.want.text not in passing:
                passing.add(s.want.text)
                refused[s.owner] += 1
                book.answered(s, {'ok': False, 'error': 'refused: no'}, v)
                continue
            if s.want.args.get('verb') == 'research' and match.states.get(s.want.args['type']):
                double.append((match.t, s.owner, s.want.args['type']))
            match.carry_out(s.want)
            passing.discard(s.want.text)
            book.answered(s, {'ok': True, 'data': {'lines': ['sent'], 'sent': s.want.args.get('ids') or []}}, v)
        claimed = [label.split(' (rule ')[0] for label, _cost in book.claims]
        double += [(match.t, 'claim', n) for n, times in collections.Counter(claimed).items() if times > 1]
        for name, said in book.said.items():
            if said.stuck:
                stuck.setdefault((name, said.stuck), match.t)
        match.second()
    return book, stuck, double, sends, refused


# what the guide starts a match with (agent/.claude/agents/ron-player.md, "Start")
START = [{'rule': 'defend'}, {'rule': 'focus'}, {'rule': 'builders'}, {'rule': 'recover'}, {'rule': 'repair'},
         {'rule': 'work'}, {'rule': 'cities'}, {'rule': 'citizens', 'to': 15}, {'rule': 'scout'}, {'rule': 'pop-cap'},
         {'rule': 'research'}, {'rule': 'scholars'}, {'rule': 'caravans'}, {'rule': 'merchants'}, {'rule': 'buildings'}, {'rule': 'upgrades'},
         {'rule': 'towers'},
         {'rule': 'army', 'mix': {'Hoplites': 2, 'Bowmen': 1}, 'group': 'army'}]
FIRST = [{'verb': 'research', 'type': 'Written Word'}]
NEEDS = {'Market': 'Barter', 'University': 'Classical Age', 'Barracks': 'The Art of War'}      # the game's own


class Opening(Match):
    """A match from its start, with a Library: each building of NEEDS is offered once its technology is in."""

    def __init__(self, never=()):
        super().__init__()
        self.never = never
        self.put('Library', 24, 16, 0)

    def age_locked(self):
        """As in the game: an age after two technologies."""
        return sum(self.states.get(n) == 'done' for n in TECHS) < 2

    def menu(self):
        return [m for m in super().menu() if m['name'] not in self.never and
                (m['name'] not in NEEDS or self.states.get(NEEDS[m['name']]) == 'done')]

    def queueable(self, building_id):
        kind = self.buildings[building_id]['type']
        if kind == 'Barracks':
            return [offer(n, 'unit') for n in BARRACKS_UNITS]
        return super().queueable(building_id)


class OpeningTest(unittest.TestCase):
    def test_no_stuck_text_in_the_first_five_minutes(self):
        match = Opening()
        _book, stuck, _double, _sends, _refused = play(match, START, 300)
        self.assertEqual(sorted(stuck.items(), key=lambda s: s[1]), [])
        self.assertEqual([n for n in NEEDS.values() if match.states.get(n) != 'done'], [])

    def test_a_barracks_lost_in_minute_eight_reads_as_stuck(self):
        class Raided(Opening):
            def button(self, name):
                """One technology is never paid: research goes on for the whole match."""
                if name == 'Mathematics':
                    return offer(name, ok=False, why='too few resources', cost={'food': 99999})
                return super().button(name)

            def second(self):
                super().second()
                if self.t == 480:
                    gone = [i for i, b in self.buildings.items() if b['type'] == 'Barracks']
                    assert gone
                    for i in gone:
                        self.buildings.pop(i)
                        self.queues.pop(i, None)
                    self.units = {i: u for i, u in self.units.items() if u['type'] != 'Umpakati'}
        rules = [dict(r, types=['Market', 'University', 'Temple']) if r['rule'] == 'buildings' else r for r in START]
        match = Raided()
        # an order of the list builds the one there is, and will not build it again
        _book, stuck, _double, _sends, _refused = play(match, rules, 600, [
            {'verb': 'build', 'type': 'Barracks', 'x': 36, 'y': 20, 'within': 900}])
        self.assertEqual({n: t for (n, text), t in stuck.items() if n == 'army'}, {'army': 510})

    def test_what_never_opens_reads_as_stuck_once_research_is_through(self):
        _book, stuck, _double, _sends, _refused = play(Opening(never=('Barracks',)), START, 900)
        self.assertIn(('army', 'no building offers Hoplites now'), stuck)
        self.assertIn(('scout', 'no building offers Scout now'), stuck)


class AllRulesTest(unittest.TestCase):
    def test_a_building_never_offered_reads_as_stuck(self):
        match = Match()
        match.buildable = [n for n in match.buildable if n not in ('Stable', 'Auto Plant')]
        rules = [dict(r, mix={'Hoplites': 1, 'Horse Archer': 1}) if r['rule'] == 'army' else r for r in RULES]
        _book, stuck, _double, _sends, _refused = play(match, rules, 600)
        self.assertIn(('army', 'no building offers Horse Archer now'), stuck)

    def test_a_population_limit_nothing_raises_reads_as_stuck(self):
        _book, stuck, _double, _sends, _refused = play(Match(locked=('Military',)), RULES, 600)
        self.assertIn(('army', 'population limit'), stuck)

    def test_twenty_minutes(self):
        match = Match()
        units, buildings = len(match.units), len(match.buildings)
        book, stuck, double, sends, refused = play(match, RULES, SECONDS)
        self.assertEqual(book.take_wakes(), [])
        self.assertEqual(list(book.rules_on), [r['rule'] for r in RULES])
        self.assertEqual(sorted(stuck.items(), key=lambda s: s[1])[:8], [])
        self.assertEqual(double[:5], [])
        have = collections.Counter(u['type'] for u in match.units.values())
        self.assertEqual(match.lost, len(LOSE_AT))
        self.assertGreaterEqual(have['Citizen'], 20)
        self.assertEqual((have['Umpakati'] + have['Bowmen'], have['Scout']), (9, 1))
        self.assertEqual((have['Caravan'], have['Merchant']), (3, 1))
        self.assertGreater(len(match.units), units + 20)
        self.assertGreater(len(match.buildings), buildings + 12)
        self.assertEqual([b['type'] for b in match.buildings.values() if not b['built']], [])
        self.assertFalse(match.buildings[2000]['hurt'])
        # bounds both ways: every rule that had something to do did it, and none sent far more than that
        most = {'citizens': 30, 'scholars': 25, 'caravans': 5, 'merchants': 6, 'work': 90, 'trade': 122,
                'buildings': 30, 'towers': 5, 'repair': 3, 'research': 9, 'upgrades': 4, 'pop-cap': 4,
                'army': 40, 'scout': 4}
        for name, useful in most.items():
            self.assertGreater(sends[name], 0, name)
            self.assertLessEqual(sends[name], useful + refused[name], name)


if __name__ == '__main__':
    unittest.main()
