"""What is on one map tile, read from the game's own grids: terrain, territory, the city, the objects there and
whether a building could be placed (read-only; the daemon's 'tile' op, PlayOps.op_tile).

The world (GameAccess::world, a reference to World at 0x00C097E8; WorldData::log_data names the header):
+0x00 / +0x04 blocks across and down (a block is 4 x 4 tiles), +0x18 / +0x1C tiles across and down,
+0x134 the block records (WData, 0x1C bytes, row by row), +0x138 a 16-bit mask per tile (row by row).

WData (rise.pdb): +0x00 flags (FLAG_*), +0x02 land (the LANDS index), +0x04 region, +0x08 / +0x0A down /
down_who (the first object in the block: its id and player; -2 in down means down_who is a goods index),
+0x0D goods, +0x0F who (the territory owner, leader index from 0, -1 none; World::compute_reg_territory
writes it, ScenarioFuncSet::territory_owner returns it + 1), +0x10 who2 (the runner-up claim), +0x11 blocked.

Objects in a block: a list through ObjectData +0x2C down / +0x2E down_who (ObjectsData::find_any_building_at
walks the block and its eight neighbours). A building covers ObjectTypeData +0x234 x_size by +0x238 y_size tiles,
its first tile being its centre tile - size / 2 (the same walk). Positions: SubObjectData +0x10 / +0x14, world
units XORed with 0x63637, 192 to a tile.

Cities: per player p, [cities + 0x10 + 0x1C p] holds CityData pointers, [leader p + 0x408] (city_mark) of them.
CityData +0x04 flags (bit 0 live), +0x08 o (the city building's id), +0x0C / +0x10 x, y (plain world units),
+0x5E who, +0x90 name (String). ObjectsData::find_city_at: the player's live city nearest to the tile
(vector_dist in tiles) whose radius (CityData::get_radius) reaches it, the later one on a tie; only where the
tile has MASK_CITY and its owner is the player, an ally or nobody (WorldData::is_city_at).
"""
import struct

from units import FIRST_BUILDING_ID

WORLD_REF = 0x00C06188         # GameAccess::world (a reference)
OBJECTS_REF = 0x00C0618C       # GameAccess::objects (a reference)
OBJECTS_VA = 0x00C0AB70        # objects: ObjectsData +0x1FC find_dist, +0x200 find_who (scratch the finds write)
GOODS_VA = 0x00C0A0E0          # goods: the array at +0x10, objects +0x154 (good_mark) of them
CITIES_VA = 0x00C09960         # cities
LEADERS_VA, LEADER_BYTES, LEAD_CITY_MARK = 0x00E3A390, 0x6EEC, 0x408
BUILDTYPES_REF = 0x00C0AAA0    # buildtypes + 0x10: BuildTypeData* by type index
CONSOLE_REF = 0x00C06210       # MiscAccess::console; Console +0x320 / +0x324 cursor_x / cursor_y (tiles)
TERRAIN_REF = 0x00C06218       # MiscAccess::terrain
CURSOR_OFF = 0x320
FN = {'find_cam_vec': 0x007C63A0, 'convert': 0x00874840, 'get_radius': 0x00738410, 'blocked_site': 0x00636A50}
BUILD_FIRST, BUILD_LAST = 0x19E, 0x21E   # TypeData::is_build_type

POS_XOR = 0x63637
PER_TILE = 192
W_XS, W_YS, W_TXS, W_TYS, W_WDATA, W_TMASK = 0x00, 0x04, 0x18, 0x1C, 0x134, 0x138
WD = 0x1C
O_FLAGS, O_WHO, O_X, O_Y, O_TYPE, O_DOWN, O_DOWN_WHO = 0x08, 0x09, 0x10, 0x14, 0x18, 0x2C, 0x2E
T_INDEX, T_XSIZE, T_YSIZE = 0x04, 0x234, 0x238
C_FLAGS, C_O, C_X, C_Y, C_WHO, C_NAME = 0x04, 0x08, 0x0C, 0x10, 0x5E, 0x90
LANDS = ('Land', 'Sandy', 'Ocean', 'Coast', 'Forest', 'Mountains', 'Rocks', 'Oil', 'Cliffs')   # rules.xml <LANDS>
FLAGS = ((0x8000, 'goody'), (0x4000, 'building'), (0x1000, 'river'), (0x800, 'oil'), (0x100, 'half land'),
         (0x80, 'road'), (0x40, 'cliff'), (0x20, 'forest'), (0x10, 'mountain'), (0x8, 'rocks'), (0x4, 'coast'),
         (0x1, 'resource'))
