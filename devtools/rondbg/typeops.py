"""TypeOps: type and tech names both ways: shown names, type indexes, categories, a tech as a player sees it.

A type's name comes from the game's type tables by its global type index (cached per game process); the other way,
a name the agent gives (shown or internal, whole or in part, or a number) becomes a type index for an order. A
tech's shown name changes with the age (alternatenames.xml), so tech names go through techlines.py and the
leader's age and Library lines.
"""
import re
import struct

import techlines
from leaderdata import AGE_KEY, LEADERS_VA, LEADER_BLOCK, LEADER_BYTES, TECH_KEY, TECH_LINES, TECH_OFF
from ordertables import BUILD_FIRST, BUILD_LAST, UNIT_FIRST, UNIT_LAST
from units import OBJECTS_REF

# Engine Atlas facts for type names (nations.html#names-icons):
# one PtrArray per family, each indexed by the global type index (length +0x4, pointer list +0x10):
# unittypes, buildtypes, techtypes, goodtypes, spelltypes, itemtypes, govtypes, bonustypes
TYPE_TABLES = (0x00C0A264, 0x00C0AA90, 0x00C0AAAC, 0x00C096E4, 0x00C0AB00, 0x00C0AAC8, 0x00C0AB38, 0x00C0AB1C)
TYPE_NAME, TYPE_SHOWN = 0x60, 0x74                              # TypeData name, display_name (String)
TYPE_FROM = 0x3C            # TypeData::from: the type index before this one in its line, -1 for none
TYPE_WHERE = 0x40           # TypeData::where: the building type a unit is trained at (<WHERE> in unitrules.xml)
TYPE_GRAFT = 0x25C          # ObjectTypeData::graft: the generic unit a nation's own one replaces


