"""planshared: what the pack's building, technology and unit rules share beyond planrule.py: the queues they have
filled, what finished buildings offer, and the enemy a worker is kept from.

Pure, as planrule.py.
"""
from board import SCOUTS
from planrule import QUEUED, SENT_S
from planwords import ViewError

NEAR_ENEMY = 10         # tiles: no worker is sent this near an enemy in sight
AIR = 8                 # the unit category of aircraft (board.CAT_WORDS)


# -- queues ---------------------------------------------------------------------------------------------------------------
def queue_sent(memo, t, building, name):
    """A unit the game took into a queue: the View holds a queue's length, not what is in it."""
    memo.setdefault('queued', {}).setdefault(building, []).append((name, t))


def queued(memo, view):
    """{building id: [name]} of what this rule queued and is still there; the oldest leave first."""
    lengths = {b['id']: b['queued'] for b in view.buildings}
    out = {}
    for building, entries in list(memo.get('queued', {}).items()):
        over = len(entries) - lengths.get(building, 0)
        while over > 0 and entries and view.t - entries[0][1] >= SENT_S:
            entries.pop(0)
            over -= 1
        if building not in lengths or not entries:
            del memo['queued'][building]
        else:
            out[building] = [name for name, _t in entries]
    return out


def load(view, mine, building):
    """How many wait in one of your buildings, what was just sent counted."""
    return max(building['queued'], len(mine.get(building['id'], ())))


def open_queues(view, mine, buildings):
    """Those of the buildings with room in the queue, the shortest first."""
    return sorted((b for b in buildings if load(view, mine, b) < QUEUED), key=lambda b: (load(view, mine, b), b['id']))


# -- what finished buildings offer ----------------------------------------------------------------------------------------
def offers(view, ask, leave_out=()):
    """[(entry, buildings)] of everything the finished buildings offer, each building type asked once (its building
    with the shortest queue that can be read). buildings: all of that type. leave_out: building type names."""
    kinds = {}
    for b in view.buildings:
        if b['built'] is not False and b['type'] not in leave_out:
            kinds.setdefault(b['type'], []).append(b)
    out, unread, asked = [], None, False
    for buildings in kinds.values():
        for b in sorted(buildings, key=lambda b: (b['queued'], b['id'])):
            try:
                entries = ask.queueable(b['id'])
            except ViewError as e:
                unread = e
                continue
            asked = True
            out += [(entry, buildings) for entry in entries]
            break
    if unread and not asked:
        raise unread
    return out



def slug(name):
    """A city's name as part of a group's name."""
    return ''.join(c if c.isalnum() and c.isascii() else '-' for c in name.lower()).strip('-') or 'city'


# -- the enemy ------------------------------------------------------------------------------------------------------------
def threatened(view, x, y):
    """Whether an enemy that could kill a worker there is near the tile: a soldier or an armed building. Aircraft do
    not count: they come and go, and work would never go on."""
    return any(e['military'] and e.get('cat') != AIR and e['type'] not in SCOUTS and
               max(abs(e['x'] - x), abs(e['y'] - y)) <= NEAR_ENEMY for e in view.enemies)


def near_enemy(view, x, y):
    """Whether an enemy the player can see is near the tile."""
    return any(max(abs(e['x'] - x), abs(e['y'] - y)) <= NEAR_ENEMY for e in view.enemies)