MASK_LOW = {0: None, 1: 'cliff', 2: 'mountain', 3: 'building'}            # mask & 0x03
MASK_SURFACE = {0: None, 0x10: 'road', 0x20: 'water', 0x30: 'tree'}       # mask & 0x30
MASK_BITS = ((0x80, 'foundation'), (0x40, 'second foundation'), (0x100, 'city radius'), (0x200, 'resource'),
             (0x400, 'coastal water'), (0x800, 'river'), (0x1000, 'gathered from'), (0x2000, 'beside a dock'),
             (0x4000, 'blocked'))
BLOCKED = ('BLOCKED_NONE', 'BLOCKED_BUILDING', 'BLOCKED_MOUNTAIN', 'BLOCKED_ROCK', 'BLOCKED_RUINS',
           'BLOCKED_NO_OIL', 'BLOCKED_FOREST', 'BLOCKED_RARE', 'BLOCKED_NEARBY', 'BLOCKED_NO_RESOURCES',
           'BLOCKED_NO_FOREST', 'BLOCKED_FOREST_TAKEN', 'BLOCKED_NO_MOUNTAIN', 'BLOCKED_MOUNTAIN_TAKEN',
           'BLOCKED_WATER', 'BLOCKED_LAND', 'BLOCKED_DOCKLAND', 'BLOCKED_DOCKWATER', 'BLOCKED_DOCKTERR',
           'BLOCKED_CITY_RADIUS', 'BLOCKED_CITY_DISTANCE', 'BLOCKED_FORT_DISTANCE', 'BLOCKED_FORT_CITY_DISTANCE',
           'BLOCKED_TERRITORY', 'BLOCKED_ENEMY_TERRITORY', 'BLOCKED_ENEMY_TERRITORY2', 'BLOCKED_NEUTRAL_TERRITORY',
           'BLOCKED_PEACEFUL_TERRITORY', 'BLOCKED_COLONIZE', 'BLOCKED_PORT_CITY', 'BLOCKED_PORT_FORT',
           'BLOCKED_OUTSIDE_RADIUS', 'BLOCKED_OUTSIDE_TOWN', 'BLOCKED_RAZING_TOWN', 'BLOCKED_OFF_MAP',
           'BLOCKED_UNSEEN', 'BLOCKED_SEEN', 'BLOCKED_ROAD', 'BLOCKED_NEED_ROAD', 'BLOCKED_ONE', 'BLOCKED_ONE_OTHER',
           'BLOCKED_FARM', 'BLOCKED_WONDER', 'BLOCKED_NEED_WALL', 'BLOCKED_RIVER', 'BLOCKED_LOST_CITY',
           'BLOCKED_CANT_TRANSPORT')                                        # rise.pdb enum BlockIndex
MAX_CHAIN = 4000


def _u16(b, o=0):
    return struct.unpack_from('<H', b, o)[0]


def _i16(b, o=0):
    return struct.unpack_from('<h', b, o)[0]


def _u32(b, o=0):
    return struct.unpack_from('<I', b, o)[0]


def _i32(b, o=0):
    return struct.unpack_from('<i', b, o)[0]


def _s8(v):
    return v - 256 if v >= 128 else v


def blocked_name(code):
    """A placement verdict (BlockIndex) by its enum name."""
    return BLOCKED[code] if 0 <= code < len(BLOCKED) else 'BlockIndex %d' % code


def vector_dist(dx, dy):
    """vector_dist(int,int) 0x0046CFF0: the game's integer distance estimate."""
    a, b = abs(dx), abs(dy)
    if b < a:
        if a == 0:
            return 0
        return (b + a * 2) >> 1 if b > 59999 else (b * b) // (a * 2) + a
    if b == 0:
        return 0
    return (a + b * 2) >> 1 if a > 59999 else (a * a) // (b * 2) + b


