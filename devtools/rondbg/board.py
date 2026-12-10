"""The board: what is where on the battlefield, for the agent (docs/board.md).

Pure functions, no game reads (boardops.py reads the game and keeps the snapshot): the make-up names of groups,
the player's memory of what it saw, the forces, the map in text, the digest rules and the way warning.
"""

# The unit category (TypeData::cat, type +0x14; CAT in unitrules.xml) -> the word of a group's make-up name. The
# game names its own control groups the same way (HotKeyGroupOut::update_name 0x007152F0; Atlas hotkeys.html,
# "Group names and upkeep"): 0 Infantry, 1 Cavalry, 2 Armor, 3 Artillery, 4 and 5 Support, 6 and 7 Fleet, 8 Air
# Force; "Army" and "Expeditionary Force" for mixed groups. The words are the person's (2026-12-09).
CAT_WORDS = {0: 'infantry', 1: 'cavalry', 2: 'armor', 3: 'artillery', 4: 'support', 5: 'support',
             6: 'mixed-navy', 7: 'mixed-navy', 8: 'air'}
SHIPS = (6, 7)
MIXED, EXPEDITION = 'mixed-army', 'mixed-expedition'


def makeup_word(cats):
    """The make-up word for a group of units with these categories, by the game's rule: the category most members
    share (ties: the lower category); "Army" when it is Infantry or Cavalry and the second most common has at least
    half as many members, "Expeditionary Force" instead when any member is a ship; Armor or Artillery with a ship is
    an Expeditionary Force too."""
    counts = {}
    for c in cats:
        counts[c] = counts.get(c, 0) + 1
    if not counts:
        return MIXED
    order = sorted(counts, key=lambda c: (-counts[c], c))
    lead = order[0]
    ship = any(c in SHIPS for c in counts)
    if lead in (0, 1) and len(order) > 1 and counts[order[1]] * 2 >= counts[lead] and \
            not (lead in SHIPS and order[1] in SHIPS):
        return EXPEDITION if ship else MIXED
    if lead in (2, 3) and ship:
        return EXPEDITION
    return CAT_WORDS.get(lead, MIXED)


def next_name(word, taken):
    """word-N with the lowest N from 1 that is not taken."""
    n = 1
    while '%s-%d' % (word, n) in taken:
        n += 1
    return '%s-%d' % (word, n)


# -- the snapshot: every object, and the player's view of them ---------------------------------------------------------
SCOUTS = ('Scout', 'Explorer', 'Commando', 'Special Forces')     # the scout line: no force, no camera follow
UNIT_MEMORY_S = 60                                               # a unit seen stays this long (game seconds)


def reach(info):
    """A shooting building's reach in tiles from its centre: the type's maximum range (RANGE in the rules, type
    +0x1FC) plus half its footprint ((x_size + y_size) / 4, as the game's range circle adds it: Atlas combat.html,
    "Range circles"); the game's bonuses (garrison, nation) come on top. 0 for what does not shoot."""
    if not info or (info.get('range') or 0) <= 0:
        return 0.0
    return float(info['range']) + ((info.get('xs') or 0) + (info.get('ys') or 0)) / 4.0


def _k(x):
    return (x['who'], x['id'])


class Memory:
    """What the player saw (Matrix Vision off): a building once seen stays, as last seen, until its ground is in
    sight and it is not there; a unit stays UNIT_MEMORY_S game seconds after it was last seen, where it was seen.
    Nothing never seen is ever in it."""

    def __init__(self):
        self.objs = {}

    def update(self, others, seen, in_sight, t):
        """others: the other players' objects now; seen: {(who, id): seen now}; in_sight: {(x, y): in sight now}
        for the remembered buildings' tiles (tiles()); t: game seconds."""
        for x in others:
            if seen.get(_k(x)):
                self.objs[_k(x)] = dict(x, seen=False, last_seen=t)
        for k, x in list(self.objs.items()):
            if seen.get(k):
                continue
            if x['kind'] == 'building':
                if in_sight.get((int(x['x']), int(x['y']))):
                    del self.objs[k]
            elif t - x['last_seen'] > UNIT_MEMORY_S:
                del self.objs[k]

    def known(self, t):
        """The remembered objects not seen at t, each with 'last_seen'."""
        return [dict(x) for x in self.objs.values() if x['last_seen'] < t]

    def tiles(self):
        """The remembered buildings' tiles: ask whether they are in sight before the next update."""
        return sorted({(int(x['x']), int(x['y'])) for x in self.objs.values() if x['kind'] == 'building'})


