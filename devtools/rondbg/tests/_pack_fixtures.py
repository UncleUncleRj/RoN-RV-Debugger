"""A small match for the tests of the pack's building, technology and army rules: a plan.View made by hand, a
plan.Ask over tables, and a runner of one rule or of the Book."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planrules  # noqa: E402
from plan import View  # noqa: E402

BUILDINGS = {'Small City': 0x19E, 'Farm': 0x1A1, "Woodcutter's Camp": 0x1A2, 'Mine': 0x1A3, 'University': 0x1A4,
             'Granary': 0x1A7, 'Lumber Mill': 0x1A8, 'Smelter': 0x1A9, 'Barracks': 0x1AB, 'Stable': 0x1AC,
             'Auto Plant': 0x1AD, 'Siege Factory': 0x1AE, 'Factory': 0x1AF, 'Library': 0x1B3, 'Market': 0x1B4,
             'Temple': 0x1B5, 'Senate': 0x1B6, 'Tower': 0x1B7, 'Keep': 0x1B8}
UNITS = {'Citizen': 0x32, 'Scout': 0x45, 'Explorer': 0x47, 'Hoplites': 0x84, 'Phalanx': 0x85, 'Bowmen': 0xAA,
         'Archers': 0xAB, 'Horse Archer': 0xBB, 'Umpakati': 0x180, 'Takohs': 0x181}
ROOTS = {0x47: 0x45, 0x85: 0x84, 0xAB: 0xAA, 0x181: 0x45}      # Takohs stand in for the Scout
# name -> (type, line, level)
TECHS = {'Classical Age': (600, 'Age', 1), 'Written Word': (610, 'Science', 1), 'Mathematics': (611, 'Science', 2),
         'Barter': (620, 'Commerce', 1), 'Coinage': (621, 'Commerce', 2), 'City State': (630, 'Civic', 1),
         'The Art of War': (640, 'Military', 1),
         'Mercenaries': (641, 'Military', 2), 'Religion': (700, None, 0), 'Taxation': (701, None, 0),
         'Herbal Lore': (702, None, 0), 'Despotism': (800, None, 0)}
MILITARY_UNITS = ('Hoplites', 'Phalanx', 'Bowmen', 'Archers', 'Horse Archer', 'Scout', 'Explorer')
UNIQUE = {0x180: 0x84}                  # Umpakati: a unit of one nation, in place of Hoplites
ROOTS.update(UNIQUE)
STABLE_UNITS = (0xBB,)                  # the first of a line trained at a Stable; the others at a Barracks


def unit(oid, type='Citizen', x=20, y=20, idle=True, **more):
    return dict({'id': oid, 'type': type, 'type_index': UNITS[type], 'x': x, 'y': y, 'military': type != 'Citizen',
                 'hurt': False, 'idle': idle, 'orders': 0, 'inside': False, 'job': 'idle' if idle else 'other',
                 'at': None, 'target': None, 'goal': None, 'gathers': None, 'builds': None, 'group': None,
                 'born': oid, 'hp': 100, 'max_hp': 100}, **more)


def house(oid, name, x=20, y=20, city=0, built=True, queued=0, hp=100, room=None):
    return {'id': oid, 'type': name, 'type_index': BUILDINGS[name], 'x': x, 'y': y, 'city': city, 'built': built,
            'queued': queued, 'room': room, 'hp': hp, 'max_hp': 100, 'hurt': hp < 100}


def enemy(x, y, oid=50):
    return {'who': 2, 'id': oid, 'type': 'Hoplites', 'type_index': 0x84, 'x': x, 'y': y, 'military': True}


def view(t=0.0, units=(), buildings=(), pop=10, pop_cap=50, treasury=None, cities=1, per_min=None, enemies=(),
         age_index=0, **more):
    rich = {r: 500 for r in ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')}
    places = [{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 20, 'radius': 12},
              {'index': 1, 'name': 'Boston', 'tx': 80, 'ty': 80, 'radius': 12}]
    return View(t=t, frame=int(t * 15), paused=False, me=1, age='Ancient', age_index=age_index,
                treasury=dict(rich, **(treasury or {})), per_min=dict(per_min or {}), pop=pop, pop_cap=pop_cap,
                techs={}, units=list(units), buildings=list(buildings), cities=places[:cities], goods=[],
                caravan_max=None, enemies=list(enemies), events=[], **more)


def offer(name, kind='tech', ok=True, why=None, cost=None):
    index = TECHS[name][0] if name in TECHS else UNITS[name]
    return {'name': name, 'type': index, 'kind': kind, 'ok': ok, 'why': why,
            'cost': {'food': 60} if cost is None else cost}


class Ask(plan.Ask):
    def __init__(self):
        self.offers = {}            # building type name -> [entries]
        self.buildable = list(BUILDINGS)
        self.spots = {0: [(22, 22), (24, 24), (26, 26), (28, 28), (30, 30)], 1: [(82, 82), (84, 84)],
                      None: [(60, 20), (20, 60)]}       # for one more city
        self.far = {0: [(36, 20), (37, 21)], 1: [(96, 80)]}
        self.prices = {n: {'timber': 60} for n in BUILDINGS}
        self.prices.update({n: {'food': 40} for n in UNITS})
        self.states = {}            # technology name -> 'done' / 'under way'
        self.kinds = {}
        self.asked_sites = []

    def see(self, v):
        self.kinds = {b['id']: b['type'] for b in v.buildings}
        return v

    def queueable(self, building_id):
        return [dict(e) for e in self.offers.get(self.kinds.get(building_id), ())]

    def menu(self):
        return [{'name': n, 'type': BUILDINGS[n], 'ok': True, 'why': None, 'cost': {}} for n in self.buildable]

    def site(self, name, city_index, outside=False, skip=()):
        self.asked_sites.append((name, city_index, outside))
        spots = (self.far if outside else self.spots).get(city_index, ())
        return next((s for s in spots if s not in skip), None)

    def price(self, name, verb):
        got = self.prices.get(name)
        return None if got is None else dict(got)

    def resolve(self, name, verb):
        if verb == 'research':
            return TECHS.get(name, (None,))[0]
        return (BUILDINGS if verb == 'build' else UNITS).get(name)

    def research(self, name):
        return self.states.get(name, 'open') if name in TECHS else None

    def tech_line(self, type_index):
        return next(((line, level) for t, line, level in TECHS.values() if t == type_index and line), None)

    def line(self, type_index):
        return [type_index] + ([ROOTS[type_index]] if type_index in ROOTS else [])

    def root(self, type_index):
        return self.line(type_index)[-1]

    def makers(self, type_index):
        return tuple(BUILDINGS[n] for n in (('Stable', 'Auto Plant') if type_index in STABLE_UNITS else ('Barracks',)))


class Base(unittest.TestCase):
    def setUp(self):
        self.ask, self.memo = Ask(), {}

    def run_rule(self, name, v, **settings):
        self.ask.see(v)
        said = planrules.all_rules()[name](v, self.ask, settings, self.memo)
        self.memo.pop('replies', None)      # as the Book does after each run
        return said

    def args(self, said):
        return [w.args for w in said.wants]

    def reply(self, said, kind):
        self.memo['replies'] = [(w, kind) for w in said.wants]

    def play(self, name, at, seconds, kind, **settings):
        """The rule once a second against a game that answers `kind` to everything: (sends, the last Said)."""
        sent, said = [], None
        for t in range(seconds):
            said = self.run_rule(name, at(float(t)), **settings)
            sent += self.args(said)
            self.reply(said, kind)
        return sent, said


class BookBase(unittest.TestCase):
    def setUp(self):
        self.ask, self.book = Ask(), plan.Book(planrules.all_rules())

    def tick(self, v, kind='ok'):
        sends = self.book.tick(self.ask.see(v), self.ask)
        for s in sends:
            ids = s.want.args.get('ids') or []
            reply = {'ok': True, 'data': {'lines': [], 'sent': ids}} if kind == 'ok' else {'ok': False, 'error': kind}
            self.book.answered(s, reply, v)
        return [s.want.args for s in sends]
