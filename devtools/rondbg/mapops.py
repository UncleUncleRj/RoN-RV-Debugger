"""MapOps: the map in text: one `tile`, where a building can stand (`sites`), and your `cities`.

The map is read from the game's own grids (tiles.py) and the 'tile' and 'sites' jobs (hooks/tiles.js), which ask
the placement ghost's own check (BuildTypeData::blocked_site). On In sight a tile the player has not explored
tells nothing, and other players' objects show only while in sight.
"""
import sight
from typeops import TYPE_NAME, TYPE_SHOWN


class MapOps:
    # -- one map tile in text (tiles.py) ------------------------------------------------------------
    @staticmethod
    def _tile_args(w, player):
        """The tile job's arguments for world w (tiles.world_info) and player (from 1)."""
        import tiles
        return {'console_ref': tiles.CONSOLE_REF, 'terrain_ref': tiles.TERRAIN_REF, 'cursor_off': tiles.CURSOR_OFF,
                'fn': tiles.FN, 'leaders_va': tiles.LEADERS_VA, 'leader_bytes': tiles.LEADER_BYTES,
                'city_mark_off': tiles.LEAD_CITY_MARK, 'cities_va': tiles.CITIES_VA,
                'buildtypes_ref': tiles.BUILDTYPES_REF, 'find_scratch': tiles.OBJECTS_VA + 0x1FC,
                'tiles_x': w['tiles_x'], 'tiles_y': w['tiles_y'], 'who': player - 1}

    def _site_world(self, g, me):
        """(world, cities): tiles.world_info and every live city with its name, centre tile and radius (the tile
        job's list, tiles.cities_info)."""
        import tiles
        from paths import string_text
        r = tiles.Reader(g.read, g.base)
        w = tiles.world_info(r)
        if not w['wdata'] or not w['tmask'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        res = g.job('tile', dict(self._tile_args(w, me), tx=0, ty=0), 10000)
        ctx = g.ctx()
        return w, tiles.cities_info(r, res.get('cities'), lambda a: string_text(ctx, a, 60))

    def _site_masks(self, g, w, box):
        """mask_at(x, y) over the box; on In sight a tile the player has not explored counts as nothing (the trees
        and mountains a ranking counts would tell what lies under the fog)."""
        import tiles
        masks = tiles.mask_box(tiles.Reader(g.read, g.base), w, *box)
        if not self._filtered():
            return masks
        explored = self._explored_tiles(g, box)
        return lambda x, y: masks(x, y) if (x, y) in explored else 0

    def _explored_tiles(self, g, box):
        """The tiles of the box your player has explored (one sight job), as a set."""
        import tiles
        w = tiles.world_info(tiles.Reader(g.read, g.base))
        x0, y0 = max(0, box[0]), max(0, box[1])
        x1, y1 = min(w['tiles_x'] - 1, box[2]), min(w['tiles_y'] - 1, box[3])
        want = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        _seen, explored, _now, _err = sight.check_all(g, self._me(g), [], want,
                                                      bounds=(w['tiles_x'], w['tiles_y']))
        return {t for t in want if explored.get(t)}

    @staticmethod
    def _pick_city(own, city):
        """Your city by its index (as tile and cities print it) or a part of its name; default your first city."""
        if not own:
            raise ValueError('you have no city')
        own = sorted(own, key=lambda c: c['index'])
        if city is None or str(city).strip() == '':
            return own[0]
        key = str(city).strip().lower()
        for c in own:
            if key.isdigit() and int(key) == c['index']:
                return c
        hits = [c for c in own if key in (c.get('name') or '').lower()]
        if len(hits) == 1 or (hits and (hits[0].get('name') or '').lower() == key):
            return hits[0]
        raise ValueError('no city of yours %s %r (yours: %s)' % (
            'matches' if hits else 'named', city, ', '.join('%d %s' % (c['index'], c.get('name') or '?') for c in own)))

    def _free_spots(self, g, w, me, btype, cands):
        """(free, codes): the tiles of cands where the placement ghost's check lets building type btype stand (one
        job), and the check's code per tile."""
        res = g.job('sites', dict(self._tile_args(w, me), build=btype, tiles=[list(t) for t in cands]), 30000)
        codes = res.get('codes') or []
        return [t for t, code in zip(cands, codes) if code == 0], codes

    def _rank_spots(self, g, w, free, tname, centre, radius):
        """free spots for a building named tname, best first (tiles.rank_sites), around centre within radius."""
        import tiles
        if not free:
            return []
        kind = tiles.site_kind(tname)
        box = (centre[0] - radius - tiles.NEAR_COUNT, centre[1] - radius - tiles.NEAR_COUNT,
               centre[0] + radius + tiles.NEAR_COUNT, centre[1] + radius + tiles.NEAR_COUNT)
        masks = self._site_masks(g, w, box) if kind != 'centre' else (lambda i, j: 0)
        return tiles.rank_sites(free, kind, masks, centre)

    @staticmethod
    def _no_room(codes):
        """The line that says why no tile of those asked is free."""
        import tiles
        why = {}
        for code in codes:
            if code:
                why[tiles.blocked_name(code)] = why.get(tiles.blocked_name(code), 0) + 1
        return ['  no room: ' + ', '.join('%s %d' % kv for kv in sorted(why.items(), key=lambda kv: -kv[1])[:4])]

    def op_sites(self, type, city=None, x=None, y=None, max=5):
        """Where a building of yours can stand near one of your cities (or near tile x, y): every tile in the city's
        radius asked with the placement ghost's own check (BuildTypeData::blocked_site, one job), the free ones ranked:
        camps and mills by the trees near, mines and smelters by the mountains near, the rest nearest the centre.
        On In sight unexplored tiles never pass (the check answers BLOCKED_UNSEEN for them). For a city itself: round
        your cities, ranked by what its circle would hold (cityspots.py)."""
        import cityplan
        import tiles
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        limit = int(max) if max else 5
        if limit < 1:
            raise ValueError('sites: max is 1 or more')
        w, cities = self._site_world(g, me)
        btype = self.build_type_index(g, self._menu_name(g, me, type) or type)
        tname = self.type_name(g, btype) or str(type)
        if btype == cityplan.CITY_TYPE and (x is None or y is None):
            return self._sites_for_city(g, w, me, [c for c in cities if c['who'] == me - 1], city, limit)
        if x is not None and y is not None:
            centre, radius = (int(x), int(y)), tiles.NEAR_RADIUS
            where = 'near tile (%d, %d)' % centre
            c = None
        else:
            c = self._pick_city([c for c in cities if c['who'] == me - 1], city)
            centre, radius = (c['tx'], c['ty']), c['radius']
            where = 'in %s (city %d, centre (%d, %d), radius %d)' % (c.get('name') or '?', c['index'], c['tx'],
                                                                     c['ty'], radius)
        cands = tiles.site_candidates(centre[0], centre[1], radius, (w['tiles_x'], w['tiles_y']))
        free, codes = self._free_spots(g, w, me, btype, cands)
        kind = tiles.site_kind(tname)
        ranked = self._rank_spots(g, w, free, tname, centre, radius)[:limit]
        lines = ['%s %s: %d free spot(s) of %d tiles' % (tname, where, len(free), len(cands))]
        lines += self._no_room(codes) if not ranked else []
        word = {'forest': 'trees', 'mountain': 'mountain tiles'}.get(kind)
        for s in ranked:
            lines.append('  (%d, %d): %d from the centre%s' % (s['tile'] + (s['dist'],) + (
                ', %d %s within %d' % (s['near'], word, tiles.NEAR_COUNT) if word else '',)))
        if ranked:
            lines.append('  build with: order build --type "%s" %d %d --ids CITIZENS%s' % (
                tname, ranked[0]['tile'][0], ranked[0]['tile'][1],
                ' (or order build --type "%s" --city %d --ids CITIZENS)' % (tname, c['index']) if c else ''))
        return {'sites': [{'tile': list(s['tile']), 'dist': s['dist'], 'near': s['near']} for s in ranked],
                'city': {k: c[k] for k in ('index', 'name', 'tx', 'ty', 'radius')} if c else None,
                'free': len(free), 'tiles': len(cands), 'lines': lines}

    def _city_buildings(self, g, me):
        """Your buildings with their city (BuildData::city) and type index."""
        return self._own_buildings(g, me)

    def _citizen_ids(self, g, me):
        """Your Citizens' ids (types 0x32, 0x33, the Citizen line; Scholars are not Citizens)."""
        import events
        return [u['id'] for u in self._units_of(g, me)
                if events.CITIZEN_FIRST <= u.get('type_index', -1) <= events.CITIZEN_LAST]

    def op_cities(self):
        """Each of your cities: what stands in it, and what it can still have, one of each building: the types your
        Citizens' build menu offers now (the game's own menu, pages build and military) that the city has none of,
        each with the nearest free spot to its centre (the placement check), or no room. Wonders and buildings not
        available yet are listed apart. Build one with order build --type X --city N."""
        import cityplan
        import tiles
        g = self._game()
        if not g.rpc.status().get('playing'):
            raise RuntimeError('no match is playing')
        me = self._me(g)
        citizens = self._citizen_ids(g, me)
        if not citizens:
            raise ValueError('cities: you have no Citizen, so the build menu cannot be read')
        groups = [{'ids': citizens[:1], 'buildings': False}]
        menu = {}
        for page in (0, 1, cityplan.WONDER_PAGE):
            res = self._options_job(g, me, groups, 1, page)
            menu[page] = ((res.get('groups') or [{}])[0]).get('entries') or []
        offer = cityplan.offered(menu, lambda t: self._button_name(g, t))
        w, cities = self._site_world(g, me)
        own = sorted([c for c in cities if c['who'] == me - 1], key=lambda c: c['index'])
        blds = self._city_buildings(g, me)
        lines, data = [], []
        for c in own:
            plan = cityplan.city_plan(c, blds, offer)
            first = {}
            cands = tiles.site_candidates(c['tx'], c['ty'], c['radius'], (w['tiles_x'], w['tiles_y']))
            # camps, mills, mines, smelters: ranked as sites ranks them (the trees or mountains near), else the
            # nearest free tile to the centre (one job for all of them)
            ranked = [m for m in plan['missing'] if tiles.site_kind(m['name']) != 'centre']
            plain = [m for m in plan['missing'] if m not in ranked]
            if plain:
                res = g.job('sites', dict(self._tile_args(w, me), builds=[m['type'] for m in plain],
                                          first_only=True, tiles=[list(t) for t in cands]), 30000)
                first = res.get('first') or {}
            for m in ranked:
                res = g.job('sites', dict(self._tile_args(w, me), build=m['type'], tiles=[list(t) for t in cands]),
                            30000)
                free = [t for t, code in zip(cands, res.get('codes') or []) if code == 0]
                if free:
                    r = c['radius'] + tiles.NEAR_COUNT
                    masks = self._site_masks(g, w, (c['tx'] - r, c['ty'] - r, c['tx'] + r, c['ty'] + r))
                    best = tiles.rank_sites(free, tiles.site_kind(m['name']), masks, (c['tx'], c['ty']))[0]
                    first[str(m['type'])] = list(best['tile'])
            missing = [dict(m, spot=list(first[str(m['type'])]) if first.get(str(m['type'])) else None)
                       for m in plan['missing']]
            lines.append('%s (city %d) at (%d, %d), radius %d' % (c.get('name') or '?', c['index'], c['tx'], c['ty'],
                                                                  c['radius']))
            lines.append('  has: ' + (cityplan.has_text(plan['has']) or 'nothing'))
            if missing:
                lines.append('  missing (build with order build --type X --city %d --ids CITIZENS):' % c['index'])
                for m in missing:
                    lines.append('    %s' % ('%s at (%d, %d)' % ((m['name'],) + tuple(m['spot'])) if m['spot'] else
                                             '%s: no room' % m['name']))
            else:
                lines.append('  missing: nothing it can have now')
            if plan['not_yet']:
                lines.append('  not yet: ' + ', '.join(plan['not_yet']))
            data.append({'index': c['index'], 'name': c.get('name'), 'tile': [c['tx'], c['ty']],
                         'radius': c['radius'], 'has': plan['has'], 'missing': missing, 'not_yet': plan['not_yet']})
        can, later = cityplan.wonders(offer)
        if can:
            lines.append('Wonders you can build: ' + ', '.join(can))
        if not own:
            lines.append('you have no city')
        return {'cities': data, 'wonders': can, 'wonders_later': later, 'lines': lines}

    def _placement(self, g, btype, x, y, player):
        """(code, BlockIndex name) of building type btype at tile (x, y) for player (from 1): the placement ghost's
        own check (BuildTypeData::blocked_site, through the tile job). 0 = it can stand there."""
        import tiles
        w = tiles.world_info(tiles.Reader(g.read, g.base))
        args = dict(self._tile_args(w, player), tx=int(x), ty=int(y), build=int(btype))
        res = g.job('tile', args, 10000)
        code = res.get('blocked')
        if code is None:
            raise RuntimeError('the placement check gave no answer')
        return code, tiles.blocked_name(code)

    def op_tile(self, x=None, y=None, px=None, py=None, build=None, who=None):
        """What is on one map tile, from the game's own grids: terrain (land class, water), the territory owner,
        the city it belongs to, the objects covering it, free or not, and with build= whether that building could
        be placed there for who (default you) and the game's reason when not (BuildTypeData::blocked_site, the
        placement ghost's check). The tile: x, y in tiles; or px, py in game client pixels through the game's
        own mouse picking; default the virtual cursor. On In sight only what the player could know: an unexplored
        tile says so and nothing else; others' objects only in sight now (sight.py); the build check for your
        own player only. On Engine the whole tile, the lines In sight would hide marked [engine]."""
        import tiles
        from paths import string_text
        g = self._game()
        ctx = g.ctx()
        if (x is None) != (y is None) or (px is None) != (py is None):
            raise ValueError('give both x and y (tiles) or both px and py (pixels)')
        r = tiles.Reader(g.read, g.base)
        w = tiles.world_info(r)
        if not w['wdata'] or not w['tmask'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        me = self._me(g)
        player = int(who) if who is not None else me
        filtered = self._filtered()
        if filtered and player != me:
            # the placement check for another seat tells what that seat has explored (BLOCKED_UNSEEN)
            raise ValueError('with Matrix Vision off a build check is for your own player only (leave out who)')
        args = self._tile_args(w, player)
        if x is not None:
            args.update(tx=int(x), ty=int(y))
            source = None
        elif px is not None:
            args.update(px=int(px), py=int(py))
            source = 'under pixel (%d, %d)' % (int(px), int(py))
        else:
            args['cursor'] = True
            source = 'under the virtual cursor'
        btype = None
        if build is not None:
            btype = self.build_type_index(g, build)
            args['build'] = btype
        res = g.job('tile', args, 10000)
        if x is not None:
            tx, ty = int(x), int(y)
        else:
            tx, ty = tiles.tile_of(res['wx']), tiles.tile_of(res['wy'])
            if res.get('from_game_cursor'):
                source = "under the game's own cursor (its last mouse move; no virtual cursor in this run)"
            elif source == 'under the virtual cursor':
                source = 'under the virtual cursor (%d, %d)' % (res['px'], res['py'])
        names = {}
        for p in (self.players(g) or []):
            names[p['player']] = p.get('name') or p.get('nation')
        cache = {}

        def type_name(ptype):
            if ptype not in cache:
                try:
                    cache[ptype] = (string_text(ctx, ptype + TYPE_SHOWN) or string_text(ctx, ptype + TYPE_NAME)
                                    or '?')
                except Exception:
                    cache[ptype] = '?'
            return cache[ptype]
        info = tiles.read_tile(r, tx, ty, type_name, lambda a: string_text(ctx, a, 60), res.get('cities'))
        placement = None
        if btype is not None:
            placement = {'type': self.type_name(g, btype) or 'type 0x%X' % btype, 'type_index': btype,
                         'who': player - 1, 'code': res['blocked'], 'reason': tiles.blocked_name(res['blocked'])}
            info['placement'] = placement
        if res.get('px') is not None:
            info['world'] = [res['wx'], res['wy']]
            info['pixel'] = [res['px'], res['py']]
        if res.get('game_cursor'):
            info['game_cursor'] = res['game_cursor']
        cursor = []
        if info.get('game_cursor') and info.get('pixel'):
            cursor.append("the game's own cursor tile (its last mouse move): (%d, %d)" % tuple(info['game_cursor']))
        # what the player could know of it (one sight job): the tile explored, others' objects seen, the city
        # centres and the goods' tiles explored
        mine = me - 1
        others = [(o['who'] + 1, o['id']) for o in info['objects'] if o['kind'] != 'goods' and o['who'] != mine]
        want = [(tx, ty)] + [(c['tx'], c['ty']) for c in (info['city'], info['nearest_city']) if c] + \
            [(int(o['x']), int(o['y'])) for o in info['objects'] if o['kind'] == 'goods']
        seen, explored, now, err = sight.check_all(g, me, others, want, bounds=tuple(info['map_tiles']))
        view = tiles.insight_view(info, mine, lambda o: seen.get((o['who'] + 1, o['id']), False),
                                  lambda t: explored.get(tuple(t), False), lambda t: now.get(tuple(t), False))
        if view is None:
            head = 'tile (%d, %d)%s' % (tx, ty, ' ' + source if source else '')
            shown = [head + (': unexplored' if not err else
                             ': not shown, the sight could not be read (%s)' % err)]
        else:
            shown = tiles.lines_for(view, names, view.get('placement'), source) + cursor
        if filtered:
            if view is None:
                return {'tile': [tx, ty], 'explored': False, 'lines': shown}
            return dict(view, explored=True, lines=shown)
        lines = sight.mark(tiles.lines_for(info, names, placement, source) + cursor, shown)
        if err:
            lines.append('(the sight could not be read (%s): every line is marked)' % err)
        return dict(info, explored=view is not None, lines=lines)
