"""planfight: which of the units in a view are an army, and which of the enemy's to attack first: what the rules
`defend` and `focus` (planrules_fight.py) share.

Pure: units are a plan.View's, `cat` being the unit category (TypeData::cat, board.CAT_WORDS); one that is not known
goes by `military` alone.
"""
import math

import roster
from board import SCOUTS
from units import FIRST_BUILDING_ID

CAVALRY, ARMOR, ARTILLERY = 1, 2, 3
SUPPORT = (4, 5)                        # generals and heroes; and the Supply Wagons, among the civilians
LAND = (0, 1, 2, 3)
CIVILIANS = ('Scholar', 'Caravan', 'Armed Caravan', 'Merchant', 'Armed Merchant', 'Fur Trapper', 'Spy')
HARMLESS = ('Scout', 'Explorer')        # of an enemy: they look, and are not worth an army
AIR_ONLY = 'Anti-Aircraft'              # what types that hit nothing on the ground are named for
TEAM = 6                                # soldiers sent at one target


def support(u):
    """Whether it is a general, a hero or a Supply Wagon."""
    return u.get('cat') in SUPPORT and u['type'] not in CIVILIANS and not roster.is_citizen(u)


def _on_land(u):
    return u['id'] < FIRST_BUILDING_ID and (support(u) or bool(u['military']) and
                                            (u.get('cat') in LAND or u.get('cat') in (None, -1)))


def hostile(e):
    """Whether an enemy's unit belongs to an army on land: no aircraft, ship, building, Scout or civilian."""
    return _on_land(e) and e['type'] not in HARMLESS


def fighter(u):
    """Whether one of your units may be sent to fight on land. The Senator and other generals go with the rest;
    Scouts and Commandos do not."""
    return _on_land(u) and u['type'] not in SCOUTS and not u.get('inside') and not u['type'].startswith(AIR_ONLY)


def rank(e, defending):
    """The turn in which an enemy is attacked, 0 first. For a city their artillery goes first, for it is what brings
    the city down; then, and first of all in an attack, their generals and Supply Wagons."""
    if defending and e.get('cat') == ARTILLERY:
        return 0
    return (1 if defending else 0) if support(e) else 2


def tile(o):
    return o['x'], o['y']


def distance(a, b):
    return math.dist(tile(a), tile(b))


def teams(mine, foes, before, defending):
    """{unit id: the foe it attacks}. foes: enemies by (player, id); before: unit id -> the key it was sent at last. One
    that is still there is kept, so nobody runs to and fro. The others go to the foes in the order of rank(), TEAM to
    each and the nearest first; who is left over then joins the attack on the nearest."""
    out = {u['id']: before[u['id']] for u in mine if before.get(u['id']) in foes}
    left = [u for u in mine if u['id'] not in out]
    if not left or not foes:
        return out
    middle = {'x': sum(u['x'] for u in mine) / len(mine), 'y': sum(u['y'] for u in mine) / len(mine)}
    for key in sorted(foes, key=lambda k: (rank(foes[k], defending), distance(foes[k], middle), k)):
        left.sort(key=lambda u: (distance(u, foes[key]), u['id']))
        room = max(TEAM - sum(k == key for k in out.values()), 0)
        out.update((u['id'], key) for u in left[:room])
        left = left[room:]
    out.update((u['id'], min(foes, key=lambda k: (distance(u, foes[k]), k))) for u in left)
    return out


def guards(memo):
    """The units that defend a city now, of the memo of `defend`."""
    return {i for f in memo.get('fights', {}).values() for i in f.mine}
