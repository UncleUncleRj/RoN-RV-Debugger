"""cityspots: where the next city should go: the tiles to ask the game's placement check about, and the free ones ranked
by what their circle would hold: a forest, a mountain and open ground for Farms, not far from a city of yours.

Pure. Everything is looked at on one grid of the map, a tile in GRID each way. Asked by mapops.py: for `sites`, and for an
order or the rule `cities`, which name no tile.
"""
import math

import tiles

GRID = 4
NEAREST = 10            # tiles past a city's circle: the game lets no city stand closer
FARTHEST = 46           # tiles past it: beyond that the Citizens walk too long
FOREST = 60             # tiles of forest that serve two camps: more is worth nothing more
MOUNTAIN = 60           # and of mountain, for Mines
OPEN = 600              # tiles of open ground: five Farms and the city's buildings
MOST = {'forest': FOREST, 'mountain': MOUNTAIN, 'open': OPEN}
WORTH = 2.0             # what each of the three counts, when a circle has the most of it
LACKING = 1.5           # times that for a forest or a mountain none of your cities has
FAR = 1.0               # what the farthest spot loses against the nearest


def _grid(low, high, most):
    """The grid's numbers from low to high on a map `most` wide."""
    return range(max(0, math.ceil(low / GRID) * GRID), min(most, high + 1), GRID)


def candidates(own, size):
    """{tile: how far past the circle of the nearest of your cities it is} of the grid's tiles where one more may
    stand."""
    out = {}
    for c in own:
        reach = c['radius'] + FARTHEST
        for y in _grid(c['ty'] - reach, c['ty'] + reach, size[1]):
            for x in _grid(c['tx'] - reach, c['tx'] + reach, size[0]):
                past = tiles.vector_dist(x - c['tx'], y - c['ty']) - c['radius']
                if past <= FARTHEST:
                    out[x, y] = min(past, out.get((x, y), past))
    return {t: past for t, past in out.items() if past >= NEAREST}


def _circle(x, y, radius):
    x, y = x // GRID * GRID, y // GRID * GRID
    return [(i, j) for j in range(y - radius // GRID * GRID, y + radius + 1, GRID)
            for i in range(x - radius // GRID * GRID, x + radius + 1, GRID) if tiles.vector_dist(i - x, j - y) <= radius]


def looked_at(spots, own, size):
    """The grid's tiles rank() reads the masks of."""
    radius = _radius(own)
    found = {t for x, y in spots for t in _circle(x, y, radius)}
    found.update(t for c in own for t in _circle(c['tx'], c['ty'], c['radius']))
    return {(x, y) for x, y in found if 0 <= x < size[0] and 0 <= y < size[1]}


def _radius(own):
    return min(c['radius'] for c in own)


def ground(mask):
    """What a tile is to a city: 'forest', 'mountain', 'open', or None: a cliff, water, a road or a building."""
    if tiles.is_tree(mask):
        return 'forest'
    if tiles.is_mountain(mask):
        return 'mountain'
    return None if mask & 0x33 else 'open'


def _holds(grounds, x, y, radius):
    """About how many tiles of each ground a circle holds."""
    out = dict.fromkeys(MOST, 0)
    for t in _circle(x, y, radius):
        kind = grounds.get(t)
        if kind:
            out[kind] += GRID * GRID
    return out


def rank(free, past, grounds, own):
    """free: the tiles where a city can stand; past: candidates(); grounds: {tile: ground()} of those of looked_at()
    you know. -> [{'tile', 'dist' (to your nearest city), 'near' (its worth), 'holds'}], best first."""
    have = [_holds(grounds, c['tx'], c['ty'], c['radius']) for c in own]
    worth = {k: WORTH * (LACKING if k != 'open' and all(h[k] < most / 4 for h in have) else 1)
             for k, most in MOST.items()}
    out = []
    for x, y in free:
        held = _holds(grounds, x, y, _radius(own))
        near = sum(worth[k] * min(held[k] / most, 1) for k, most in MOST.items()) - FAR * past[x, y] / FARTHEST
        out.append({'tile': (x, y), 'dist': min(tiles.vector_dist(x - c['tx'], y - c['ty']) for c in own),
                    'near': round(near, 2), 'holds': held})
    return sorted(out, key=lambda s: (-s['near'], s['dist'], s['tile'][1], s['tile'][0]))


def says(spot):
    """'forest 48, no mountain, open ground 700': what a city's circle there would hold, in tiles."""
    names = {'forest': 'forest', 'mountain': 'mountain', 'open': 'open ground'}
    return ', '.join('%s %d' % (name, spot['holds'][k]) if spot['holds'][k] else 'no ' + name
                     for k, name in names.items())
