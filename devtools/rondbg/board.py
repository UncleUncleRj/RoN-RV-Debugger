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


# -- the map in text and its key ---------------------------------------------------------------------------------------
MAX_COLS = 48
MAX_KEY = 25
MOVED_TILES = 5


def gametime(secs):
    secs = max(0, int(secs))
    return '%d:%02d' % (secs // 60, secs % 60)


def _dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _types(units):
    by = {}
    for u in units:
        by[u.get('type') or '?'] = by.get(u.get('type') or '?', 0) + 1
    return ', '.join('%d %s' % (c, t) for t, c in sorted(by.items(), key=lambda kv: (-kv[1], kv[0])))


def _fname(f):
    return '@' + f['name'] if f.get('group') else f['name']


def order_text(o):
    where = ' to (%s,%s)' % (o['x'], o['y']) if o.get('x') is not None and o.get('y') is not None else ''
    return '%s%s%s' % (o['verb'], where, ' on %s' % o['target'] if o.get('target') else '')


def defences(objs, enemies):
    """Enemy buildings that shoot (cities too), as known."""
    return [x for x in objs if x['who'] in enemies and x['kind'] == 'building' and (x.get('reach') or 0) > 0]


def _mark(x):
    """'[engine] ' for what only Matrix Vision shows, '' otherwise."""
    return '[engine] ' if not x.get('seen') and x.get('last_seen') is None and x.get('who') is not None and \
        not x.get('mine') else ''


def _known(x, t):
    out = ''
    if x.get('hp') is not None and x.get('max_hp') and x['hp'] < x['max_hp']:
        out += ', hp %d/%d' % (x['hp'], x['max_hp'])
    if x.get('last_seen') is not None:
        out += ', last seen %s' % gametime(x['last_seen'])
    return out


def _nearest(pos, fs):
    if not fs:
        return ''
    f = min(fs, key=lambda f: _dist(pos, f['centre']))
    return ', %d tiles from %s' % (round(_dist(pos, f['centre'])), _fname(f))


def render(objs, me, enemies, forces, bounds, around=None, radius=12, explored=None, prev=None, t=0.0, label=None):
    """The board in text. around: (x, y) for 1 char per tile (at most 48 across), None for the whole map scaled to
    48 columns; explored(x, y) -> bool with Matrix Vision off (None: no fog); prev: the last call's 'state' for the
    changes line. -> {'lines', 'map', 'key', 'state'}."""
    W, H = bounds
    if around is None:
        x0, y0, x1, y1 = 0, 0, W - 1, H - 1
    else:
        ax, ay = int(around[0]), int(around[1])
        r = max(1, int(radius))
        x0, y0, x1, y1 = ax - r, ay - r, ax + r, ay + r
    s = max(1, -(-(x1 - x0 + 1) // MAX_COLS), -(-(y1 - y0 + 1) // MAX_COLS))
    cols, rows = -(-(x1 - x0 + 1) // s), -(-(y1 - y0 + 1) // s)
    named = [f for f in forces if f.get('group')]
    digit = {}
    for n, f in enumerate(named, 1):
        for u in f['units']:
            digit[u['id']] = str(n) if n <= 9 else '+'
    for x in objs:
        x.setdefault('mine', x['who'] == me)
    defs = defences(objs, enemies)

    def char_of(x):
        if x['who'] == me:
            if x['kind'] == 'unit':
                return digit.get(x['id'], 'a' if x.get('military') else None)
            return 'C' if x.get('city') else 'B'
        if x['who'] not in enemies:
            return 'f'
        if x['kind'] == 'unit':
            return 'S' if x.get('military') else 'c'
        if x.get('city'):
            return 'X'
        return 'T' if (x.get('reach') or 0) > 0 else 'b'
    rank = {c: i for i, c in enumerate('123456789+SFTXCaBcbf')}
    cell = {}
    for x in objs:
        if not (x0 <= x['x'] < x1 + 1 and y0 <= x['y'] < y1 + 1):
            continue
        c = char_of(x)
        if c is None:
            continue
        k = (int((x['x'] - x0) // s), int((x['y'] - y0) // s))
        if k not in cell or rank[c] < rank[cell[k]]:
            cell[k] = c
    grid = []
    for j in range(rows):
        row = []
        for i in range(cols):
            if (i, j) in cell:
                row.append(cell[(i, j)])
                continue
            mx, my = x0 + i * s + s / 2.0, y0 + j * s + s / 2.0
            if s == 1:
                mx, my = x0 + i, y0 + j
            if any(_dist((mx, my), (d['x'], d['y'])) <= d['reach'] for d in defs):
                row.append(':')
            elif explored is not None and not explored(int(mx), int(my)):
                row.append(' ')
            else:
                row.append('.')
        grid.append('  ' + ''.join(row))
    scale = '1 char = 1 tile' if s == 1 else '1 char = %dx%d tiles' % (s, s)
    if around is None:
        head = 'board of the whole map (%dx%d tiles), %s, x across, y down' % (W, H, scale)
    else:
        head = 'board around %s (%d,%d), %s, x %d-%d across, y %d-%d down' % (
            label or '(%d,%d)' % (ax, ay), ax, ay, scale, x0, x1, y0, y1)
    legend = ('you: 1-9 your groups (key), a other units, C city, B building; enemy: S soldiers, T defence, X city, '
              'c civilians, b building; f allies; : in reach of an enemy defence, . ground' +
              (', blank: unexplored' if explored is not None else ''))

    def inside(p):
        return x0 <= p[0] < x1 + 1 and y0 <= p[1] < y1 + 1
    key = []
    for d in sorted(defs, key=lambda d: (not inside((d['x'], d['y'])),
                                         min([_dist((d['x'], d['y']), f['centre']) for f in forces] or [0]))):
        if around is not None and not inside((d['x'], d['y'])):
            continue
        key.append('%s%s %s %d:%d (%d,%d) reach %d+%s%s' % (
            _mark(d), 'X' if d.get('city') else 'T', d['type'], d['who'], d['id'], d['x'], d['y'], int(d['reach']),
            _nearest((d['x'], d['y']), forces), _known(d, t)))
    foes = [x for x in objs if x['who'] in enemies and x['kind'] == 'unit' and x.get('military')]
    for c in clusters(foes, 6.0):
        p = centre(c)
        if around is not None and not inside(p):
            continue
        key.append('%sS %d %s around (%d,%d)%s' % (_mark(c[0]), len(c), _types(c), round(p[0]), round(p[1]),
                                                     _nearest(p, forces)))
    for n, f in enumerate(named, 1):
        key.append('%s %s: %d (%s) around (%d,%d)%s%s' % (
            n if n <= 9 else '+', _fname(f), len(f['units']), _types(f['units']), round(f['centre'][0]),
            round(f['centre'][1]), '' if around is None or inside(f['centre']) else ' (off the map shown)',
            ', last order ' + order_text(f['order']) if f.get('order') else ''))
    for f in forces:
        if not f.get('group') and (around is None or inside(f['centre'])):
            key.append('a other units: %d (%s) around (%d,%d)' % (len(f['units']), _types(f['units']),
                                                                   round(f['centre'][0]), round(f['centre'][1])))
    if len(key) > MAX_KEY:
        more = len(key) - (MAX_KEY - 1)
        key = key[:MAX_KEY - 1] + ['... %d more (board around=x,y shows a part)' % more]
    state = {'t': t, 'enemy': {(x['who'], x['id']): (x['kind'], x['type'], x.get('city'), (x.get('reach') or 0) > 0)
                               for x in objs if x['who'] in enemies and x['kind'] == 'building'},
             'own': {}, 'forces': {_fname(f): f['centre'] for f in named}}
    for x in objs:
        if x['who'] == me and x['kind'] == 'unit':
            state['own'][x.get('type') or '?'] = state['own'].get(x.get('type') or '?', 0) + 1
    lines = [head, legend] + grid + ['key: ' + key[0] if key else 'key: (nothing to name)'] + \
        ['     ' + k for k in key[1:]]
    if prev is not None:
        lines.append('changes since %s ago: %s' % (gametime(t - prev.get('t', t)), changes(prev, state)))
    return {'lines': lines, 'map': grid, 'key': key, 'state': state}


def changes(prev, now):
    """What changed between two render states: new enemy buildings (defences first), enemy buildings gone, your units
    lost by type, your groups that moved more than MOVED_TILES."""
    out = []
    new = [k for k in now['enemy'] if k not in prev['enemy']]
    new.sort(key=lambda k: (not now['enemy'][k][3] or now['enemy'][k][2], not now['enemy'][k][2], k))
    out += ['spotted %s %d:%d' % (now['enemy'][k][1], k[0], k[1]) for k in new]
    out += ['%s %d:%d gone' % (prev['enemy'][k][1], k[0], k[1]) for k in prev['enemy'] if k not in now['enemy']]
    for typ, n in sorted(prev['own'].items()):
        lost = n - now['own'].get(typ, 0)
        if lost > 0:
            out.append('your %s x%d lost' % (typ, lost))
    for name, c in now['forces'].items():
        p = prev['forces'].get(name)
        if p and _dist(p, c) > MOVED_TILES:
            out.append('%s moved %d tiles' % (name, round(_dist(p, c))))
    if len(out) > 8:
        out = out[:8] + ['%d more' % (len(out) - 8)]
    return ', '.join(out) if out else 'none'