def land_class(flags, land, mask):
    """WorldData::get_land(TCoord, TCoord, 1) 0x006B4C70: the tile's LANDS index."""
    if flags & 0x4:
        return 2 if mask & 0x30 == 0x20 else 0
    if flags & 0x20:
        return 4
    if mask & 0x3 == 2:
        return 5
    if flags & 0x800:
        return 7
    if flags & 0x8:
        return 6
    return land


def tile_of(world_units):
    """A plain world position (not XORed) -> its tile."""
    return world_units // PER_TILE


class Reader:
    """Reads through read(addr, n) at the live base (stock VAs are rebased)."""
    def __init__(self, read, base=0x400000):
        self.read = read
        self.base = base

    def live(self, v):
        """A stock VA at the live base."""
        return v - 0x400000 + self.base

    def ptr(self, v):
        """The u32 stored at stock VA v (a GameAccess reference's target)."""
        return _u32(self.read(self.live(v), 4))


def world_info(r):
    """The world's header: its address, blocks and tiles across and down, and the block records' and tile masks'
    addresses."""
    w = r.ptr(WORLD_REF)
    head = r.read(w, 0x13C)
    return {'addr': w, 'xs': _i32(head, W_XS), 'ys': _i32(head, W_YS), 'tiles_x': _i32(head, W_TXS),
            'tiles_y': _i32(head, W_TYS), 'wdata': _u32(head, W_WDATA), 'tmask': _u32(head, W_TMASK)}


def block_record(r, w, bx, by):
    """Block (bx, by)'s WData record as a dict (fields in the module docstring; +0x14 was_seen)."""
    b = r.read(w['wdata'] + (by * w['xs'] + bx) * WD, WD)
    return {'flags': _u16(b, 0), 'land': _s8(b[2]), 'region': _i16(b, 4), 'down': _i16(b, 8),
            'down_who': _i16(b, 0xA), 'goods': b[0xD], 'who': _s8(b[0xF]), 'who2': _s8(b[0x10]),
            'blocked': b[0x11], 'was_seen': b[0x14]}


def _object(r, who, oid, objects):
    """Player who's object pointer for id oid (None when the slot is empty)."""
    arr = _u32(r.read(objects + 0x14 + 0x1C * who, 4))
    if not arr:
        return None
    p = _u32(r.read(arr + 4 * oid, 4))
    return p or None


def _footprint(r, ptype, x, y, building):
    """(first tile x, first tile y, width, height) of an object."""
    tx, ty = tile_of(x), tile_of(y)
    if not building or not ptype:
        return tx, ty, 1, 1
    xs, ys = _i32(r.read(ptype + T_XSIZE, 4)), _i32(r.read(ptype + T_YSIZE, 4))
    if not (1 <= xs <= 32 and 1 <= ys <= 32):
        return tx, ty, 1, 1
    return tx - (xs >> 1), ty - (ys >> 1), xs, ys


def _describe(r, p, who, oid, kind, type_name):
    """The object at p as a dict (kind, owner, id, type, position in tiles, footprint, and 'next': the block list's
    next (id, player)), or None when its slot is not in use."""
    b = r.read(p, 0x30)
    if not b[O_FLAGS] & 1:
        return None
    ptype = _u32(b, O_TYPE)
    x, y = _u32(b, O_X) ^ POS_XOR, _u32(b, O_Y) ^ POS_XOR
    fx, fy, fw, fh = _footprint(r, ptype, x, y, kind != 'unit')
    return {'kind': kind, 'who': who if kind != 'goods' else None, 'id': oid,
            'type_index': _i32(r.read(ptype + T_INDEX, 4)) if ptype else None,
            'type': type_name(ptype) if ptype else '?', 'x': round(x / PER_TILE, 1), 'y': round(y / PER_TILE, 1),
            'footprint': [fx, fy, fw, fh], 'next': (_i16(b, O_DOWN), _i16(b, O_DOWN_WHO))}


