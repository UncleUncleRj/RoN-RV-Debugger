"""planview: what the plan reads from the match: one View (plan.View) and the questions of plan.Ask.

ViewReader reads the match through the daemon's own reads; GameAsk asks what the View does not hold. Both are used
from the runner's thread while the agent's calls run on others: each has its own lock, and every failure (no match, a
match that ends or reloads in the middle, the game gone, a read that is not whole) comes out as ViewError.

With Matrix Vision off (Daemon.sight other than 'engine') a View holds only what the player could see: the other
players' objects in sight now (sight.py), rare resources on explored ground, and the events events.known lets through.
"""
import collections
import contextlib
import struct
import threading
import time

import buttons
import cityplan
import events
import ordertables
import playcheck
import sight
import tiles
from plan import Ask, View

SLOW_S = 5.0            # cities, goods and the caravan maximum are read at most this often
ASK_S = 5.0             # an answer of GameAsk is kept this long
BUFFERED = 4000         # drained events kept for the next View
OUTSIDE_MORE = 8        # site(outside=True): how far past the closest spot outside the circle it looks, in tiles
REASON = 200            # characters of a ViewError's reason


class ViewError(RuntimeError):
    """The match could not be read; the text says why in a few words."""


@contextlib.contextmanager
def _one_error():
    """Every failure inside comes out as ViewError."""
    try:
        yield
    except ViewError:
        raise
    except Exception as e:
        text = str(e) or type(e).__name__
        if 'script has been destroyed' in text.lower():
            text = 'the game is gone'
        elif not isinstance(e, (RuntimeError, ValueError)):
            text = '%s: %s' % (type(e).__name__, text)
        raise ViewError(text[:REASON]) from e


def _playing(d):
    """(the game, its status) of a match that is playing."""
    g = d._game()
    status = g.rpc.status()
    if not status.get('playing'):
        raise ViewError('no match is playing')
    return g, status


def _filtered(d):
    """True unless Matrix Vision is on (an unknown switch counts as off)."""
    return getattr(d, 'sight', 'insight') != 'engine'


