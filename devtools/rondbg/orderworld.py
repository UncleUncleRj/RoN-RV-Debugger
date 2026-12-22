"""GameWorld: plan()'s questions answered from the running game by pure reads.

Part of the order tool (orders.py). plan() asks a world object what the game holds (an object and its owner, what
your player sees, type names, the map's size, a blocked site, a field of a unit or building); GameWorld answers
from the running game through the daemon (OrderOps._order_world in orderops.py builds one per order), and the tests
pass a fake with the same methods. Nothing here writes to the game.
"""
from ordertables import (B_CITY, CITIES_ARR, CITY_ALARM, CITY_FLAGS, GATHER_RADIUS, LEADERS_VA, LEADER_BYTES, POS_XOR,
                         STATE_READS)


def nearest_gathering(buildings, x, y, takes):
    """The id of the building nearest tile (x, y), within GATHER_RADIUS tiles, that takes gatherers (takes(b) ->
    bool: BuildData::gather_max > 0), or None. buildings: [{'id', 'x', 'y'}]."""
    best = None
    for b in buildings:
        d = max(abs(b['x'] - x), abs(b['y'] - y))
        if d <= GATHER_RADIUS and (best is None or d < best[0]) and takes(b):
            best = (d, b['id'])
    return best[1] if best else None


