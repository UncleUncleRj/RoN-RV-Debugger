"""NeedOps: which technologies a player still lacks for a type (a unit, building, technology or bonus), in words.

The game keeps up to three prerequisites with every type (TypeData::preq) and moves them for a match that does not
span all the ages (TypeData::get_preq). LeaderData::has_preq is its whole check, a nation's exceptions included, so it is
asked first and the prerequisites are read only when it says no (Engine Atlas, players.html, "Availability").
"""
import techlines
from leaderdata import AGES
from ordertables import FN, LEADER_BYTES, LEADERS_VA, TYPES_REF

HAS_PREQ = 0x006DB810           # LeaderData::has_preq(TypeIndex): 1 when nothing it needs is missing
GET_PREQ = 0x00668700           # TypeData::get_preq(which, who from 0): a type index, -1 for none
PREQS = 3
TRADE_BONUS = 0x2AD             # rules.xml's "Can buy and sell resources at the Market."
CITY_LINE = 'civic'             # each level of it allows one more city


class NeedOps:
    def tech_needs(self, g, t, who):
        """(words, [type indices]) of the technologies leader `who` (from 0) lacks for type t: ('Barter (Commerce 1);
        you have Commerce 0', [0x22E]); ('', []) when none is missing or it cannot be read: another reason holds."""
        try:
            missing = self._missing_preqs(g, t, who)
            if not missing:
                return '', []
            age, counts = self._leader_techs(g, who)
            names = [self._need_name(g, i, age) for i in missing]
            if None in names:
                return '', []
            return techlines.needs_text(names, age, counts), missing
        except Exception:           # words for a refusal: it must not hide the refusal itself
            return '', []

    def trade_needs(self, g, who):
        """What leader `who` lacks to buy and sell at a Market, '' when nothing or when it cannot be read."""
        needs = self.tech_needs(g, TRADE_BONUS, who)[0]
        return needs and 'buying and selling needs ' + needs

    def city_needs(self, g, who):
        """The Civic level that allows leader `who` one more city: 'City State (Civic 1)'; '' when unread or none is
        left."""
        techs = self._techs(g)
        age, counts = self._leader_techs(g, who)
        have = counts.get(CITY_LINE)
        name = techs.level_name(CITY_LINE, counts) if techs is not None and have is not None else ''
        return techs.label(name, age) if name else ''

    def _missing_preqs(self, g, t, who):
        def call(va, *values):
            return int(g.job('call', {'va': va, 'types': ['pointer'] + ['int'] * (len(values) - 1), 'values': list(values),
                                      'ret': 'int', 'conv': 'thiscall'}, 10000)['ret'])
        leader = hex(LEADERS_VA + who * LEADER_BYTES - 0x400000 + g.base)
        if call(HAS_PREQ, leader, t):
            return []
        kind = self._type_ptr(g, t)
        if not kind:
            return []
        preqs = [call(GET_PREQ, hex(kind), i, who) for i in range(PREQS)]
        return [p for p in dict.fromkeys(preqs) if p >= 0 and not call(FN['has_tech'], leader, p)]

    def _need_name(self, g, t, age):
        """(line, level, name as the player sees it); line and level None for one off the Library's lines. None when
        it has no name."""
        base, techs = self._tech_base(g, t), self._techs(g)
        if not base:
            return None
        at = techs.line_of(base) if techs is not None else None
        if at is None:
            return None, None, base
        return at[0], at[2], techs.label(base, age)
