"""Units in text and orders without the mouse: read the game's object table instead of looking for units in a
picture, and order an army through the game's own script functions instead of clicks.

Object table (Atlas objects.html#object-table, #object-fields): for player p, [objects + 0x14 + 0x1C*p] holds
the object pointers by id, units 0 .. [objects + 0x15C + 4p] - 1. Each object: +0x08 flags (bit 0 slot in use),
+0x09 owner, +0x10 / +0x14 x and y in world units XORed with 0x63637 (192 world units to a tile), +0x18 the
type's data (index at +0x4), +0x20 maximum hit points, +0x24 damage taken. Script functions take tiles
(ScenarioFuncSet::unit_attack_to_order checks x and y against the world's tile size at world+0x18/+0x1C).
"""
import struct

OBJECTS_REF = 0x00C0618C            # GameAccess::objects (a reference)
FIRST_BUILDING_ID = 2000
POS_XOR = 0x63637
WORLD_PER_TILE = 192
O_FLAGS, O_OWNER, O_X, O_Y, O_TYPE, O_HP, O_DAMAGE = 0x08, 0x09, 0x10, 0x14, 0x18, 0x20, 0x24
O_QUEUED = 0x82                     # BuildData::queued: the length of a building's queue
O_CITY = 0x72                       # BuildData::city: the index of the city the building belongs to (rise.pdb)
ORDERS = {'move': 'unit_move_order', 'attack-to': 'unit_attack_to_order', 'patrol': 'unit_patrol_order',
          'explore': 'unit_explore_order'}


def _u32(b, o=0):
    return struct.unpack_from('<I', b, o)[0]


def _i32(b, o=0):
    return struct.unpack_from('<i', b, o)[0]


def player_units(g, who, type_name, military_mask=None, mil_first=50):
    """[{id, type, military, x, y (tiles), hp, max_hp}] of player who's live units. type_name(ptype) -> name."""
    return _objects(g, who, 0x15C, 0, type_name, military_mask, mil_first)


def player_buildings(g, who, type_name, queue=False):
    """The same for player who's live buildings (cities and wonders too): ids 2000 to [objects + 0x184 + 4 who] - 1
    (Atlas objects.html#object-table); military is False. queue: also 'queued', the queue length
    (BuildData::queued, +0x82): for your own buildings only (another player's queue is not shown to a player)."""
    out = _objects(g, who, 0x184, FIRST_BUILDING_ID, type_name)
    if queue:
        objs = _u32(g.read(OBJECTS_REF - 0x400000 + g.base, 4))
        arr = _u32(g.read(objs + 0x14 + 0x1C * who, 4))
        for b in out:
            try:
                p = _u32(g.read(arr + 4 * b['id'], 4))
                b['queued'] = g.read(p + O_QUEUED, 1)[0]
            except Exception:
                b['queued'] = None
                continue
            try:
                b['city'] = struct.unpack('<h', g.read(p + O_CITY, 2))[0]
            except Exception:
                b['city'] = None
            b['built'] = built(g, p)
    return out


ACTIVE_FN = 0x00472350              # WallData::is_active: a building's vtable +0x4C; (flags +8) & 4 = finished


def built(g, p):
    """True when the building at p is finished, False while it is a construction site (it trains and researches
    nothing: BuildData::can_make's first test), None when its vtable +0x4C is not WallData::is_active."""
    try:
        vt = _u32(g.read(p, 4))
        if _u32(g.read(vt + 0x4C, 4)) != ACTIVE_FN - 0x400000 + g.base:
            return None
        return bool(g.read(p + O_FLAGS, 1)[0] & 4)
    except Exception:
        return None


def _objects(g, who, end_off, first, type_name, military_mask=None, mil_first=50):
    """Player who's live objects with ids first .. [objects + end_off + 4 who] - 1 (end_off 0x15C units, 0x184
    buildings). military_mask: by type index - mil_first, True for a military type."""
    live = lambda v: v - 0x400000 + g.base          # noqa: E731
    objs = _u32(g.read(live(OBJECTS_REF), 4))
    n = _i32(g.read(objs + end_off + 4 * who, 4)) - first
    arr = _u32(g.read(objs + 0x14 + 0x1C * who, 4))
    if not arr or not 0 < n <= 4000:
        return []
    ptrs = struct.unpack('<%dI' % n, g.read(arr + 4 * first, 4 * n))
    out = []
    for uid, p in enumerate(ptrs, first):
        if not p:
            continue
        try:
            b = g.read(p, 0x28)
        except Exception:
            continue
        if not b[O_FLAGS] & 1 or b[O_OWNER] != who:
            continue
        ptype = _u32(b, O_TYPE)
        idx = _i32(g.read(ptype + 4, 4)) if ptype else -1
        mil = bool(military_mask) and 0 <= idx - mil_first < len(military_mask) and military_mask[idx - mil_first]
        x = (_u32(b, O_X) ^ POS_XOR) / WORLD_PER_TILE
        y = (_u32(b, O_Y) ^ POS_XOR) / WORLD_PER_TILE
        hp = _i32(b, O_HP)
        out.append({'id': uid, 'type': type_name(ptype) if ptype else '?', 'type_index': idx, 'ptype': ptype,
                    'military': mil,
                    'x': round(x, 1), 'y': round(y, 1), 'hp': max(0, hp - _i32(b, O_DAMAGE)), 'max_hp': hp})
    return out