def objects_at(r, w, tx, ty, type_name):
    """Every object whose footprint covers the tile: the block lists of its block and the eight around it."""
    objects = r.ptr(OBJECTS_REF)
    goods = _u32(r.read(r.live(GOODS_VA) + 0x10, 4))
    n_goods = _i32(r.read(objects + 0x154, 4))
    found, seen = [], set()
    bx0, by0 = tx >> 2, ty >> 2
    for by in range(by0 - 1, by0 + 2):
        for bx in range(bx0 - 1, bx0 + 2):
            if not (0 <= bx < w['xs'] and 0 <= by < w['ys']):
                continue
            blk = block_record(r, w, bx, by)
            oid, who = blk['down'], blk['down_who']
            for _ in range(MAX_CHAIN):
                if oid < 0:
                    break
                key = (who, oid)
                if key in seen or not 0 <= who < 10:
                    break
                seen.add(key)
                p = _object(r, who, oid, objects)
                if not p:
                    break
                d = _describe(r, p, who, oid, 'building' if oid >= FIRST_BUILDING_ID else 'unit', type_name)
                if d is None:
                    break
                oid, who = d.pop('next')
                fx, fy, fw, fh = d['footprint']
                if fx <= tx < fx + fw and fy <= ty < fy + fh:
                    found.append(d)
            if oid == -2 and goods and 0 <= who < n_goods and ('g', who) not in seen:
                seen.add(('g', who))
                p = _u32(r.read(goods + 4 * who, 4))
                d = _describe(r, p, None, who, 'goods', type_name) if p else None
                if d:
                    d.pop('next')
                    fx, fy, fw, fh = d['footprint']
                    if (fx <= tx < fx + fw and fy <= ty < fy + fh) or (bx, by) == (bx0, by0):
                        d['same_block_only'] = not (fx <= tx < fx + fw and fy <= ty < fy + fh)
                        found.append(d)
    return found


def goods_list(r, type_name):
    """Every live goods object on the map (rare resources and the sea's Fish and Whales), as objects_at describes
    one: [{'kind': 'goods', 'id' (its index in the goods array), 'type_index', 'type', 'x', 'y', 'footprint'}]. The
    goods array is GOODS_VA +0x10, objects +0x154 (good_mark) of them."""
    objects = r.ptr(OBJECTS_REF)
    goods = _u32(r.read(r.live(GOODS_VA) + 0x10, 4))
    n = _i32(r.read(objects + 0x154, 4))
    if not goods or not 0 < n <= MAX_CHAIN:
        return []
    out = []
    for i, p in enumerate(struct.unpack('<%dI' % n, r.read(goods, 4 * n))):
        if not p:
            continue
        try:
            d = _describe(r, p, None, i, 'goods', type_name)
        except Exception:
            continue
        if d:
            d.pop('next', None)
            out.append(d)
    return out


def tile_mask(r, w, tx, ty):
    """The tile's 16-bit mask (MASK_* bits; mask & 0x30 == 0x20 is water), 0 off the map."""
    if not (0 <= tx < w['tiles_x'] and 0 <= ty < w['tiles_y']):
        return 0
    return _u16(r.read(w['tmask'] + (ty * w['tiles_x'] + tx) * 2, 2))


def cities_info(r, cities, text):
    """cities: [{who, index, ptr, radius}] from the agent's job -> with names and tiles."""
    out = []
    for c in cities or []:
        p = int(c['ptr'], 16) if isinstance(c['ptr'], str) else c['ptr']
        b = r.read(p, 0x60)
        try:
            name = text(p + C_NAME)
        except Exception:
            name = ''
        out.append({'who': c['who'], 'index': c['index'], 'o': _i16(b, C_O), 'name': name or None,
                    'tx': tile_of(_i32(b, C_X)), 'ty': tile_of(_i32(b, C_Y)), 'radius': c['radius']})
    return out


def city_for(cities, who, tx, ty):
    """ObjectsData::find_city_at without a building type: who's nearest live city whose radius reaches the tile."""
    best, best_d = None, 99999999
    for c in cities:
        if c['who'] != who:
            continue
        d = vector_dist(c['tx'] - tx, c['ty'] - ty)
        if d <= c['radius'] and d <= best_d:
            best, best_d = c, d
    return (dict(best, dist=best_d) if best else None)


def nearest_city(cities, tx, ty):
    """The city of any player nearest to the tile by vector_dist, with its 'dist'; None without cities."""
    best = None
    for c in cities:
        d = vector_dist(c['tx'] - tx, c['ty'] - ty)
        if best is None or d < best['dist']:
            best = dict(c, dist=d)
    return best