class TypeOps:
    def object_type_name(self, g, oid, who):
        """The shown type name of player who's object number oid (Atlas objects.html#object-table: the
        objects reference, per player [objects + 0x14 + 0x1C * p][id]; SubObjectData+0x18 ptype)."""
        from paths import string_text
        try:
            u32 = lambda a: struct.unpack('<I', g.read(a, 4))[0]   # noqa: E731
            objs = u32(OBJECTS_REF - 0x400000 + g.base)
            arr = u32(objs + 0x14 + 0x1C * who)
            obj = u32(arr + 4 * oid) if arr else 0
            ptype = u32(obj + 0x18) if obj else 0
            if ptype:
                ctx = g.ctx()
                return string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME) or 'object #%d' % oid
        except Exception:
            pass
        return 'object #%d' % oid

    def _type_info(self, g, ptype):
        """units.type_info, cached per game process; None when unreadable."""
        import units
        cache = getattr(self, '_type_infos', None)
        if cache is None or cache[0] != getattr(g, 'pid', None):
            cache = self._type_infos = (getattr(g, 'pid', None), {})
        if ptype not in cache[1]:
            try:
                cache[1][ptype] = units.type_info(g, ptype) if ptype else None
            except Exception:
                cache[1][ptype] = None
        return cache[1][ptype]

    def _type_cat(self, g, ptype):
        """The unit category of a type (TypeData::cat), -1 when unreadable."""
        info = self._type_info(g, ptype)
        return info['cat'] if info else -1

    def build_type_index(self, g, name):
        """A building type's index (0x19E..0x21E) from its shown or internal name, or a number."""
        import tiles
        s = str(name).strip()
        if re.fullmatch(r'(0x[0-9a-fA-F]+|\d+)', s):
            i = int(s, 0)
            if not tiles.BUILD_FIRST <= i <= tiles.BUILD_LAST:
                raise ValueError('type %s is not a building type (0x%X..0x%X)' % (s, tiles.BUILD_FIRST, tiles.BUILD_LAST))
            return i
        rows = []
        for i in range(tiles.BUILD_FIRST, tiles.BUILD_LAST + 1):
            names = {n for n in (self.type_name(g, i, shown=True), self.type_name(g, i, shown=False)) if n}
            rows.append((i, names))
        want = s.lower()
        exact = [i for i, ns in rows if any(n.lower() == want for n in ns)]
        if exact:
            return exact[0]
        part = [(i, ns) for i, ns in rows if any(want in n.lower() for n in ns)]
        if len(part) == 1:
            return part[0][0]
        if not part:
            raise ValueError('no building type named %r' % s)
        raise ValueError('%r names %d building types: %s' % (s, len(part), ', '.join(
            sorted({min(ns, key=len) for _, ns in part})[:12])))

    def _type_count(self, g):
        """How many types the game has (types+0x08, the count of the TypeIndex list); 0 when unreadable."""
        import orders
        try:
            return struct.unpack('<i', g.read(orders.TYPES_REF - 0xC - 0x400000 + g.base, 4))[0]
        except Exception:
            return 0

    def order_type_index(self, g, name, kind):
        """A unit, building or tech type's index from its shown or internal name, or a number (TypeIndex)."""
        import orders
        ranges = {'unit': (orders.UNIT_FIRST, orders.UNIT_LAST), 'building': (orders.BUILD_FIRST, orders.BUILD_LAST)}
        s = str(name).strip()
        if kind == 'tech':
            count = self._type_count(g)
            lo, hi = orders.BUILD_LAST + 1, max(orders.BUILD_LAST + 1, min(count, 2000) - 1)
        else:
            lo, hi = ranges[kind]
        if re.fullmatch(r'(0x[0-9a-fA-F]+|\d+)', s):
            i = int(s, 0)
            if not lo <= i <= hi:
                raise ValueError('type %s is not a %s type (0x%X..0x%X)' % (s, kind, lo, hi))
            return i
        want = s.lower()
        by_name = self._types_by_name(g, lo, hi)
        if want in by_name:
            return by_name[want]
        level = self.line_level(g, s) if kind == 'tech' else None
        if level and level.lower() in by_name:
            return by_name[level.lower()]
        if level == '':
            raise ValueError('no level of %s is left to research' % s)
        part = []
        for i in range(lo, hi + 1):
            names = {n for n in (self.type_name(g, i, shown=True), self.type_name(g, i, shown=False)) if n}
            if any(want in n.lower() for n in names):
                part.append((i, names))
        if kind == 'tech':
            shown = self._tech_by_shown(g, s, lo, hi)
            if shown is not None:
                return shown
        if len(part) == 1:
            return part[0][0]
        if not part:
            raise ValueError('no %s type named %r' % (kind, s))
        raise ValueError('%r names %d %s types: %s' % (s, len(part), kind, ', '.join(
            sorted({min(ns, key=len) for _, ns in part})[:12])))

    def line_level(self, g, words, skip=()):
        """The technology that a Library line's name means for the player now ('Commerce': its next level; 'Commerce
        2'), as techlines.Techs.level_name says it. skip: base names of levels to pass over."""
        techs = self._techs(g) if techlines.is_line(words) else None
        if techs is None:
            return None
        return techs.level_name(words, self._leader_techs(g, self._seat(g)[1])[1], skip)

    def _types_by_name(self, g, lo, hi):
        """{name in lower case: the first of the types lo..hi that has it, shown or internal}. Made once per game
        process, as type_name keeps the names."""
        cache = getattr(self, '_name_types', None)
        if not cache or cache[0] != g.pid:
            cache = self._name_types = (g.pid, {})
        if (lo, hi) not in cache[1]:
            found = {}
            for i in range(lo, hi + 1):
                for shown in (True, False):
                    name = self.type_name(g, i, shown=shown)
                    if name:
                        found.setdefault(name.lower(), i)
            cache[1][lo, hi] = found
        return cache[1][lo, hi]

    def _type_ptr(self, g, index):
        """The Type * of a type index, 0 for none; the reads' errors pass."""
        for table in TYPE_TABLES:
            length, _size, _inc, lst = struct.unpack_from('<iihxxI', g.read(table - 0x400000 + g.base + 4, 0x10))
            if lst and 0 <= index < length:
                t = struct.unpack('<I', g.read(lst + 4 * index, 4))[0]
                if t:
                    return t
        return 0

    def _type_from(self, g, index):
        """The type before this one in its line (TypeData::from), None for the first; MemoryError when unreadable.
        Read once per game process."""
        cache = getattr(self, '_types_from', None)
        if not cache or cache[0] != g.pid:
            cache = self._types_from = (g.pid, {})
        if index not in cache[1]:
            t = self._type_ptr(g, index)
            if not t:
                raise MemoryError('the type %d cannot be read' % index)
            before = struct.unpack('<i', g.read(t + TYPE_FROM, 4))[0]
            cache[1][index] = before if before >= 0 else None
        return cache[1][index]

    def _type_graft(self, g, index):
        """The generic unit a nation's own unit replaces (ObjectTypeData::graft), None for any other unit type;
        MemoryError when unreadable. Read once per game process."""
        cache = getattr(self, '_types_graft', None)
        if not cache or cache[0] != g.pid:
            cache = self._types_graft = (g.pid, {})
        if index not in cache[1]:
            t = self._type_ptr(g, index)
            if not t:
                raise MemoryError('the type %d cannot be read' % index)
            graft = struct.unpack('<i', g.read(t + TYPE_GRAFT, 4))[0]
            cache[1][index] = graft if UNIT_FIRST <= graft <= UNIT_LAST and graft != index else None
        return cache[1][index]

    def _type_where(self, g, index):
        """The building type a unit is trained at, the first of its line (TypeData::where), None when it is trained at
        none; MemoryError when unreadable."""
        t = self._type_ptr(g, index)
        if not t:
            raise MemoryError('the type %d cannot be read' % index)
        where = struct.unpack('<i', g.read(t + TYPE_WHERE, 4))[0]
        return where if BUILD_FIRST <= where <= BUILD_LAST else None

    def type_name(self, g, index, shown=True):
        """A type's name by type index (Atlas nations.html#names-icons): the shown name, else the internal one
        (shown=False: the internal one). Cached per game by (index, shown)."""
        cache = getattr(self, '_type_names', None)
        if not cache or cache[0] != g.pid:
            cache = self._type_names = (g.pid, {})
        key = (index, bool(shown))
        if key in cache[1]:
            return cache[1][key]
        from paths import string_text
        name = None
        try:
            t = self._type_ptr(g, index)
            if t:
                ctx = g.ctx()
                name = (string_text(ctx, t + TYPE_SHOWN) if shown else '') or string_text(ctx, t + TYPE_NAME) or None
        except Exception:
            name = None
        cache[1][key] = name
        return name

    def _techs(self, g):
        """techlines.Techs of the running game: its Data\\techrules.xml and alternatenames.xml, the loaded plugins'
        folders first. None when they cannot be read."""
        import mods
        from pathlib import Path
        from common import GAME
        try:
            stems = [Path(p['file']).stem for p in mods.describe(GAME, g.mod_paths()).get('plugins') or ()]
        except Exception:
            stems = []
        try:
            return techlines.cached(GAME, stems)
        except Exception:
            return None

    def _leader_techs(self, g, who):
        """(age index 0..7, {line: levels researched}) of leader who (from 0), from its encoded block (as _players
        reads them); (None, {}) when it cannot be read."""
        try:
            lead = LEADERS_VA + who * LEADER_BYTES - 0x400000 + g.base
            blk = struct.unpack('<I', g.read(lead + LEADER_BLOCK, 4))[0]
            raw = g.read(blk, 0xF8) if blk else None
        except Exception:
            return None, {}
        if not raw:
            return None, {}
        age = struct.unpack_from('<I', raw, 0xDC)[0] ^ AGE_KEY
        words = struct.unpack_from('<4I', raw, TECH_OFF)
        techs = {TECH_LINES[i]: struct.unpack('<i', struct.pack('<I', words[i] ^ TECH_KEY))[0] for i in range(4)}
        return (age if age <= 7 else None), techs

    def _tech_base(self, g, t):
        """A tech's name as techrules.xml has it (the internal name, else the shown one)."""
        return self.type_name(g, t, shown=False) or self.type_name(g, t)

    def _tech_by_shown(self, g, name, lo, hi):
        """A tech's type index from a name the game shows for it in some age ('Thermodynamics' = Written Word in the
        Industrial Age; alternatenames.xml), the player's current age first. None when no tech has that name."""
        techs = self._techs(g)
        bases = techs.bases(name) if techs is not None else set()
        if not bases:
            return None
        try:
            age = self._leader_techs(g, self._seat(g)[1])[0]
        except Exception:
            age = None
        now = sorted(b for b in bases if age is not None and techlines.key(techs.shown(b, age)) == techlines.key(name))
        for b in now + sorted(bases - set(now)):
            for i in range(lo, hi + 1):
                if techlines.key(self._tech_base(g, i) or '') == b:
                    return i
        return None

    def tech_label(self, g, t, who):
        """A tech as leader who (from 0) sees it now: 'Thermodynamics (Science 1, Written Word)' (the game's name for
        it in the player's age, alternatenames.xml); None when it cannot be named."""
        base = self._tech_base(g, t)
        techs = self._techs(g)
        if not base or techs is None:
            return base
        return techs.label(base, self._leader_techs(g, who)[0])

    def tech_next(self, g, t, who):
        """The 'already researched' refusal's tail: the tech's line and level, and the line's next level (named as
        the player sees it now). '' when the tech is on no Library line or nothing can be read."""
        base = self._tech_base(g, t)
        techs = self._techs(g)
        if not base or techs is None:
            return ''
        at = techs.line_of(base)
        if not at:
            return ''
        age, counts = self._leader_techs(g, who)
        return techs.next_text(base, age, counts.get(at[1]) if at[1] else None)