# A type's fields (rise.pdb, all int): TypeData::cat (CAT in the rules: 0 Infantry .. 8 Air Force, Atlas hotkeys.html),
# ObjectTypeData::max_range (RANGE's maximum in tiles; the bonuses come on top), x_size and y_size (the footprint)
T_CAT, T_MAX_RANGE, T_XSIZE, T_YSIZE = 0x14, 0x1FC, 0x234, 0x238


def type_info(g, ptype):
    """{'cat', 'range', 'xs', 'ys'} of the type at ptype (an object's +0x18)."""
    return {'cat': _i32(g.read(ptype + T_CAT, 4)), 'range': _i32(g.read(ptype + T_MAX_RANGE, 4)),
            'xs': _i32(g.read(ptype + T_XSIZE, 4)), 'ys': _i32(g.read(ptype + T_YSIZE, 4))}


def group_lines(units, max_lines=40):
    """Units grouped by type with their tiles: short enough to read every turn."""
    by = {}
    for u in units:
        by.setdefault(u['type'], []).append(u)
    lines = []
    for t, us in sorted(by.items(), key=lambda kv: -len(kv[1])):
        cx = sum(u['x'] for u in us) / len(us)
        cy = sum(u['y'] for u in us) / len(us)
        hurt = [u for u in us if u['hp'] < u['max_hp']]
        lines.append('  %d %s around tile (%d, %d)%s: ids %s' % (
            len(us), t, cx, cy, ', %d hurt' % len(hurt) if hurt else '',
            ' '.join(str(u['id']) for u in us[:20]) + (' ...' if len(us) > 20 else '')))
        if len(lines) >= max_lines:
            lines.append('  ... (more types; --max raises the limit)')
            break
    return lines


def working_text(w):
    """', working 2/5' (gatherers there / the room; '(full)' at the room) or ''."""
    if not w:
        return ''
    n, room = w
    return ', working %d/%d%s' % (n, room, ' (full)' if n >= room else '')


O_ORDERS = 0xDC                     # UnitData: the order list's head node; 0 = no order (idle; events.IDLE_OFF)
O_ON_MAP = 0x82                     # UnitData::inside_up, a word: bit 15 set = on the map (events.ON_MAP_OFF)


def idle_flags(g, who, ids):
    """{id: True when the unit is on the map (UnitData::is_on_map: word +0x82, bit 15) with no order (UnitData +0xDC
    is 0), the game's own idle test (ScenarioFuncSet::find_idle_citizen), False, or None when it cannot be read}."""
    out = {}
    try:
        objs = _u32(g.read(OBJECTS_REF - 0x400000 + g.base, 4))
        arr = _u32(g.read(objs + 0x14 + 0x1C * who, 4))
    except Exception:
        return {i: None for i in ids}
    for i in ids:
        try:
            p = _u32(g.read(arr + 4 * i, 4))
            if not p:
                out[i] = None
                continue
            on_map = (int.from_bytes(g.read(p + O_ON_MAP, 2), 'little') & 0x8000) != 0
            out[i] = on_map and _u32(g.read(p + O_ORDERS, 4)) == 0
        except Exception:
            out[i] = None
    return out


def building_lines(buildings, max_lines=40):
    """Buildings grouped by type, each with its id and tile (buildings stand still: the tile is what to act on)."""
    by = {}
    for b in buildings:
        by.setdefault(b['type'], []).append(b)
    lines = []
    for t, bs in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        items = ', '.join('#%d at (%d, %d)%s%s%s' % (
            b['id'], b['x'], b['y'],
            ' BEING BUILT' if b.get('built') is False else ' hurt' if b['hp'] < b['max_hp'] else '',
            ', queue %d' % b['queued'] if b.get('queued') else '', working_text(b.get('working')))
            for b in bs[:6])
        lines.append('  %d %s: %s%s' % (len(bs), t, items, ' ...' if len(bs) > 6 else ''))
        if len(lines) >= max_lines:
            lines.append('  ... (more types; --max raises the limit)')
            break
    return lines