def read_tile(r, tx, ty, type_name, text, cities=None):
    """Everything about tile (tx, ty) that needs no game call. cities: the agent job's list (radii)."""
    w = world_info(r)
    if not (0 <= tx < w['tiles_x'] and 0 <= ty < w['tiles_y']):
        raise ValueError('tile (%d, %d) is off the map (%d x %d tiles)' % (tx, ty, w['tiles_x'], w['tiles_y']))
    blk = block_record(r, w, tx >> 2, ty >> 2)
    mask = _u16(r.read(w['tmask'] + (ty * w['tiles_x'] + tx) * 2, 2))
    land_kind = land_class(blk['flags'], blk['land'], mask)
    water = mask & 0x30 == 0x20
    objs = objects_at(r, w, tx, ty, type_name)
    city_list = cities_info(r, cities, text)
    owner = blk['who']
    terrain = {'land_index': land_kind,
               'land': LANDS[land_kind] if 0 <= land_kind < len(LANDS) else 'land %d' % land_kind,
               'water': water, 'block_land': blk['land'], 'mask': mask, 'block_flags': blk['flags'],
               'tile_marks': [n for n in (MASK_LOW[mask & 3], MASK_SURFACE[mask & 0x30]) if n]
               + [n for bit, n in MASK_BITS if mask & bit],
               'block_marks': [n for bit, n in FLAGS if blk['flags'] & bit], 'region': blk['region']}
    city = city_for(city_list, owner, tx, ty) if owner >= 0 and mask & 0x100 else None
    occupied = bool(objs) or (mask & 3) == 3 or (mask & 0xC0) != 0
    return {'tile': [tx, ty], 'block': [tx >> 2, ty >> 2], 'map_tiles': [w['tiles_x'], w['tiles_y']],
            'terrain': terrain,
            'territory': {'owner': owner, 'runner_up': blk['who2']},
            'city': city, 'in_city_radius': bool(mask & 0x100), 'nearest_city': nearest_city(city_list, tx, ty),
            'objects': objs, 'occupied': occupied,
            'blocked_terrain': (mask & 3) in (1, 2) or (mask & 0x30) == 0x30 or bool(mask & 0x4000)}


# What a player sees of a tile (Play-by-Wire + In sight), an allowlist: a mark, field or key not named here is not
# shown. Terrain marks pass on explored ground; marks of what changes (roads, trees, resources, goodies, docks) only
# while the tile is in sight now; a building's marks only with a shown building covering the tile; the city radius
# only with the city shown. Dropped always: 'gathered from', 'blocked' and the block's 'building' mark.
TERRAIN_TILE_MARKS = ('cliff', 'mountain', 'water', 'coastal water', 'river')
TERRAIN_BLOCK_MARKS = ('river', 'oil', 'half land', 'cliff', 'mountain', 'rocks', 'coast')
CURRENT_TILE_MARKS = ('road', 'tree', 'resource', 'beside a dock')
CURRENT_BLOCK_MARKS = ('road', 'forest', 'goody', 'resource')
BUILDING_MARKS = ('building', 'foundation', 'second foundation')
_OBJECT_KEYS = ('kind', 'who', 'id', 'type_index', 'type', 'x', 'y', 'footprint', 'same_block_only')
_CITY_KEYS = ('who', 'index', 'o', 'name', 'tx', 'ty', 'radius', 'dist')
_OP_KEYS = ('placement', 'world', 'pixel', 'game_cursor')        # added by the tile op: the agent's own query


