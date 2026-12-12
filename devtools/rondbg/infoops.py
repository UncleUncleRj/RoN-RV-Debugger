"""InfoOps: reference answers: the Engine Atlas search (`atlas`) and `info` from the game's data files.

`info` describes a unit, building, Wonder or technology from the data files the game reads (gamedata.py,
techlines.py), and while a match plays adds what only the running game knows: the damage table for a unit's
counters, the player's age for a tech's name, and the player's price now (`_prices`, one 'costs' job).
"""


class InfoOps:
    # -- the Engine Atlas ---------------------------------------------------------------------------
    def atlas(self):
        """The Engine Atlas index (atlas.AtlasIndex), loaded once."""
        if getattr(self, '_atlas', None) is None:
            from atlas import AtlasIndex
            self._atlas = AtlasIndex.load()
        return self._atlas

    def op_atlas(self, query, max=5):
        """Search the Engine Atlas: page#section, heading, evidence levels and the matching text."""
        from atlas import PUBLIC, excerpt
        hits = self.atlas().search(query, max=int(max))
        if not hits:
            return {'hits': [], 'lines': ['nothing on the Atlas matches %r' % query]}
        lines = []
        for h in hits:
            lines.append('%s#%s  %s  [%s]' % (h.page, h.anchor, h.heading, ', '.join(h.evidence) or 'no badges'))
            lines.append('    ' + excerpt(h.text, query))
        lines.append('(%s; public pages: %s<page>)' % (self.atlas().source, PUBLIC))
        return {'hits': [h._asdict() for h in hits], 'lines': lines}

    def op_info(self, name, max=3):
        """What a unit, building, Wonder or technology is and does (gamedata.py): its stats, cost, line, nations and
        the text the game's tooltip shows, with its numbers, from the data files the game reads (the loaded plugins'
        first; with no game, the plugins switched on). 'wonders' lists every Wonder with its effects. A unit's
        counters (what it deals more or less damage to) come from the running game's damage table."""
        import difflib
        import gamedata
        import techlines
        from pathlib import Path
        from common import GAME
        g = self.game if (self.game and self.game.rpc and self.game.alive()) else None
        stems = None
        if g is not None:
            try:
                import mods
                stems = [Path(p['file']).stem for p in mods.describe(GAME, g.mod_paths()).get('plugins') or ()]
            except Exception:
                stems = None
        if stems is None:                      # no game: the plugins switched on, as the next start loads them
            import flags
            stems = flags.load_order(Path(GAME) / 'plugins')
        data = gamedata.cached(GAME, stems)
        techs = techlines.cached(GAME, stems)
        if not data.entries:
            raise RuntimeError('info: the game\'s data files could not be read (%s)' % GAME)
        q = str(name or '').strip()
        if techlines.key(q) in ('wonders', 'wonder', 'all wonders'):
            return {'lines': data.wonder_lines() + [gamedata.source_line(data)]}
        found = data.find(q, techs)
        if not found:
            names = sorted({e.name for e in data.entries if e.name})
            near = difflib.get_close_matches(q, names, n=5, cutoff=0.6)
            raise ValueError('info: nothing named %r%s' % (q, '; did you mean %s?' % ', '.join(near) if near else ''))
        age, damage, prices = None, None, {}
        if g is not None:
            try:
                age = self._leader_techs(g, self._seat(g)[1])[0]
            except Exception:
                age = None
            if any(e.kind == 'unit' for e in found[:int(max)]):
                damage = self._damage_table(g)
            prices = self._prices(g, [e.type for e in found[:int(max)]])
        lines = []
        for e in found[:int(max)]:
            if lines:
                lines.append('')
            lines += data.describe(e, damage=damage, techs=techs, age=age, price=prices.get(e.type))
        if len(found) > int(max):
            lines.append('(%d more match: %s)' % (len(found) - int(max), ', '.join(e.name for e in found[int(max):][:12])))
        lines.append(gamedata.source_line(data))
        return {'lines': lines, 'found': [{'name': e.name, 'kind': e.kind, 'type': e.type} for e in found[:int(max)]]}

    def _damage_table(self, g):
        """gamedata.Damage over the running game's table (Balance's 493 x 493 percents), read once per game; None
        when it cannot be read."""
        import gamedata
        key = (g.pid, getattr(g, 'run', None) and str(g.run))
        cached = getattr(self, '_damage_cache', None)
        if cached and cached[0] == key:
            return cached[1]
        try:
            raw = g.read(gamedata.DAMAGE_TABLE - 0x400000 + g.base, gamedata.DAMAGE_SIDE * gamedata.DAMAGE_SIDE * 2)
            dmg = gamedata.Damage(raw)
        except Exception:
            return None
        if not any(dmg.v):
            return None                        # not filled yet (all zero)
        self._damage_cache = (key, dmg)
        return dmg

    def _prices(self, g, types):
        """Your price now for each type index, from the engine: {type: (cost per resource, your stock)}, both lists
        of six in RES_NAMES order (TypeData::get_cost as the game charges it, hooks/orders.js costsQuery). Only while a
        match plays; {} otherwise or when it cannot be read (info then shows the data's cost alone)."""
        import orders
        try:
            if not types or not g.rpc.status().get('playing'):
                return {}
            who = self._seat(g)[1]
            r = g.job('costs', {'types': [int(t) for t in types], 'who': who, 'types_ref': orders.TYPES_REF,
                                'cost_fns': list(orders.COST_FNS), 'leaders_va': orders.LEADERS_VA,
                                'leader_bytes': orders.LEADER_BYTES, 'stock_off': orders.STOCK_OFF,
                                'stock_key': orders.STOCK_KEY}, 10000)
        except Exception:
            return {}
        stock = r.get('stock')
        out = {}
        for t in types:
            cost = (r.get('costs') or {}).get(str(t))
            if isinstance(cost, list) and len(cost) == 6:
                out[t] = (cost, stock if isinstance(stock, list) and len(stock) == 6 else None)
        return out
