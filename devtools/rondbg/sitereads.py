"""sitereads: what the game holds about wonders and building sites: the unfinished wonders its Wonders page lists
(StatWin::setup_entries shows every player's, seen or not), the finished ones, and the site a unit's orders build.

Pure reads, and two const functions of the game run by its 'call' job. Players are numbered from 1. Every read that
fails raises (MemoryError, or RuntimeError for a game that holds something else than expected). Engine facts:
docs/research/orders.md, "Wonders and building sites".
"""
import struct

from addrs import GAMEC_REF, LEADER_BYTES, LEADERS_VA
from dwords import i32, u32
from units import O_FLAGS, O_ORDERS, O_TYPE, OBJECTS_REF

UNBUILT_WONDERS = 0x00E39C00        # unbuilt_wonders: LIST_BYTES a player; +4 the count, +0x10 the entries, 4 bytes
LIST_BYTES = 0x1C                   # each: int16 object id (-1 none), int8 owner
LIST_MOST = 64
WONDER_FIRST, WONDER_LAST = 0x20E, 0x21E
GAME_WONDERS = 0x618                # Game: a word a wonder type, bit 0 = one is finished (Wonder::init)
STARTED = 2                         # WallData::is_started: flags +8
WORK = 0x48                         # WallData: the construction done
CONSTRUCT_TIME = 0x18C              # the vtable slot of construct_time(int): the construction needed
CONSTRUCT_TIMES = (0x0062D5C0, 0x00642D90)      # BuildData::construct_time, WallData::construct_time
HAS_WONDER = 0x006EBC10             # LeaderData::has_wonder(TypeIndex): bit 0 = a building of yours is it
BUILD_ORDERS = (0x00B4834C, 0x00B47F74)         # BuildOrder, RepairOrder: `vftable'{for UnitOrder}
TARGET_ORDER = 0x18                 # an order list holds the UnitOrder; its TargetOrder lies this far before it
ORDER_OX, ORDER_WHOM = 0x8, 0xC     # TargetOrder::ox, ::whom (the leader index)
ORDERS_MOST = 8                     # of a unit's order list
CALL_MS = 10000


def _live(g, va):
    return va - 0x400000 + g.base


def _u32(g, addr):
    return u32(g.read(addr, 4))


def _i32(g, addr):
    return i32(g.read(addr, 4))


def _call(g, va, this, arg):
    reply = g.job('call', {'va': va, 'types': ['pointer', 'int'], 'values': [hex(this), arg], 'ret': 'int',
                           'conv': 'thiscall'}, CALL_MS)
    return int(reply['ret'])


def _pointers(g, who):
    """Player who's object pointers by id (the object table, as units reads it)."""
    return _u32(g, _u32(g, _live(g, OBJECTS_REF)) + 0x14 + 0x1C * (who - 1))


def unbuilt(g, who):
    """[{id, type_index, percent, started}] of player who's unfinished wonders, as the Wonders page reads them."""
    at = _live(g, UNBUILT_WONDERS) + LIST_BYTES * (who - 1)
    n = _i32(g, at + 4)
    if not 0 <= n <= LIST_MOST:
        raise RuntimeError('the list of unfinished wonders cannot be read')
    if not n:
        return []
    entries = g.read(_u32(g, at + 0x10), 4 * n)
    pointers = _pointers(g, who)
    out = []
    for oid, _owner in struct.iter_unpack('<hh', entries):
        if oid < 0:
            continue
        p = _u32(g, pointers + 4 * oid)
        if not p:
            continue
        flags, owner = g.read(p + O_FLAGS, 2)
        if not flags & 1 or owner != who - 1:
            continue
        index = _i32(g, _u32(g, p + O_TYPE) + 4)
        if not WONDER_FIRST <= index <= WONDER_LAST:
            continue
        time_at = _u32(g, _u32(g, p) + CONSTRUCT_TIME) - g.base + 0x400000
        if time_at not in CONSTRUCT_TIMES:
            raise RuntimeError('the construction time of a wonder cannot be asked')
        needed = _call(g, time_at, p, 0)
        if needed <= 0:
            raise RuntimeError('the construction time of a wonder cannot be read')
        out.append({'id': oid, 'type_index': index, 'percent': min(100 * _u32(g, p + WORK) // needed, 100),
                    'started': bool(flags & STARTED)})
    return out


def finished(g):
    """The wonder types somebody has finished."""
    count = WONDER_LAST - WONDER_FIRST + 1
    words = struct.unpack('<%dI' % count, g.read(_u32(g, _live(g, GAMEC_REF)) + GAME_WONDERS, 4 * count))
    return [WONDER_FIRST + i for i, word in enumerate(words) if word & 1]


def has_wonder(g, who, type_index):
    """Whether player who owns a finished building of this wonder."""
    leader = _live(g, LEADERS_VA + (who - 1) * LEADER_BYTES)
    return bool(_call(g, HAS_WONDER, leader, type_index) & 1)


def build_targets(g, who, ids):
    """{unit id: (player, building id) of the site its orders build or repair, or None}; a unit whose orders cannot
    be read is left out."""
    vtables = tuple(_live(g, va) for va in BUILD_ORDERS)
    out = {}
    try:
        pointers = _pointers(g, who)
    except MemoryError:
        return out
    for i in ids:
        try:
            p = _u32(g, pointers + 4 * i)
            if not p:
                continue
            count, node = struct.unpack('<iI', g.read(p + O_ORDERS - 4, 8))
            found = None
            for _ in range(min(max(count, 0), ORDERS_MOST)):
                if not node or found:
                    break
                order = _u32(g, node + 8)
                if order and _u32(g, order) in vtables:
                    target = order - TARGET_ORDER
                    found = _i32(g, target + ORDER_WHOM) + 1, _i32(g, target + ORDER_OX)
                node = _u32(g, node)
            out[i] = found
        except MemoryError:
            continue
    return out