def insight_view(info, me, seen, explored, in_sight=lambda t: False):
    """read_tile's info as your player may know it (Play-by-Wire + In sight), or None when the tile is not explored.
    me: your leader index (from 0); seen(obj) -> bool for another player's unit or building on the tile (the game's
    own test, sight.check_all); explored((x, y)) / in_sight((x, y)) -> bool. Built from named keys only (the
    allowlist above): your own objects, others' objects in sight now, goods on explored ground, a city whose centre
    is explored; the territory owner; never the runner-up claim or the raw mask and block bits."""
    tile = tuple(info['tile'])
    if not explored(tile):
        return None
    now = bool(in_sight(tile))
    objs = []
    for o in info['objects']:
        if o['kind'] == 'goods':
            ok = explored((int(o['x']), int(o['y'])))
        else:
            ok = o['who'] == me or bool(seen(o))
        if ok:
            objs.append({k: o[k] for k in _OBJECT_KEYS if k in o})
    cities = {}
    for k in ('city', 'nearest_city'):
        c = info.get(k)
        cities[k] = {f: c[f] for f in _CITY_KEYS if f in c} if c and explored((c['tx'], c['ty'])) else None
    t = info['terrain']
    covered = any(o['kind'] == 'building' and not o.get('same_block_only') for o in objs)
    tile_ok = set(TERRAIN_TILE_MARKS) | (set(CURRENT_TILE_MARKS) if now else set()) | \
        (set(BUILDING_MARKS) if covered else set()) | ({'city radius'} if cities['city'] else set())
    block_ok = set(TERRAIN_BLOCK_MARKS) | (set(CURRENT_BLOCK_MARKS) if now else set())
    tile_marks = [m for m in t['tile_marks'] if m in tile_ok]
    terrain = {'land_index': t['land_index'], 'land': t['land'], 'water': t['water'], 'block_land': t['block_land'],
               'region': t['region'], 'tile_marks': tile_marks,
               'block_marks': [m for m in t['block_marks'] if m in block_ok]}
    out = {'tile': list(info['tile']), 'block': list(info['block']), 'map_tiles': list(info['map_tiles']),
           'in_sight': now, 'terrain': terrain,
           'territory': {'owner': info['territory']['owner'], 'runner_up': None},
           'city': cities['city'], 'in_city_radius': True if cities['city'] else None,
           'nearest_city': cities['nearest_city'], 'objects': objs,
           'occupied': bool(objs) or any(m in BUILDING_MARKS for m in tile_marks),
           'blocked_terrain': any(m in ('cliff', 'mountain', 'tree') for m in tile_marks)}
    for k in _OP_KEYS:
        if k in info:
            out[k] = info[k]
    return out


def player_text(who, names):
    """who: leader index from 0 (the game's), shown from 1 as state counts players."""
    if who is None:
        return 'nature'
    if who == -1:
        return 'nobody'
    if who < 0:
        return 'code %d' % who
    n = names.get(who + 1) if names else None
    return 'player %d%s' % (who + 1, ' (%s)' % n if n else '')


def lines_for(info, names=None, placement=None, source=None):
    """read_tile's info (or insight_view's) as the tile op's text lines; names: {player from 1: name};
    placement: the placement verdict {'type', 'who', 'code'}; source: words added to the head line."""
    t = info['terrain']
    out = []
    head = 'tile (%d, %d)' % tuple(info['tile'])
    if source:
        head += ' ' + source
    out.append(head + ': %s, %s' % (t['land'], 'water' if t['water'] else 'land')
               + ('; ' + ', '.join(t['tile_marks']) if t['tile_marks'] else '')
               + ('; block: ' + ', '.join(t['block_marks']) if t['block_marks'] else ''))
    ter = info['territory']
    owner = ter['owner']
    line = 'territory: %s' % player_text(owner, names)
    if owner == -2:
        line += ' (the closest claim is a captured city; the game stores -2)'
    if ter['runner_up'] is not None and ter['runner_up'] >= 0:
        line += '; next claim %s' % player_text(ter['runner_up'], names)
    out.append(line)
    c = info['city']
    if c:
        out.append('city: %s (city %d of %s, building id %d) at (%d, %d), radius %d, this tile %d away: inside' % (
            c['name'] or '?', c['index'], player_text(c['who'], names), c['o'], c['tx'], c['ty'], c['radius'],
            c['dist']))
    else:
        n = info['nearest_city']
        if info['in_city_radius'] is None:
            why = 'none seen'                   # In sight: whether a city covers the tile is not told
        elif not info['in_city_radius']:
            why = 'not in a city radius'
        else:
            why = 'in a city radius, but no city of the owner reaches it'
        out.append('city: none (%s)%s' % (why, '; nearest %s of %s at (%d, %d), radius %d, %d away' % (
            n['name'] or '?', player_text(n['who'], names), n['tx'], n['ty'], n['radius'], n['dist']) if n else ''))
    if info['objects']:
        for o in info['objects']:
            fx, fy, fw, fh = o['footprint']
            out.append('  %s %s #%d of %s at (%g, %g)%s%s' % (
                o['kind'], o['type'], o['id'], player_text(o['who'], names), o['x'], o['y'],
                ', covers (%d, %d) %dx%d' % (fx, fy, fw, fh) if fw > 1 or fh > 1 else '',
                ' (on this block, not this tile)' if o.get('same_block_only') else ''))
        out.insert(len(out) - len(info['objects']), 'objects: %d' % len(info['objects']))
    out.append('free: %s' % ('no, occupied' if info['occupied'] else
                             'no objects; the terrain blocks it' if info['blocked_terrain'] else 'yes'))
    if placement:
        if placement['code'] == 0:
            out.append('place %s for %s: yes (BLOCKED_NONE)' % (placement['type'], player_text(placement['who'], names)))
        else:
            out.append('place %s for %s: no, %s' % (placement['type'], player_text(placement['who'], names),
                                                     blocked_name(placement['code'])))
    return out


