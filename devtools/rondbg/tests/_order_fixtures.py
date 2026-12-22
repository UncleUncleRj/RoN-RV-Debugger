"""Shared by the order tests (test_orders.py, test_order_op.py) and the Wire play tests that import from it: a fake
game world (objects, sight, types, the map), a fake game and Atlas, and daemon(), a Daemon whose world reads are
patched to them."""
import sys
from collections import namedtuple
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import orders  # noqa: E402
from symbols import Symbols  # noqa: E402


S = Symbols.load(MAP)


P = PdbTypes.load(PDB)


ME = 1                  # the player the tests play


# (name, kind) -> type index, for FakeWorld's type lookups
TYPES = {('Citizen', 'unit'): 0x32, ('Hoplite', 'unit'): 0x40, ('Barracks', 'building'): 0x1A0,
         ('Farm', 'building'): 0x1A5, ('Bronze Working', 'tech'): 0x230}


def obj(who, oid, kind=None, x=10, y=10, military=True, name='Hoplite'):
    """One object as the world reads it; ids from 2000 up are buildings unless kind says otherwise."""
    kind = kind or ('building' if oid >= 2000 else 'unit')
    return {'who': who, 'id': oid, 'kind': kind, 'x': x, 'y': y, 'military': military and kind == 'unit',
            'type': name, 'type_index': {'Citizen': 0x32}.get(name, 0x60)}


class FakeWorld:
    """What plan() asks the game: objects by (player, id), sight, type names, the map, the placement check."""
    def __init__(self, objects=(), seen=(), insight=True, blocked=(0, 'BLOCKED_NONE'), tiles=(100, 100),
                 friends=()):
        self.objects = {(o['who'], o['id']): o for o in objects}
        self.friends = set(friends)
        self.seen = set(seen)
        self.insight = insight
        self.blocked_verdict = blocked
        self.tiles = tiles
        self.asked = []

    def object(self, who, oid):
        return self.objects.get((who, oid))

    def is_enemy(self, who):
        return who != ME and who not in self.friends

    def is_ally(self, who):
        return who != ME and who in self.friends

    def built(self, who, oid):
        return self.objects[(who, oid)].get('built', True)

    def sees(self, who, oid):
        self.asked.append((who, oid))
        return (who, oid) in self.seen

    def type_index(self, name, kind):
        for (n, k), i in TYPES.items():
            if n.lower() == str(name).lower():
                if k != kind:
                    raise ValueError('%s is not a %s type' % (name, kind))
                return i
        raise ValueError('no %s type named %r' % (kind, name))

    def type_name(self, index):
        return {i: n for (n, _k), i in TYPES.items()}.get(index)

    def map_tiles(self):
        return self.tiles

    def blocked(self, index, x, y):
        return self.blocked_verdict

    def own_building_at(self, x, y):
        # the same choice as GameWorld (orders.nearest_gathering, its radius); takes gatherers: the 'gathers' flag
        own = [o for o in self.objects.values() if o['who'] == ME and o['kind'] == 'building']
        return orders.nearest_gathering(own, x, y, lambda b: b.get('gathers', False))


# Your objects: soldiers 1 and 2, Citizen 3, a Barracks, a Farm that takes gatherers and two Houses.
OWN = [obj(ME, 1), obj(ME, 2), obj(ME, 3, military=False, name='Citizen'), obj(ME, 2000, name='Barracks'),
       dict(obj(ME, 2001, x=20, y=20, name='Farm'), gathers=True), obj(ME, 2002, x=19, y=21, name='House'),
       obj(ME, 2004, x=60, y=60, name='House')]


# Player 2's: a soldier and a Barracks.
ENEMY = [obj(2, 5, x=30, y=30), obj(2, 2003, x=40, y=40, name='Barracks')]


def world(**kw):
    """A FakeWorld holding OWN and ENEMY."""
    return FakeWorld(OWN + ENEMY, **kw)


class FakeRpc:
    """The game's rpc status: in a match, playing, online when mp."""
    def __init__(self, mp=False):
        self.mp = mp

    def status(self):
        return {'mp': self.mp, 'playing': True, 'frame': 900, 'paused': False, 'pumpCalls': 1}


class FakeGame:
    """A running game whose 'order' job sends every id (or refuses with `refuse`) and records each job."""
    def __init__(self, mp=False, refuse=None):
        self.rpc = FakeRpc(mp)
        self.altered = []
        self.info = {}
        self.jobs = []
        self.pid = 3
        self.run = None
        self.owned = True
        self.refuse = refuse
        self.sym = S

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'order':
            if self.refuse:
                return {'ok': False, 'frame': 901, 'accepted': False, 'refused': self.refuse, 'sent': [],
                        'dropped': []}
            return {'ok': True, 'frame': 901, 'accepted': True, 'grew': 27, 'sent': list(args['ids']),
                    'dropped': []}
        return {'ret': 1, 'lines': ['ok'], 'frame': 901}


Fn = namedtuple('Fn', 'name params')


class FakeAtlas:
    """The Atlas: every script function takes (player, unit, x, y); no near names."""
    def script_function(self, name):
        return Fn(name, ['player', 'unit', 'x', 'y'])

    def near_functions(self, name):
        return []


def daemon(game, sight='insight', play='wire', w=None):
    """A Daemon on `game` whose player, world, reads, units, Atlas and settle are fakes. The patches are started
    here and kept in d._patches; the caller stops them."""
    d = Daemon(sym=S, types=P)
    d.game = game
    d.play_mode, d.sight = play, sight
    w = w or world(insight=sight == 'insight')
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: ME),
               mock.patch.object(Daemon, '_order_world', lambda self, g, me, insight: w),
               mock.patch.object(Daemon, '_order_reads', lambda self, g, me, jobs, before=None: []),
               mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(o) for o in OWN + ENEMY
                                                                             if o['who'] == who and
                                                                             o['kind'] == 'unit']),
               mock.patch.object(Daemon, 'atlas', lambda self: FakeAtlas()),
               mock.patch.object(Daemon, '_settle', staticmethod(lambda g, passes=4, limit_s=0.5: None))]
    for p in patches:
        p.start()
    d._patches = patches
    return d