class GameWorld:
    """plan()'s questions answered from the running game through the daemon's op mixins (pure reads, and the sight
    and tile jobs). The players' objects are read once per GameWorld (one order)."""
    def __init__(self, ops, g, me, insight):
        self.ops, self.g, self.me, self.insight = ops, g, int(me), bool(insight)
        self._objs = {}

    def _objects_of(self, who):
        """Player who's (from 1) units and buildings by id, read once ({} for a player outside 1..8)."""
        if who not in self._objs:
            if not 1 <= who <= 8:
                self._objs[who] = {}
            else:
                us = [dict(u, kind='unit', who=who) for u in self.ops._units_of(self.g, who)]
                bs = [dict(b, kind='building', who=who) for b in self.ops._buildings_of(self.g, who)]
                self._objs[who] = {o['id']: o for o in us + bs}
        return self._objs[who]

    def object(self, who, oid):
        """Player who's object oid ({'id', 'kind', 'who', ...} as units and buildings list it), or None."""
        return self._objects_of(int(who)).get(int(oid))

    def sees(self, who, oid):
        """Does your player see player who's object oid (sight.sees)?"""
        import sight
        return sight.sees(self.g, self.me, (who, oid))

    def type_index(self, name, kind):
        return self.ops.order_type_index(self.g, name, kind)

    def type_name(self, index):
        return self.ops.type_name(self.g, index)

    def map_tiles(self):
        """The map's size in tiles (x, y); RuntimeError when no match is loaded."""
        import tiles
        w = tiles.world_info(tiles.Reader(self.g.read, self.g.base))
        if not w['wdata'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        return w['tiles_x'], w['tiles_y']

    def is_enemy(self, who, strict=False):
        """LeaderData::is_enemy by pure reads (Atlas diplomacy.html): at war when either side's diplos word
        (leader +0x74 + 4 * other) is 0 (DIPLO_WAR). Unreadable: not an enemy (no attack is sent); strict: the
        read's error."""
        import struct
        from common import to_live
        a, b = self.me - 1, int(who) - 1
        if a == b or not 0 <= b < 8:
            return False
        try:
            mine = struct.unpack('<i', self.g.read(to_live(LEADERS_VA + a * LEADER_BYTES + 0x74 + 4 * b,
                                                           self.g.base), 4))[0]
            theirs = struct.unpack('<i', self.g.read(to_live(LEADERS_VA + b * LEADER_BYTES + 0x74 + 4 * a,
                                                             self.g.base), 4))[0]
        except Exception:
            if strict:
                raise
            return False
        return mine == 0 or theirs == 0

    def is_ally(self, who):
        """Allied both ways: each side's diplos word for the other is 2, as Unit::do_repair asks. Unreadable: no."""
        import struct
        from common import to_live
        a, b = self.me - 1, int(who) - 1
        if a == b or not 0 <= b < 8:
            return False
        try:
            return all(struct.unpack('<i', self.g.read(to_live(LEADERS_VA + x * LEADER_BYTES + 0x74 + 4 * y,
                                                               self.g.base), 4))[0] == 2 for x, y in ((a, b), (b, a)))
        except Exception:
            return False

    def built(self, who, oid):
        """Whether player who's building oid is finished (units.built); None when it cannot be read."""
        import units
        p = self._object_address(who, oid)
        return None if p is None else units.built(self.g, p)

    def blocked(self, index, x, y):
        """(code, BlockIndex name) for your building of type index at tile (x, y): the placement ghost's own check
        (MapOps._placement); code 0 = it can stand there."""
        return self.ops._placement(self.g, index, x, y, self.me)

    def _object_address(self, who, oid, strict=False):
        """Player who's (from 1) live object oid: its address, or None (not in use, or another owner's slot, or unreadable;
        strict: unreadable raises)."""
        import struct
        from common import to_live
        from units import OBJECTS_REF
        try:
            objs = struct.unpack('<I', self.g.read(to_live(OBJECTS_REF, self.g.base), 4))[0]
            arr = struct.unpack('<I', self.g.read(objs + 0x14 + 0x1C * (int(who) - 1), 4))[0]
            p = struct.unpack('<I', self.g.read(arr + 4 * int(oid), 4))[0] if arr else 0
            if not p:
                return None
            head = self.g.read(p + 8, 2)
            return p if head[0] & 1 and head[1] == int(who) - 1 else None
        except Exception:
            if strict:
                raise
            return None

    def field(self, who, oid, off, fmt, strict=False):
        """One field of a live object (a pure read), or None (strict: only for an object that is gone)."""
        import struct
        p = self._object_address(who, oid, strict)
        if p is None:
            return None
        try:
            return struct.unpack(fmt, self.g.read(p + off, struct.calcsize(fmt)))[0]
        except Exception:
            if strict:
                raise
            return None

    def position(self, who, oid):
        """The object's position in world units (+0x10 / +0x14 xor POS_XOR), or None."""
        x, y = self.field(who, oid, 0x10, '<I'), self.field(who, oid, 0x14, '<I')
        return None if x is None or y is None else (x ^ POS_XOR, y ^ POS_XOR)

    def city_alarm(self, city):
        """Your city's alarm (CityData::city_flags & 0x40), as Group::action_alarm reads it; None when unreadable."""
        import struct
        from common import to_live
        try:
            arr = struct.unpack('<I', self.g.read(to_live(CITIES_ARR + 0x1C * (self.me - 1), self.g.base), 4))[0]
            p = struct.unpack('<I', self.g.read(arr + 4 * int(city), 4))[0]
            flags = struct.unpack('<H', self.g.read(p + CITY_FLAGS, 2))[0]
        except Exception:
            return None
        return bool(flags & CITY_ALARM) if flags & 1 else None

    def territory(self, x, y):
        """The territory owner of tile (x, y) (the block's +0x0F, tiles.block_record) as a player from 1, or None."""
        import tiles
        try:
            r = tiles.Reader(self.g.read, self.g.base)
            who = tiles.block_record(r, tiles.world_info(r), int(x) >> 2, int(y) >> 2)['who']
        except Exception:
            return None
        return who + 1 if who >= 0 else None

    def state(self, name, oid, strict=False):
        """A job's 'read' (STATE_READS) for your object oid: a bool for a mask, the field's value, None when gone."""
        if name == 'alarm':
            city = self.field(self.me, oid, B_CITY, '<h')
            return None if city is None or city < 0 else self.city_alarm(city)
        off, fmt, mask = STATE_READS[name]
        v = self.field(self.me, oid, off, fmt, strict)
        if v is None or mask is None:
            return v
        return bool(v & mask)

    def own_building_at(self, x, y):
        """Your building at tile (x, y) that takes gatherers (BuildData::gather_max, +0x80, above 0)."""
        import struct
        from common import to_live
        from units import OBJECTS_REF

        def takes(b):
            try:
                objs = struct.unpack('<I', self.g.read(to_live(OBJECTS_REF, self.g.base), 4))[0]
                arr = struct.unpack('<I', self.g.read(objs + 0x14 + 0x1C * (self.me - 1), 4))[0]
                p = struct.unpack('<I', self.g.read(arr + 4 * b['id'], 4))[0]
                return bool(p) and struct.unpack('<b', self.g.read(p + 0x80, 1))[0] > 0
            except Exception:
                return False
        own = [o for o in self._objects_of(self.me).values() if o['kind'] == 'building']
        return nearest_gathering(own, x, y, takes)