# -- sites: free spots for a building near a city (docs/buttons.md, part B) --------------------------------------------
NEAR_RADIUS = 8                     # sites --near x y: the tiles within this many of it
NEAR_COUNT = 3                      # the trees or mountains counted around a spot: within this many tiles (a square)
SITE_KINDS = (('forest', ("woodcutter", "lumber")), ('mountain', ('mine', 'smelter')))


def site_candidates(cx, cy, radius, size):
    """The map tiles within `radius` of (cx, cy) by the game's distance (vector_dist), nearest first."""
    w, h = size
    out = []
    for y in range(max(0, cy - radius), min(h, cy + radius + 1)):
        for x in range(max(0, cx - radius), min(w, cx + radius + 1)):
            d = vector_dist(x - cx, y - cy)
            if d <= radius:
                out.append((d, y, x))
    return [(x, y) for _d, y, x in sorted(out)]


def site_kind(name):
    """How spots for a building are ranked: 'forest' (by the trees near), 'mountain' (by the mountains near), or
    'centre' (by the distance to the city centre)."""
    n = str(name or '').lower()
    for kind, words in SITE_KINDS:
        if any(w in n for w in words):
            return kind
    return 'centre'


def is_tree(mask):
    return mask & 0x30 == 0x30           # the tile mask's surface bits: a tree (MASK_SURFACE)


def is_mountain(mask):
    return mask & 0x3 == 2               # the tile mask's low bits: a mountain (MASK_LOW)


def rank_sites(free, kind, mask_at, centre):
    """free: [(x, y)] where the building can stand. -> [{'tile', 'dist', 'near'}], best first: by the trees or
    mountains within NEAR_COUNT tiles (more first) for 'forest' / 'mountain', then by the distance to the centre."""
    test = {'forest': is_tree, 'mountain': is_mountain}.get(kind)
    out = []
    for x, y in free:
        near = 0
        if test:
            near = sum(1 for j in range(y - NEAR_COUNT, y + NEAR_COUNT + 1)
                       for i in range(x - NEAR_COUNT, x + NEAR_COUNT + 1) if test(mask_at(i, j)))
        out.append({'tile': (x, y), 'dist': vector_dist(x - centre[0], y - centre[1]), 'near': near})
    out.sort(key=lambda s: (-s['near'], s['dist'], s['tile'][1], s['tile'][0]))
    return out


def mask_box(r, w, x0, y0, x1, y1):
    """The tile masks (u16 each) of the box [x0, x1] x [y0, y1], one read per row -> mask_at(x, y) (0 off the box)."""
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w['tiles_x'] - 1, x1), min(w['tiles_y'] - 1, y1)
    rows = {}
    for y in range(y0, y1 + 1):
        rows[y] = r.read(w['tmask'] + (y * w['tiles_x'] + x0) * 2, (x1 - x0 + 1) * 2)

    def mask_at(x, y):
        row = rows.get(y)
        if row is None or not x0 <= x <= x1:
            return 0
        return _u16(row, (x - x0) * 2)
    return mask_at
