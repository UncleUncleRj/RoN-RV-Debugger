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
POS_XOR = 0x63637
WORLD_PER_TILE = 192
O_FLAGS, O_OWNER, O_X, O_Y, O_TYPE, O_HP, O_DAMAGE = 0x08, 0x09, 0x10, 0x14, 0x18, 0x20, 0x24
ORDERS = {'move': 'unit_move_order', 'attack-to': 'unit_attack_to_order', 'patrol': 'unit_patrol_order',
          'explore': 'unit_explore_order'}


def _u32(b, o=0):
    return struct.unpack_from('<I', b, o)[0]


def _i32(b, o=0):
    return struct.unpack_from('<i', b, o)[0]


def player_units(g, who, type_name, military_mask=None, mil_first=50):
    """[{id, type, military, x, y (tiles), hp, max_hp}] of player who's live units. type_name(ptype) -> name."""
    live = lambda v: v - 0x400000 + g.base          # noqa: E731
    objs = _u32(g.read(live(OBJECTS_REF), 4))
    n = _i32(g.read(objs + 0x15C + 4 * who, 4))
    arr = _u32(g.read(objs + 0x14 + 0x1C * who, 4))
    if not arr or not 0 < n <= 4000:
        return []
    ptrs = struct.unpack('<%dI' % n, g.read(arr, 4 * n))
    out = []
    for uid, p in enumerate(ptrs):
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
        out.append({'id': uid, 'type': type_name(ptype) if ptype else '?', 'military': mil,
                    'x': round(x, 1), 'y': round(y, 1), 'hp': max(0, hp - _i32(b, O_DAMAGE)), 'max_hp': hp})
    return out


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