class ViewReader:
    """read() -> plan.View. lost_events: the last View's events are not all there were (the ring or the buffer
    overflowed). close() takes its tap off the daemon."""

    def __init__(self, daemon, now=time.monotonic):
        self.d, self.now = daemon, now
        self.lost_events = False
        self._lock = threading.Lock()
        self._buffer_lock = threading.Lock()
        self._buffer = collections.deque()          # (serial, match key, raw entry)
        self._serial = 0
        self._overflow = 0
        self._lost_seen = (daemon._events_lost, 0)
        self._slow = None                           # (key, read at, {world, cities, goods, caravan_max})
        daemon._event_taps.append(self._tap)

    def close(self):
        if self._tap in self.d._event_taps:
            self.d._event_taps.remove(self._tap)

    def _tap(self, raw):
        """A drained batch, marked with the match it was drained in."""
        key = self.d._match_key(self.d.game)
        with self._buffer_lock:
            for record in raw:
                self._serial += 1
                self._buffer.append((self._serial, key, record))
            while len(self._buffer) > BUFFERED:
                self._buffer.popleft()
                self._overflow += 1

    def read(self):
        with self._lock, _one_error():
            return self._read()

    def _read(self):
        d = self.d
        g, status = _playing(d)
        key = d._match_key(g)
        filtered = _filtered(d)
        me = d._me(g)
        d._you_events(d.recorder)                   # drain the ring: the tap gets it, the agent's `events` keeps it
        frame = int(status.get('frame') or 0)
        slow = self._slow_reads(g, me, key, filtered)
        rows = d.players(g, calls=False) or []
        row = next((r for r in rows if r.get('player') == me), None)
        if row is None or row.get('pop') is None or row.get('pop_cap') is None:
            raise ViewError('your player record cannot be read')
        units = self._units(g, me, filtered)
        buildings = [self._building(b) for b in d._own_buildings(g, me)]
        enemies = self._enemies(g, me, rows, filtered)
        news, serial = self._events(g, me, key, filtered)
        # the reads above are one View only if they all saw the same match under the same switch
        if d.game is not g or not g.rpc.status().get('playing') or d._match_key(g) != key:
            raise ViewError('the match ended during the read')
        if _filtered(d) and not filtered:
            raise ViewError('Matrix Vision was switched off during the read')
        with self._buffer_lock:
            while self._buffer and self._buffer[0][0] <= serial:
                self._buffer.popleft()
        lost = (d._events_lost, self._overflow)
        self.lost_events, self._lost_seen = lost != self._lost_seen, lost
        return View(t=frame / 15.0, frame=frame, paused=bool(status.get('paused')), me=me, age=row['age'],
                    age_index=row['age_index'], treasury=dict(row['treasury']), per_min=dict(row.get('per_min') or {}),
                    pop=row['pop'], pop_cap=row['pop_cap'], techs=dict(row['techs']), units=units,
                    buildings=buildings, cities=[dict(c) for c in slow['cities']],
                    goods=[dict(x) for x in slow['goods']], caravan_max=slow['caravan_max'], enemies=enemies,
                    events=news)

    def _slow_reads(self, g, me, key, filtered):
        d = self.d
        cache, wanted = self._slow, (key, me, filtered)
        if cache and cache[0] == wanted and self.now() - cache[1] < SLOW_S:
            return cache[2]
        d._income_terms(g)                          # asked of the game once a match; players() then has the income
        world, cities = d._site_world(g, me)
        why = []
        goods = d._play_check_goods(g, me, world, filtered, why=why)
        if why:
            raise ViewError('the sight could not be read: %s' % why[0])
        got = {'world': world, 'goods': goods, 'caravan_max': d._caravan_max(g, me),
               'cities': [{k: c[k] for k in ('index', 'name', 'tx', 'ty', 'radius')}
                          for c in sorted(cities, key=lambda c: c['index']) if c['who'] == me - 1]}
        self._slow = (wanted, self.now(), got)
        return got

    def _units(self, g, me, filtered):
        """Your units; one that died since the object table was read is left out."""
        d = self.d
        found = d._units_of(g, me)
        if not found:
            return []
        ids = [u['id'] for u in found]
        idle = d._idle_flags(g, me, ids)
        orders = {r['id']: r.get('orders') for r in d._order_reads(g, me, [{'kind': 'unit', 'sent': ids}])}
        world = d._order_world(g, me, filtered)
        groups = {i: name for name, members in d._group_store(g).items() for i in members}
        out = []
        for u in found:
            i = u['id']
            if idle.get(i) is None or i not in orders:
                continue
            inside = world.state('inside', i)       # the container's id, -1 in none
            out.append({'id': i, 'type': u['type'], 'type_index': u['type_index'], 'x': u['x'], 'y': u['y'],
                        'military': u['military'], 'hurt': u['hp'] < u['max_hp'], 'idle': idle[i],
                        'orders': orders[i], 'inside': inside is not None and inside >= 0, 'gathers': None,
                        'group': groups.get(i)})
        if not out:
            raise ViewError('your units cannot be read')
        return out

    @staticmethod
    def _building(b):
        out = {k: b.get(k) for k in ('id', 'type', 'type_index', 'x', 'y', 'city', 'built', 'queued', 'hp', 'max_hp')}
        out['hurt'] = b['hp'] < b['max_hp']
        return out

    def _enemies(self, g, me, rows, filtered):
        """The units and buildings of the players at war with you; with Matrix Vision off those in sight now."""
        d = self.d
        world = d._order_world(g, me, filtered)
        found = []
        for r in rows:
            who = r.get('player')
            if who == me or r.get('defeated') or not world.is_enemy(who):
                continue
            found += [dict(o, who=who) for o in d._units_of(g, who) + d._buildings_of(g, who)]
        if filtered and found:
            seen, _explored, _now, err = sight.check_all(g, me, [(o['who'], o['id']) for o in found])
            if err:
                raise ViewError('the sight could not be read: %s' % err)
            found = [o for o in found if seen.get((o['who'], o['id']))]
        return [{k: o[k] for k in ('who', 'id', 'type', 'type_index', 'x', 'y', 'military')} for o in found]

    def _events(self, g, me, key, filtered):
        """(the buffered events of this match as the player may know them, the last serial looked at)."""
        with self._buffer_lock:
            batch = list(self._buffer)
        out = []
        for _serial, of, record in batch:
            e = events._parse(record) if of == key else None
            if e is not None and filtered:
                e = events.known(e, me)
            if e is not None:
                out.append(dict(e, name=self._event_name(g, e)))
        return out, batch[-1][0] if batch else 0

    def _event_name(self, g, e):
        """The type's name; a technology as a report says it ('Science 2', an age or a tech off the Library lines by
        its name in that player's age). '' when the event carries no type."""
        d, t = self.d, e['type']
        if t < 0 or e['kind'] in ('diplo', 'stance'):
            return ''
        if e['kind'] != 'tech':
            return d.type_name(g, t) or ''
        base, techs = d._tech_base(g, t), d._techs(g)
        if not base or techs is None:
            return d.type_name(g, t) or ''
        line = techs.line_of(base)
        if line and line[0] != 'Age':
            return '%s %d' % (line[0], line[2])
        return techs.shown(base, d._leader_techs(g, e['who'])[0])


