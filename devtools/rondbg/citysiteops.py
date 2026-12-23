"""CitySiteOps: where one more city can stand: the tiles round your cities asked with the placement ghost's own check
(MapOps._free_spots), the free ones ranked by what their circle would hold (cityspots.py)."""
import cityplan
import cityspots
import sight
import tiles

SPOTS_A_JOB = 600       # tiles asked about in one go: the game stands still meanwhile


class CitySiteOps:
    def _founds(self, g, name):
        """Whether a building type of this name is a city."""
        try:
            return bool(name) and self.build_type_index(g, name) == cityplan.CITY_TYPE
        except ValueError:
            return False

    def _city_spots(self, g, w, me, own):
        """(ranked, tiles asked, codes): where one more city can stand round these of yours, best first (cityspots.rank).
        On In sight a tile the player has not explored counts as nothing."""
        size = (w['tiles_x'], w['tiles_y'])
        past = cityspots.candidates(own, size)
        cands, free, codes = sorted(past, key=lambda t: (past[t], t)), [], []
        for i in range(0, len(cands), SPOTS_A_JOB):
            some, said = self._free_spots(g, w, me, cityplan.CITY_TYPE, cands[i:i + SPOTS_A_JOB])
            if len(said) != SPOTS_A_JOB and len(said) != len(cands) - i:
                raise RuntimeError('the placement check answered for %d tiles only' % len(said))
            free += some
            codes += said
        if not free:
            return [], cands, codes
        look = cityspots.looked_at(free, own, size)
        xs, ys = [x for x, _y in look], [y for _x, y in look]
        mask = tiles.mask_box(tiles.Reader(g.read, g.base), w, min(xs), min(ys), max(xs), max(ys))
        if self._filtered():
            look = self._explored(g, me, sorted(look), size)
        return cityspots.rank(free, past, {t: cityspots.ground(mask(*t)) for t in look}, own), cands, codes

    @staticmethod
    def _explored(g, me, want, size):
        """Those of the tiles your player has explored."""
        out = set()
        for i in range(0, len(want), SPOTS_A_JOB):
            _seen, explored, _now, _err = sight.check_all(g, me, [], want[i:i + SPOTS_A_JOB], bounds=size)
            out |= {t for t, known in explored.items() if known}
        return out

    def _sites_for_city(self, g, w, me, own, city, limit):
        """op_sites for a city: round all of yours, or round the one named."""
        own = [self._pick_city(own, city)] if city not in (None, '') else own
        if not own:
            raise ValueError('you have no city')
        ranked, cands, codes = self._city_spots(g, w, me, own)
        lines = ['Small City round %s: %d free spot(s) of %d looked at' % (
            ', '.join(c.get('name') or '?' for c in own), len(ranked), len(cands))]
        lines += self._no_room(codes) if not ranked else []
        lines += ['  (%d, %d): %d from your nearest city; its circle: %s' % (*s['tile'], s['dist'], cityspots.says(s))
                  for s in ranked[:limit]]
        if ranked:
            lines.append('  build with: order build --type "Small City" --ids CITIZENS (it takes the first spot)')
        return {'sites': [dict(s, tile=list(s['tile'])) for s in ranked[:limit]], 'city': None, 'free': len(ranked),
                'tiles': len(cands), 'lines': lines}
