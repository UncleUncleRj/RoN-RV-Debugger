"""sitereads: what the game holds about wonders and building sites: the unfinished wonders its Wonders page lists
(StatWin::setup_entries shows every player's, seen or not), the finished ones, and how far any site is.

Pure reads, and two const functions of the game run by its 'call' job. Players are numbered from 1. Every read that
fails raises (MemoryError, or RuntimeError for a game that holds something else than expected). Engine facts:
docs/research/orders.md, "Wonders and building sites".
"""
import struct

from addrs import GAMEC_REF, LEADER_BYTES, LEADERS_VA
from dwords import i32, u32
from units import O_FLAGS, O_TYPE, OBJECTS_REF

UNBUILT_WONDERS = 0x00E39C00        # unbuilt_wonders: LIST_BYTES a player; +4 the count, +0x10 the entries, 4 bytes
LIST_BYTES = 0x1C                   # each: int16 object id (-1 none), int8 owner
LIST_MOST = 64
WONDER_FIRST, WONDER_LAST = 0x20E, 0x21E
GAME_WONDERS = 0x618                # Game: a word a wonder type, bit 0 = one is finished (Wonder::init)
STARTED = 2                         # WallData::is_started: flags +8
WORK = 0x48                         # WallData: the construction done; an enemy's hits on the site lower it
CONSTRUCT_TIME = 0x18C              # the vtable slot of construct_time(int): the construction needed
CONSTRUCT_TIMES = (0x0062D5C0, 0x00642D90)      # BuildData::construct_time, WallData::construct_time
HAS_WONDER = 0x006EBC10             # LeaderData::has_wonder(TypeIndex): bit 0 = a building of yours is it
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


def _needed(g, p):
    """The construction the building at p needs."""
    time_at = _u32(g, _u32(g, p) + CONSTRUCT_TIME) - g.base + 0x400000
    if time_at not in CONSTRUCT_TIMES:
        raise RuntimeError('the construction time of a building cannot be asked')
    needed = _call(g, time_at, p, 0)
    if needed <= 0:
        raise RuntimeError('the construction time of a building cannot be read')
    return needed


def _percent(g, p, needed):
    return min(100 * max(_i32(g, p + WORK), 0) // needed, 100)


def _building(g, who, oid):
    """The address of player who's building oid."""
    p = _u32(g, _pointers(g, who) + 4 * oid)
    flags, owner = g.read(p + O_FLAGS, 2) if p else (0, None)
    if not flags & 1 or owner != who - 1:
        raise RuntimeError('building #%d cannot be read' % oid)
    return p


def needed(g, who, oid):
    """The construction player who's building oid needs: a call on the game's thread."""
    return _needed(g, _building(g, who, oid))


def percent(g, who, oid, needs):
    """How far player who's site oid is; needs: what needed() said."""
    return _percent(g, _building(g, who, oid), needs)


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
        out.append({'id': oid, 'type_index': index, 'percent': _percent(g, p, _needed(g, p)),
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