class GameAsk(Ask):
    """plan.Ask against the running game. Answers are kept ASK_S seconds (a technology's state for one game frame);
    forget(ids) after an order to those buildings."""

    def __init__(self, daemon, now=time.monotonic):
        self.d, self.now = daemon, now
        self._lock = threading.RLock()
        self._kept = {}                 # (question, argument...) -> (until, answer)
        self._states = {}               # technology name -> (frame, state)
        self._match = None

    def forget(self, ids=()):
        """After an order: what these buildings offer, what things cost and what is being researched may differ."""
        with self._lock:
            stale = {('queueable', i) for i in ids}
            self._kept = {k: v for k, v in self._kept.items() if k not in stale and k[0] not in ('price', 'menu')}
            self._states = {}

    def _now_playing(self):
        """(game, frame); a new match starts with nothing kept."""
        g, status = _playing(self.d)
        key = self.d._match_key(g)
        if key != self._match:
            self._match, self._kept, self._states = key, {}, {}
        return g, int(status.get('frame') or 0)

    def _ask(self, question, read):
        """read(g), kept ASK_S seconds under `question`."""
        with self._lock, _one_error():
            g, _frame = self._now_playing()
            kept = self._kept.get(question)
            if kept and self.now() < kept[0]:
                return kept[1]
            answer = read(g)
            self._kept[question] = (self.now() + ASK_S, answer)
            return answer

    def queueable(self, building_id):
        return [dict(q) for q in self._ask(('queueable', building_id), lambda g: self._queueable(g, building_id))]

    def _queueable(self, g, building_id):
        """What one of your buildings offers, as `can` reads it; [] for one that is not there. An upgrade the panel
        enables counts as available and carries upgrade: True."""
        d = self.d
        if building_id < ordertables.FIRST_BUILDING_ID:
            return []
        me = d._me(g)
        groups = d._options_job(g, me, [{'ids': [building_id], 'buildings': True}]).get('groups')
        if not groups:
            raise ViewError('the buttons of building #%d cannot be read' % building_id)
        if groups[0].get('dropped'):
            return []
        entries, upgrades = [], set()
        for e in groups[0].get('entries') or []:
            if buttons.is_upgrade(e):
                upgrades.add(e.get('type'))
                if (e.get('check') or {}).get('avail') == buttons.AVAIL_TO_RESEARCH:
                    e = dict(e, check=dict(e['check'], avail=4))
            entries.append(e)
        return [dict({k: i[k] for k in ('name', 'type', 'kind', 'ok', 'why', 'cost')},
                     **({'upgrade': True} if i['type'] in upgrades else {}))
                for i in d._queue_items(g, entries)]

    def menu(self):
        return [dict(m) for m in self._ask(('menu',), self._menu)]

    def _menu(self, g):
        """The build menu of one of your Citizens (all pages): ok unless the button is dimmed or you cannot pay."""
        d = self.d
        me = d._me(g)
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
            short = stock is not None and any(c > s for c, s in zip(cost, stock))
            why = 'pay' if short else 'other' if o['disabled'] else None
            out.append({'name': o['name'], 'type': o['type'], 'ok': why is None,
                        'why': buttons.WHY[why] if why else None, 'cost': buttons.cost_dict(cost) or {}})
        return out

    def _prices(self, g, types):
        """Daemon._prices, whole or ViewError."""
        got = self.d._prices(g, types) if types else {}
        if any(t not in got for t in types):
            raise ViewError('the prices cannot be read')
        return got

    def price(self, name):
        def read(g):
            index = self.resolve(name)
            if index is None:
                return {}
            return buttons.cost_dict(self._prices(g, [index])[index][0]) or {}
        return dict(self._ask(('price', name), read))

    def resolve(self, name):
        return self._ask(('resolve', str(name).strip().lower()), lambda g: self._resolve(g, name))

    def _resolve(self, g, name):
        """The type op_order takes name for, whichever of its kinds it is: an exact name first, else the only one."""
        d, want = self.d, str(name or '').strip().lower()
        hits = []
        for kind in ('building', 'unit', 'tech') if want else ():
            try:
                hits.append(d.order_type_index(g, name, kind))
            except ValueError:
                pass
        for i in hits:
            if want in {str(d.type_name(g, i, shown=s) or '').lower() for s in (True, False)}:
                return i
        return hits[0] if len(hits) == 1 else None

    def research(self, name):
        with self._lock, _one_error():
            g, frame = self._now_playing()
            kept = self._states.get(name)
            if kept and kept[0] == frame:
                return kept[1]
            state = self._research(g, name)
            self._states[name] = (frame, state)
            return state

    def _research(self, g, name):
        """LeaderData::has_tech, then ::researching (your queues), for your leader."""
        d = self.d
        try:
            t = d.order_type_index(g, name, 'tech')
            me = d._me(g)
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
        return self._ask(('site', name, city_index, bool(outside), skip),
                         lambda g: self._site(g, name, city_index, outside, skip))

    def _site(self, g, name, city_index, outside, skip):
        """The best free spot in the city's circle, ranked as `sites` ranks them; outside: the nearest one at least
        playcheck.OUTSIDE_PAD past the radius and in no other city of yours. None when there is none."""
        d = self.d
        try:
            btype = d.order_type_index(g, name, 'building')
        except ValueError:
            return None
        me = d._me(g)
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
