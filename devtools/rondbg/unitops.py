"""UnitOps: units and buildings in text: `units` (with idle Citizens and gatherers at work), `roster` (what each
of yours does, roster.py) and `seen`.

The objects come from the game's object table (units.py). Another player's objects are checked with the game's own
sight test (sight.py, one job): on In sight only those your player sees now are shown; on Engine all of them, the
rest under lines marked [engine].
"""
import threading
import types

import roster
import sight
import unitorders
import unitwatch
from leaderdata import MIL_FIRST
from typeops import TYPE_NAME, TYPE_SHOWN

_WATCHING = threading.Lock()        # the match's unitwatch.Watch is made once


class UnitOps:
    # -- units and buildings in text (units.py) ------------------------------------------------------
    def _type_namer(self, g, strict=False):
        """type_name(ptype) -> the shown name of the object type at ptype, else its internal one, read once per game
        process; a name that cannot be read is '?' (strict: MemoryError) and is read again."""
        from paths import string_text
        ctx = g.ctx()
        cache = getattr(self, '_unit_type_names', None)
        if cache is None or cache[0] != g.pid:
            cache = self._unit_type_names = (g.pid, {})
        names = cache[1]

        def type_name(ptype):
            name = names.get(ptype)
            if name is None:
                try:
                    name = string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME)
                except Exception:
                    name = None
                if name:
                    names[ptype] = name
                elif strict:
                    raise MemoryError('a type name cannot be read')
            return name or '?'
        return type_name

    def _units_of(self, g, who, strict=False):
        """Player who's (from 1) live units (units.player_units). strict: MemoryError for anything unreadable."""
        import units
        military = self._military_types(g)
        if strict and military is None:
            raise MemoryError('the military types cannot be read')
        return units.player_units(g, who - 1, self._type_namer(g, strict), military, MIL_FIRST, strict=strict)

    def _own_buildings(self, g, me, strict=False):
        """Your (me, from 1) live buildings with their queue length ('queued'). strict: as _units_of."""
        import units
        return units.player_buildings(g, me - 1, self._type_namer(g, strict), queue=True, strict=strict)

    def _buildings_of(self, g, who, strict=False):
        """Player who's (from 1) live buildings, as _units_of gives the units."""
        import units
        return units.player_buildings(g, who - 1, self._type_namer(g, strict), strict=strict)

    def op_units(self, who=None, enemies=False, max=40, idle=False):
        """A player's units without a picture: grouped by type, with tile positions, ids and hurt counts.
        who: a player number (default yours); enemies: every other player's too. On In sight another player's
        units only when your player sees them now (the game's own test, one job); on Engine all of them, the seen
        ones as In sight shows them and the rest under a line marked [engine]."""
        import units
        g = self._game()
        me = self._me(g)
        if idle:
            return self._idle_citizens(g, me)
        filtered = self._filtered()
        whos = [int(who)] if who is not None else [me]
        if enemies:
            whos += [p['player'] for p in (self.players(g) or []) if p['player'] not in whos and not p['defeated']]
        got = {w: self._units_of(g, w) for w in whos}
        seen, _x, err = sight.check(g, me, [(w, u['id']) for w in whos if w != me for u in got[w]])
        lines, data = [], {}
        for w in whos:
            us = got[w]
            if w == me:
                mil = [u for u in us if u['military']]
                data[w] = us
                own = self._own_buildings(g, me)
                self._add_working(g, me, own)
                lines.append('player %d (you): %d units, %d military; %d building%s' % (
                    w, len(us), len(mil), len(own), '' if len(own) == 1 else 's'))
                lines += units.group_lines(us, int(max))
                if own:
                    lines.append('your buildings (ids for order train / research / rally / eject and can):')
                    lines += units.building_lines(own, int(max))
                continue
            for u in us:
                u['seen'] = bool(seen.get((w, u['id'])))
            shown = [u for u in us if u['seen']]
            hidden = [u for u in us if not u['seen']]
            data[w] = shown if filtered else us
            mil = [u for u in shown if u['military']]
            lines.append('player %d: %s' % (w, '%d unit%s seen now, %d military' % (
                len(shown), '' if len(shown) == 1 else 's', len(mil)) if shown else 'none seen now'))
            lines += units.group_lines(shown, int(max))
            if not filtered and hidden:
                lines.append(sight.ENGINE + 'player %d, not seen now: %d unit%s, %d military' % (
                    w, len(hidden), '' if len(hidden) == 1 else 's', len([u for u in hidden if u['military']])))
                lines += [sight.ENGINE + ln for ln in units.group_lines(hidden, int(max))]
        if err:
            lines.append(sight.unreadable_line(err, filtered))
        out = {'units': data, 'me': me, 'lines': lines}
        if me in whos:
            out['buildings'] = own
        return out

    def _add_working(self, g, me, buildings):
        """Each gathering building's 'working': (gatherers, room), one job (BuildData::num_gatherers, gather_max)."""
        import orders
        if not buildings:
            return
        try:
            res = g.job('working', {'who': me - 1, 'ids': [b['id'] for b in buildings], 'objects_va': orders.LEADER_OBJECTS_VA,
                                    'self_fns': list(orders.SELF_FNS),
                                    'fn': {'num_gatherers': orders.FN['num_gatherers']}}, 10000)
        except Exception:
            return
        got = res.get('working') or {}
        for b in buildings:
            w = got.get(str(b['id']))
            if w:
                b['working'] = tuple(w)

    # -- what each unit does (roster.py) --------------------------------------------------------------
    def _unit_orders(self, g, me, ids):
        """unitorders.read for your (me, from 1) units."""
        return unitorders.read(g, me - 1, ids)

    def _work_units(self, g, me, found, buildings):
        """`found` (your units, as _units_of lists them) with what each does (roster.describe); one that is gone is
        left out. buildings: yours (_own_buildings)."""
        reads = self._unit_orders(g, me, [u['id'] for u in found]) if found else {}
        own = {b['id']: b for b in buildings}
        return [dict(u, **roster.describe(u['type_index'], reads[u['id']], me, own))
                for u in found if reads[u['id']]]

    def _stamp_units(self, g, key, units, frame, died=()):
        """`since` and `born` on your units, by the watch of the match `key` (unitwatch.Watch.stamp)."""
        with _WATCHING:
            kept = getattr(self, '_watch', None)
            if not kept or kept[0] != key:
                kept = self._watch = (key, unitwatch.Watch())
        kept[1].stamp(units, frame / 15.0, frame, lambda t: self._type_from(g, t), died)

    def _roster_view(self, goods=False):
        """Your units as they are now and what each does, with your buildings and cities: what roster and a take read
        (the fields of plan.View they use). goods: the rare resources too, which only the roster tells."""
        import planview
        with planview.one_error():
            game, _status = planview.playing(self)
            with planview.direct(game) as g:
                key = self._match_key(g)
                frame = int(g.rpc.status().get('frame') or 0)
                me = self._me(g)
                buildings = self._own_buildings(g, me, strict=True)
                found = self._units_of(g, me, strict=True)
                cats = {u['id']: self._type_cat(g, u.get('ptype')) for u in found}
                units = self._work_units(g, me, found, buildings)
                world, cities = self._site_world(g, me)
                rare = planview.rare_goods(self, g, me, world, planview.filtered_now(self)) if goods else []
                # the reads are of one match only if it is still the same one, or its units would go to another's watch
                if self.game is not game or not g.rpc.status().get('playing') or self._match_key(g) != key:
                    raise planview.ViewError('the match ended during the read')
                self._stamp_units(g, key, units, frame)
                groups = {i: name for name, ids in list(self._group_store(g).items()) for i in list(ids)}
                units = [dict(u, group=groups.get(u['id']), cat=cats.get(u['id'])) for u in units]
        return types.SimpleNamespace(t=frame / 15.0, me=me, units=units, buildings=buildings,
                                     cities=planview.own_cities(cities, me), goods=rare, enemies=[])

    def op_roster(self, city=None, job=None, id=None, max=40):
        """What your units do and where, grouped; with a city, a job or one unit's id, a line for each unit, at most
        `max` of them; with the job idle alone, the idle ones by class."""
        view = self._roster_view(goods=True)
        lines = roster.lines(view, city=city, job=job, id=id, most=int(max) if int(max) > 0 else 0)
        return {'lines': lines or ['you have no units']}

    def _idle_flags(self, g, me, ids):
        """{id: idle} for your (me, from 1) units: units.idle_flags."""
        import units
        return units.idle_flags(g, me - 1, ids)

    def _idle_citizens(self, g, me):
        """units --idle: your Citizens with no order, and the City Center button that sends them to work."""
        import events
        import units
        cz = [u for u in self._units_of(g, me) if events.CITIZEN_FIRST <= u.get('type_index', -1) <= events.CITIZEN_LAST]
        flags = self._idle_flags(g, me, [u['id'] for u in cz])
        idle = [u for u in cz if flags.get(u['id'])]
        lines = ['%d idle Citizen%s of %d' % (len(idle), '' if len(idle) == 1 else 's', len(cz))]
        lines += units.group_lines(idle, 40)
        if idle:
            try:
                _w, cities = self._site_world(g, me)
                own = sorted([c for c in cities if c['who'] == me - 1], key=lambda c: c['index'])
            except Exception:
                own = []
            for c in own[:4]:
                lines.append('  send them to work: order use %d "send idle Citizens to work" (%s\'s City Center; '
                             'or "... to farms" / "to woodcutters" / "to mines")' % (c['o'], c.get('name') or '?'))
        return {'idle': [u['id'] for u in idle], 'citizens': len(cz), 'lines': lines}

    def op_seen(self, who=None, max=40):
        """The other players' units and buildings with their tiles: on In sight those your player sees now (units
        in sight, buildings in sight now; the game's own tests, one job); on Engine all of them, each line your
        player would not see marked [engine]. who: one player (default every other player still in the game)."""
        import units
        g = self._game()
        me = self._me(g)
        filtered = self._filtered()
        rows = self.players(g) or []
        if who is not None and not 1 <= int(who) <= 8:
            raise ValueError('who: a player number, 1 to 8')
        if who is not None and int(who) == me:
            raise ValueError('seen lists the other players\' objects; "units" lists yours')
        whos = [int(who)] if who is not None else [p['player'] for p in rows if p['player'] != me and not p['defeated']]
        names = {p['player']: p.get('name') or p.get('nation') for p in rows}
        objs = {}
        for w in whos:
            objs[w] = [dict(u, kind='unit') for u in self._units_of(g, w)] + \
                [dict(b, kind='building') for b in self._buildings_of(g, w)]
        seen, _x, err = sight.check(g, me, [(w, o['id']) for w in whos for o in objs[w]])
        lines, data = [], {}
        for w in whos:
            for o in objs[w]:
                o['seen'] = bool(seen.get((w, o['id'])))
            shown = [o for o in objs[w] if o['seen']]
            hidden = [o for o in objs[w] if not o['seen']]
            data[w] = shown if filtered else objs[w]
            su = [o for o in shown if o['kind'] == 'unit']
            sb = [o for o in shown if o['kind'] == 'building']
            lines.append('player %d%s: %s' % (w, ' (%s)' % names[w] if names.get(w) else '',
                                             '%d unit%s and %d building%s seen now' % (
                                                 len(su), '' if len(su) == 1 else 's', len(sb),
                                                 '' if len(sb) == 1 else 's') if shown else 'nothing seen now'))
            lines += units.group_lines(su, int(max)) + units.building_lines(sb, int(max))
            if not filtered and hidden:
                hu = [o for o in hidden if o['kind'] == 'unit']
                hb = [o for o in hidden if o['kind'] == 'building']
                lines.append(sight.ENGINE + 'player %d, not seen now: %d unit%s and %d building%s' % (
                    w, len(hu), '' if len(hu) == 1 else 's', len(hb), '' if len(hb) == 1 else 's'))
                lines += [sight.ENGINE + ln for ln in units.group_lines(hu, int(max)) +
                          units.building_lines(hb, int(max))]
        if not whos:
            lines.append('no other players in the match')
        if err:
            lines.append(sight.unreadable_line(err, filtered))
        return {'objects': data, 'me': me, 'lines': lines}
