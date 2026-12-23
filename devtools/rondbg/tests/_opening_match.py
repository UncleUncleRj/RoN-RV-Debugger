"""The opening of a real match, simulated: one nation from its first second with the game's own prices, incomes and
locks, a Library that shows every level of every line (done, open and locked), and a build menu that lists the locked
buildings too. The numbers are those a recorded match showed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import planpick  # noqa: E402
from _pack_fixtures import BUILDINGS, TECHS, UNITS, unit, view  # noqa: E402
from dataclasses import replace  # noqa: E402
from orderwords import WHY  # noqa: E402
from test_plansoak_all import Match  # noqa: E402

LINES = {
    'Age': ('Classical Age', 'Medieval Age', 'Gunpowder Age', 'Enlightenment Age', 'Industrial Age', 'Modern Age',
            'Information Age'),
    'Science': ('Written Word', 'Mathematics', 'Chemistry', 'Laws of Nature', 'Electricity', 'Electronics',
                'Computerization'),
    'Commerce': ('Barter', 'Coinage', 'Trade', 'Mercantilism', 'Finance', 'Assembly Line', 'Globalization'),
    'Civic': ('City State', 'Empire', 'Feudalism', 'Divine Right', 'Constitution', 'Great Power', 'International Law'),
    'Military': ('The Art of War', 'Mercenaries', 'Standing Army', 'Conscription', 'Levee en Masse', 'Nation-in-Arms',
                 'Selective Service')}
LEVEL = {name: (line, level) for line, names in LINES.items() for level, name in enumerate(names, 1)}
INDEX = {name: TECHS[name][0] if name in TECHS else 900 + n for n, name in enumerate(LEVEL)}
FIRST = {'Written Word': {'timber': 80, 'wealth': 33}, 'Barter': {'food': 40, 'timber': 40}, 'City State': {'food': 80},
         'The Art of War': {'food': 73, 'timber': 73}, 'Classical Age': {'food': 200}}
OPENS = {'Market': 'Barter', 'Temple': 'City State', 'Barracks': 'The Art of War', 'Stable': 'Classical Age',
         'Mine': 'Classical Age', 'University': 'Classical Age', 'Granary': 'Classical Age', 'Tower': 'The Art of War',
         'Lumber Mill': 'Classical Age', 'Smelter': 'Classical Age', 'Siege Factory': 'Classical Age',
         'Senate': 'Classical Age', 'Keep': 'Classical Age', 'Auto Plant': 'Classical Age', 'Factory': 'Classical Age'}
PRICES = {'Farm': ({'timber': 40}, 4), "Woodcutter's Camp": ({'food': 50}, 5), 'Mine': ({'timber': 50}, 5),
          'Library': ({'timber': 60}, 0), 'Market': ({'timber': 80}, 0), 'Temple': ({'timber': 80}, 0),
          'Small City': ({'food': 60, 'timber': 60}, 0), 'Citizen': ({'food': 25}, 1)}
ROOM = {'Farm': 1, "Woodcutter's Camp": 4, 'Mine': 4}
FARMS = 5                       # the game's limit a city
SECONDS = {'Citizen': 8, 'Farm': 12, 'Library': 20, "Woodcutter's Camp": 21}      # of work, else 30
RESEARCH_S = 13
BASE, EACH = 20, 20             # a minute: of food and timber with nobody at work, and more a gatherer


class RealOpening(Match):
    def __init__(self):
        super().__init__()
        self.buildings, self.units = {}, {i: unit(i) for i in (1, 2, 3, 4)}
        self.put('Small City', 20, 20, 0)
        self.stock = {'food': 200, 'timber': 200, 'wealth': 100, 'metal': 0, 'knowledge': 0, 'oil': 0}
        self.pop_cap, self.idle_s, self.done_at, self.lost = 25, 0, {}, 99
        self.spots = {c: [(x, y) for y in range(at - 12, at + 13, 4) for x in range(at - 12, at + 13, 4)]
                      for c, at in ((0, 20), (1, 80))}
        self.spots[None] = [(80, 80)]
        self.units[0] = dict(unit(0, 'Scout'), idle=False, job='other')

    # -- what the rules ask -------------------------------------------------------------------------------------------
    def why_not(self, name):
        line, level = LEVEL[name]
        if self.states.get(name) == 'done':
            return WHY['researched']
        if self.states.get(name) == 'under way':
            return WHY['researching']
        ages = sum(self.states.get(n) == 'done' for n in LINES['Age'])
        before = LINES[line][level - 2] if level > 1 else None
        if before and self.states.get(before) != 'done' or line != 'Age' and level > ages + 1 or \
                line == 'Age' and sum(self.states.get(n) == 'done' for n in LEVEL if LEVEL[n][0] != 'Age') < 2 * level:
            return WHY['avail']
        return WHY['pay'] if self.short(self.tech_cost(name)) else None

    def tech_cost(self, name):
        line, level = LEVEL[name]
        return {r: v * level for r, v in FIRST[LINES[line][0]].items()}

    def short(self, cost):
        return any(self.stock[r] < v for r, v in cost.items())

    def queueable(self, building_id):
        kind = self.buildings[building_id]['type']
        if kind == 'Library':
            return [{'name': n, 'type': INDEX[n], 'kind': 'tech', 'ok': self.why_not(n) is None,
                     'why': self.why_not(n), 'cost': self.tech_cost(n)} for n in LEVEL]
        if kind == 'Small City':
            cost = self.price('Citizen', 'train')
            why = WHY['pay'] if self.short(cost) else None
            return [{'name': 'Citizen', 'type': UNITS['Citizen'], 'kind': 'unit', 'ok': not why, 'why': why,
                     'cost': cost}]
        return []

    def cities(self):
        return sum(b['type'] == 'Small City' and b['built'] for b in self.buildings.values())

    def cities_begun(self):
        return sum(b['type'] == 'Small City' for b in self.buildings.values())

    def shut(self, name):
        if name == 'Small City':        # one, and one more with the first Civic technology; the match ends there
            return self.states.get('City State') != 'done' or \
                sum(b['type'] == name for b in self.buildings.values()) > 1
        return name in OPENS and self.states.get(OPENS[name]) != 'done'

    def menu(self):
        return [{'name': n, 'type': t, 'ok': not self.shut(n) and not self.short(self.price(n, 'build')), 'cost': {},
                 'why': planpick.WHY['other'] if self.shut(n) else
                 WHY['pay'] if self.short(self.price(n, 'build')) else None} for n, t in BUILDINGS.items()]

    def price(self, name, verb):
        cost, more = PRICES.get(name, ({'timber': 100}, 0))
        have = sum(x['type'] == name for x in [*self.buildings.values(), *self.units.values()])
        have -= 4 if name == 'Citizen' else 0
        return {r: v + more * max(have, 0) for r, v in cost.items()}

    def resolve(self, name, verb):
        return INDEX.get(name) if verb == 'research' else super().resolve(name, verb)

    def research(self, name):
        return self.states.get(name, 'open') if name in LEVEL else None

    def tech_line(self, type_index):
        return next((LEVEL[n] for n, i in INDEX.items() if i == type_index), None)

    def site(self, name, city_index, outside=False, skip=()):
        if city_index is None:
            return super().site(name, city_index, outside, skip)
        here = [b for b in self.buildings.values() if b['type'] == name and b['city'] == city_index]
        if len(here) >= {'Farm': FARMS, "Woodcutter's Camp": 9, 'Mine': 9}.get(name, 1):
            return None
        return super().site(name, city_index, outside, skip)

    # -- the match ----------------------------------------------------------------------------------------------------
    def gatherers(self, resource):
        return sum(u['job'] == 'gather' and u['gathers'] == resource for u in self.units.values())

    def income(self):
        got = {r: BASE + EACH * self.gatherers(r) for r in ('food', 'timber')}
        return dict({r: got.get(r, 0) / 60 for r in self.stock}, metal=EACH * self.gatherers('metal') / 60)

    def view_now(self):
        for i, b in self.buildings.items():
            b['queued'] = len(self.queues[i])
        return self.see(replace(
            view(t=self.t, units=[dict(u) for u in self.units.values()],
                 buildings=[dict(b) for b in self.buildings.values()], cities=self.cities(),
                 treasury={r: int(n) for r, n in self.stock.items()}, pop=len(self.units), pop_cap=self.pop_cap,
                 per_min={r: n * 60 for r, n in self.income().items()}), goods=[], caravan_max=0))

    def second(self):
        done = {n for n, s in self.states.items() if s == 'done'}
        super().second()
        self.done_at.update({n: self.t for n, s in self.states.items() if s == 'done' and n not in done})
        self.idle_s += sum(u['type'] == 'Citizen' and u['idle'] for u in self.units.values())
        for b in self.buildings.values():           # more came to build than there is room to gather
            there = [u for u in self.units.values() if u['at'] == b['id'] and u['job'] == 'gather']
            for u in there[ROOM.get(b['type'], 0):]:
                u.update(idle=True, job='idle', at=None, gathers=None)

    def came(self, name, building):
        if name in LEVEL:
            self.states[name] = 'done'
        else:
            super().came(name, building)

    def carry_out(self, want):
        args = want.args
        locked = args.get('verb') == 'build' and args.get('type') and self.shut(args['type'])
        assert not locked, '%s is not available to you' % args['type']
        before = set(self.buildings)
        site = args.get('verb') == 'build' and args.get('type')
        real = self.price(args['type'], 'build') if site else {}    # it rises with each one, also within the second
        super().carry_out(want)
        for r in {**real, **(want.cost if site else {})}:
            self.stock[r] += want.cost.get(r, 0) - real.get(r, 0)
        assert min(self.stock.values()) >= 0, '%s is not paid: %s' % (args, self.stock)
        for i in set(self.buildings) - before:
            self.buildings[i]['room'] = ROOM.get(args['type'])
            self.sites[i] = SECONDS.get(args['type'], 30)
        queue = self.queues[args['ids'][0]] if args.get('verb') in ('train', 'research') else None
        if queue:
            queue[-1][1] = SECONDS['Citizen'] if args['verb'] == 'train' else RESEARCH_S

    def told(self):
        """One line of how it stands, for the tests' messages."""
        kinds = {}
        for b in self.buildings.values():
            kinds[b['type']] = kinds.get(b['type'], 0) + 1
        citizens = [u for u in self.units.values() if u['type'] == 'Citizen']
        return '%d s: %d Citizens, %d idle, %d idle seconds so far, food %d (+%d) timber %d (+%d), %s, %s' % (
            self.t, len(citizens), sum(u['idle'] for u in citizens), self.idle_s, self.stock['food'],
            self.income()['food'] * 60, self.stock['timber'], self.income()['timber'] * 60, kinds, self.done_at)

