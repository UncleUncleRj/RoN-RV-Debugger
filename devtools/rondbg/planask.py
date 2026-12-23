"""planask: the questions of plan.Ask against the running game: what a View does not hold.

Used from the runner's thread while the agent's calls run on others, so GameAsk has its own lock. Every failure comes
out as ViewError, except a technology's state, which is None when unread.

A tick asks many questions and holds the lock direct orders wait for, and each call of the game's script takes about
half a millisecond, so tick() lets them all go by the view just read, and the game's memory is read with a process
handle (planview.direct).
"""
import contextlib
import math
import struct
import threading
import time

import buttons
import cityplan
import cityspots
import ordertables
import playcheck
import tiles
import units
from plan import Ask, ViewError
from planview import direct, one_error, playing
from unitwatch import UPGRADES_MOST

ASK_S = 5.0             # an answer is kept this long
CITY_SPOTS_S = 20.0     # and where the next city may go: it asks about much ground, which changes slowly
OUTSIDE_MORE = 8        # site(outside=True): how far past the closest spot outside the circle it looks, in tiles
KIND_OF = {'build': 'building', 'train': 'unit', 'research': 'tech'}     # the kind a verb's name is looked up in


class GameAsk(Ask):
    """plan.Ask against the running game. Answers are kept ASK_S seconds (a technology's state for one game frame, a
    name's type for the match when nothing in it can change that); forget(ids) after an order to those buildings."""

    def __init__(self, daemon, now=time.monotonic):
        self.d, self.now = daemon, now
        self._lock = threading.RLock()
        self._kept = {}                 # (question, argument...) -> (until, answer)
        self._states = {}               # technology name -> (frame, state)
        self._match = None
        self._tick = None               # (match key, frame, your player) while a tick asks

    @contextlib.contextmanager
    def tick(self, view, key):
        """Every question inside is of the match `key` at `view`, which was just read from it: the game is not asked
        again what match plays, at what frame and who you are. A match that ends meanwhile is seen before an order
        leaves and at the next view."""
        self._tick = key, view.frame, view.me
        try:
            yield
        finally:
            self._tick = None

    def forget(self, ids=()):
        """After an order: what these buildings offer, what things cost and what is being researched may differ."""
        with self._lock:
            stale = {('queueable', i) for i in ids}
            self._kept = {k: v for k, v in self._kept.items() if k not in stale and k[0] not in ('price', 'menu', 'market')}
            self._states = {}

    def _now_playing(self):
        """(game, frame); a new match starts with nothing kept."""
        tick = self._tick
        if tick:
            g, (key, frame, _me) = self.d._game(), tick
        else:
            g, status = playing(self.d)
            key, frame = self.d._match_key(g), int(status.get('frame') or 0)
        if key != self._match:
            self._match, self._kept, self._states = key, {}, {}
        return g, frame

    def _me(self, g):
        tick = self._tick
        return tick[2] if tick else self.d._me(g)

    def _ask(self, question, read, lasting=lambda g, answer: False, keep_s=ASK_S):
        """read(g), kept under `question`: keep_s seconds, or for the match when lasting(g, answer)."""
        with self._lock, one_error():
            g, _frame = self._now_playing()
            kept = self._kept.get(question)
            if kept and self.now() < kept[0]:
                return kept[1]
            with direct(g) as near:
                answer = read(near)
                until = math.inf if lasting(near, answer) else self.now() + keep_s
            self._kept[question] = (until, answer)
            return answer

    def queueable(self, building_id):
        return [dict(q) for q in self._ask(('queueable', building_id), lambda g: self._queueable(g, building_id))]

    def _queueable(self, g, building_id):
        """What one of your buildings offers, as `can` reads it; [] for one that is not there. A line's upgrade is
        kind 'upgrade', available when the panel enables it."""
        d = self.d
        if building_id < ordertables.FIRST_BUILDING_ID:
            return []
        me = self._me(g)
        groups = d._options_job(g, me, [{'ids': [building_id], 'buildings': True}]).get('groups')
        if not groups:
            raise ViewError('the buttons of building #%d cannot be read' % building_id)
        if groups[0].get('dropped'):
            return []
        entries, upgrades = [], []
        for e in groups[0].get('entries') or []:
            if not buttons.is_upgrade(e):
                entries.append(e)
                continue
            if (e.get('check') or {}).get('avail') == buttons.AVAIL_TO_RESEARCH:
                e = dict(e, check=dict(e['check'], avail=4))
            upgrades.append(e)
        items = d._queue_items(g, entries) + [dict(i, kind='upgrade') for i in d._queue_items(g, upgrades)]
        return [{k: i[k] for k in ('name', 'type', 'kind', 'button', 'ok', 'why', 'cost')} for i in items]

    def in_queue(self, building_id):
        with self._lock, one_error():
            g, _frame = self._now_playing()
            with direct(g) as near:
                try:
                    return units.queue_types(near, self._me(near) - 1, building_id)
                except MemoryError:
                    return None

    def market(self, building_id):
        got = self._ask(('market', building_id), lambda g: self._market(g, building_id))
        return {name: dict(v) for name, v in got.items()}

    def _market(self, g, building_id):
        """The Market buttons for one lot, with the price the panel shows on each."""
        d = self.d
        me = self._me(g)
        groups = d._options_job(g, me, [{'ids': [building_id], 'buildings': True}]).get('groups')
        if not groups:
            raise ViewError('the buttons of building #%d cannot be read' % building_id)
        out = {}
        for e in [] if groups[0].get('dropped') else groups[0].get('entries') or []:
            verb = buttons.LABELS.get(e['code'])
            if verb in ('buy', 'sell') and 0 <= e.get('type', -1) < len(ordertables.RES_NAMES):
                out['%s %s' % (verb, ordertables.RES_NAMES[e['type']])] = {'price': e.get('price'),
                                                                          'ok': not e.get('disabled')}
        return out

    def menu(self):
        return [dict(m) for m in self._ask(('menu',), self._menu)]

    def _menu(self, g):
        """The build menu of one of your Citizens (all pages): ok unless the button is dimmed or you cannot pay. The
        game dims what is locked or at its limit in the city, never for money: so dimmed is said first, or a locked
        building would read as offered whenever money is short."""
        d = self.d
        me = self._me(g)
        citizens = d._citizen_ids(g, me)
        if not citizens:
            return []
        pages = {}
        for page in (0, 1, cityplan.WONDER_PAGE):
            groups = d._options_job(g, me, [{'ids': citizens[:1], 'buildings': False}], 1, page).get('groups')
            if not groups or groups[0].get('dropped'):
                raise ViewError('the build menu cannot be read')
            pages[page] = groups[0].get('entries') or []
        offer = cityplan.offered(pages, lambda t: d._button_name(g, t) or d.type_name(g, t))
        prices = self._prices(g, [o['type'] for o in offer])
        out = []
        for o in offer:
            cost, stock = prices[o['type']]
            if stock is None:
                raise ViewError('your stock cannot be read')
            short = any(c > s for c, s in zip(cost, stock))
            why = 'other' if o['disabled'] else 'pay' if short else None
            out.append({'name': o['name'], 'type': o['type'], 'ok': why is None,
                        'why': buttons.WHY[why] if why else None, 'cost': buttons.cost_dict(cost) or {}})
        return out

    def _prices(self, g, types):
        """Daemon._prices, whole or ViewError."""
        got = self.d._prices(g, types) if types else {}
        if any(t not in got for t in types):
            raise ViewError('the prices cannot be read')
        return got

    def price(self, name, verb):
        def read(g):
            index = self.resolve(name, verb)
            if index is None:
                return None
            return buttons.cost_dict(self._prices(g, [index])[index][0]) or {}
        got = self._ask(('price', name, verb), read)
        return None if got is None else dict(got)

    def resolve(self, name, verb):
        def read(g):
            if not str(name or '').strip():
                return None
            try:
                return self.d.order_type_index(g, name, KIND_OF[verb])      # as op_order looks it up
            except ValueError:
                return None

        def lasting(g, index):
            # the names of the types stay as they are; a technology is also found by the name it has in your age now,
            # and one not found may be a read that failed
            if index is None:
                return False
            return verb != 'research' or str(name).strip().lower() in {
                (self.d.type_name(g, index, shown=shown) or '').lower() for shown in (True, False)}
        return self._ask(('resolve', str(name).strip().lower(), verb), read, lasting)

    def needs(self, name, verb):
        def read(g):
            index = self.resolve(name, verb)
            return ('', []) if index is None else self.d.tech_needs(g, index, self._me(g) - 1)
        words, missing = self._ask(('needs', str(name).strip().lower(), verb), read)
        return words, list(missing)

    def under_way(self, type_index):
        return self.research(str(type_index)) == 'under way'      # the order tool takes a number for a name

    def trading(self):
        return self._ask(('trading',), lambda g: self.d.trade_needs(g, self._me(g) - 1))

    def line_level(self, words, taken=()):
        def read(g):
            name = self.d.line_level(g, words, taken)
            if not name:
                return () if name == '' else None
            return name, self.d._techs(g).label(name, self.d._leader_techs(g, self._me(g) - 1)[0])
        return self._ask(('line level', str(words).strip().lower(), tuple(taken)), read)

    def tech_line(self, type_index):
        def read(g):
            techs = self.d._techs(g)
            if techs is None:
                raise ViewError('the technologies cannot be read')
            line = techs.line_of(self.d._tech_base(g, type_index) or '')
            return (line[0], line[2]) if line else None
        return self._ask(('tech_line', type_index), read, lambda g, line: True)     # the game's data

    def line(self, type_index):
        # a nation's own unit is of the line it replaces, whatever its own line starts with
        return self._ask(('line', type_index), lambda g: self._back(g, type_index, self.d._type_graft,
                                                                    self.d._type_from))

    def root(self, type_index):
        return self.line(type_index)[-1]

    def makers(self, type_index):
        def read(g):
            try:
                first = self.d._type_where(g, type_index)
            except MemoryError:
                first = None
            return () if first is None else tuple(t for t in range(ordertables.BUILD_FIRST, ordertables.BUILD_LAST + 1)
                                                  if first in self._back(g, t, self.d._type_from))
        return self._ask(('makers', type_index), read)

    @staticmethod
    def _back(g, type_index, *befores):
        """A type and those it comes from, as the first of befores (reads of the type before one) that knows says. It
        ends at a type that cannot be read: one empty slot must not cost the answer for the others."""
        line = [type_index]
        try:
            while len(line) <= UPGRADES_MOST:
                before = next((b for b in (read(g, line[-1]) for read in befores) if b is not None), None)
                if before is None:
                    break
                line.append(before)
        except MemoryError:
            pass
        return line

    def research(self, name):
        with self._lock, one_error():
            g, frame = self._now_playing()
            kept = self._states.get(name)
            if kept and kept[0] == frame:
                return kept[1]
            with direct(g) as near:
                state = self._research(near, name)
            self._states[name] = (frame, state)
            return state

    def _research(self, g, name):
        """LeaderData::has_tech, then ::researching (your queues), for your leader."""
        d = self.d
        try:
            t = d.order_type_index(g, name, 'tech')
            me = self._me(g)
            leader = hex(ordertables.LEADERS_VA + (me - 1) * ordertables.LEADER_BYTES - 0x400000 + g.base)

            def ask(fn, *extra):
                reply = g.job('call', {'va': ordertables.FN[fn], 'types': ['pointer'] + ['int'] * (1 + len(extra)),
                                       'values': [leader, t] + list(extra), 'ret': 'int', 'conv': 'thiscall'}, 10000)
                return int(reply['ret']) != 0
            if ask('has_tech'):
                return 'done'
            return 'under way' if ask('researching', -1, 0, 0) else 'open'
        except Exception:
            return None

    def site(self, name, city_index, outside=False, skip=()):
        skip = tuple(sorted((int(x), int(y)) for x, y in skip))
        if self.resolve(name, 'build') == cityplan.CITY_TYPE:
            spots = self._ask(('city spots', city_index), lambda g: self._city_spots(g, city_index), keep_s=CITY_SPOTS_S)
            return next((t for t in spots if all(max(abs(t[0] - x), abs(t[1] - y)) > cityspots.GRID for x, y in skip)),
                        None)
        return self._ask(('site', name, city_index, bool(outside), skip),
                         lambda g: self._site(g, name, city_index, outside, skip))

    def _city_spots(self, g, city_index):
        """The tiles where one more city can stand, best first: round the city named, or round all of yours."""
        me = self._me(g)
        world, cities = self.d._site_world(g, me)
        own = [c for c in cities if c['who'] == me - 1 and city_index in (None, c['index'])]
        return [s['tile'] for s in self.d._city_spots(g, world, me, own)[0]] if own else []

    def _site(self, g, name, city_index, outside, skip):
        """The best free spot in the city's circle, ranked as `sites` ranks them; outside: the nearest one at least
        playcheck.OUTSIDE_PAD past the radius and in no other city of yours. None when there is none."""
        d = self.d
        try:
            btype = d.order_type_index(g, name, 'building')
        except ValueError:
            return None
        me = self._me(g)
        world, cities = d._site_world(g, me)
        own = [c for c in cities if c['who'] == me - 1]
        city = next((c for c in own if c['index'] == city_index), None)
        if city is None:
            return None
        centre, radius = (city['tx'], city['ty']), city['radius']
        size = (world['tiles_x'], world['tiles_y'])
        if outside:
            least = radius + playcheck.OUTSIDE_PAD
            cands = [(x, y) for x, y in tiles.site_candidates(centre[0], centre[1], least + OUTSIDE_MORE, size)
                     if tiles.vector_dist(x - centre[0], y - centre[1]) >= least and
                     not playcheck.circle_of(own, x, y)]
        else:
            cands = tiles.site_candidates(centre[0], centre[1], radius, size)
        if skip:
            xs, ys = self._footprint(g, btype)
            cands = [(x, y) for x, y in cands if not any(abs(x - a) < xs and abs(y - b) < ys for a, b in skip)]
        if not cands:
            return None
        free, codes = d._free_spots(g, world, me, btype, cands)
        if len(codes) != len(cands):
            raise ViewError('the placement check answered for %d of %d tiles' % (len(codes), len(cands)))
        ranked = d._rank_spots(g, world, free, d.type_name(g, btype) or name, centre, radius)
        return tuple(ranked[0]['tile']) if ranked else None

    def _footprint(self, g, btype):
        """(x_size, y_size) of a building type."""
        def u32(a):
            return struct.unpack('<I', g.read(a, 4))[0]
        info = self.d._type_info(g, u32(u32(ordertables.TYPES_REF - 0x400000 + g.base) + 4 * btype))
        if not info or info['xs'] < 1 or info['ys'] < 1:
            raise ViewError('the size of the building cannot be read')
        return info['xs'], info['ys']