def make_snapshot(me, t, frame, bounds, own, others, seen, memory, enemies, cities):
    """One scan's board. own / others: object dicts; seen: {(who, id): seen now}; memory: a Memory the caller has
    updated for this scan; enemies: player numbers at war with you; cities: {(who, id)} of city buildings.
    -> {'me', 't', 'frame', 'bounds', 'enemies', 'engine': every object (the unseen 'seen': False), 'insight': yours,
    those seen now and the remembered}."""
    def mark(x, seen_now):
        return dict(x, seen=seen_now, last_seen=x.get('last_seen'), city=bool(x.get('city')) or _k(x) in cities)
    mine = [mark(x, True) for x in own]
    theirs = [mark(x, bool(seen.get(_k(x)))) for x in others]
    remembered = [mark(x, False) for x in memory.known(t)]
    return {'me': me, 't': t, 'frame': frame, 'bounds': bounds, 'enemies': set(enemies),
            'engine': mine + theirs, 'insight': mine + [x for x in theirs if x['seen']] + remembered}


def view(snap, sight):
    """The objects as the switch lets the agent know them: 'engine' (Matrix Vision on) all; anything else the
    player's own view (fail closed)."""
    return list(snap['engine'] if sight == 'engine' else snap['insight'])


# -- forces ------------------------------------------------------------------------------------------------------------
def centre(units):
    return (sum(u['x'] for u in units) / len(units), sum(u['y'] for u in units) / len(units))


def clusters(units, gap=4.0):
    """Single-link clusters: units within gap tiles of another unit of the cluster."""
    units = list(units)
    parent = list(range(len(units)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    cells = {}
    for i, u in enumerate(units):
        cells.setdefault((int(u['x'] // gap), int(u['y'] // gap)), []).append(i)
    g2 = gap * gap
    for (cx, cy), idx in cells.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in cells.get((cx + dx, cy + dy), ()):
                    for i in idx:
                        if i < j and (units[i]['x'] - units[j]['x']) ** 2 + (units[i]['y'] - units[j]['y']) ** 2 <= g2:
                            parent[root(i)] = root(j)
    out = {}
    for i, u in enumerate(units):
        out.setdefault(root(i), []).append(u)
    return sorted(out.values(), key=lambda c: (-len(c), min(u['id'] for u in c)))


def forces(objs, me, groups, orders):
    """Your forces: each named group with living units (any of yours: groups are the agent's), then your other
    military units (not the scout line) clustered, each 'other units'. -> [{'name', 'units', 'centre', 'order',
    'group'}]."""
    mine = {x['id']: x for x in objs if x['who'] == me and x['kind'] == 'unit'}
    out, grouped = [], set()
    for name in sorted(groups):
        live = [mine[i] for i in groups[name] if i in mine]
        if not live:
            continue
        grouped.update(u['id'] for u in live)
        out.append({'name': name, 'units': live, 'centre': centre(live), 'order': (orders or {}).get(name),
                    'group': True})
    rest = [u for u in mine.values() if u['id'] not in grouped and u.get('military') and u.get('type') not in SCOUTS]
    for c in clusters(rest):
        out.append({'name': 'other units', 'units': c, 'centre': centre(c), 'order': None, 'group': False})
    return out
