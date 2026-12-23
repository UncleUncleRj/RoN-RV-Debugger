"""planview: what the plan reads from the match: one View (plan.View); planask.py answers plan.Ask.

ViewReader reads the match through the daemon's own reads, strictly: what the View holds was read, or there is no
View. An object that is gone by the time it is asked about is left out. It is used from the runner's thread while the
agent's calls run on others: it has its own lock, and every failure (no match, a match that ends or reloads in the
middle, the game gone, a read that is not whole) comes out as ViewError. The game's memory is read with a process
handle of its own (dumpwriter.Reader), which is far cheaper than a call of the Frida script per read.

With Matrix Vision off (Daemon.sight other than 'engine') a View holds only what the player could see: the other
players' objects in sight now (sight.py), rare resources on explored ground, and the events events.known lets through.
Wonders are the exception: the game's Wonders page tells every player the owner and percent of every started wonder,
so a View holds that of each, and never the place or id of a site out of sight.
"""
import collections
import contextlib
import threading
import time

import dumpwriter
import events
import planpercent
import sight
import sitereads
from plan import View, ViewError
from units import FIRST_BUILDING_ID

SLOW_S = 5.0            # cities, goods and the caravan maximum are read at most this often
BUFFERED = 4000         # drained events kept for the next View
REASON = 200            # characters of a ViewError's reason


def own_cities(cities, me):
    """Your cities of daemon._site_world's, by their index, as a View holds them."""
    return [{k: c[k] for k in ('index', 'name', 'tx', 'ty', 'radius')}
            for c in sorted(cities, key=lambda c: c['index']) if c['who'] == me - 1]


def rare_goods(d, g, me, world, filtered):
    """View.goods: the rare resources in your territory a Merchant can work, as you may know them."""
    why = []
    goods = d._play_check_goods(g, me, world, filtered, why=why)
    if why:
        raise ViewError('the sight could not be read: %s' % why[0])
    return goods


@contextlib.contextmanager
def direct(g):
    """g reading its memory through a process handle of its own while inside; g itself when none can be opened."""
    try:
        reader = dumpwriter.Reader(g.pid)
    except OSError:
        yield g
        return
    try:
        yield _DirectGame(g, reader)
    finally:
        reader.close()


@contextlib.contextmanager
def one_error():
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


def playing(d):
    """(the game, its status) of a match that is playing."""
    g = d._game()
    status = g.rpc.status()
    if not status.get('playing'):
        raise ViewError('no match is playing')
    return g, status


def filtered_now(d):
    """True unless Matrix Vision is on (an unknown switch counts as off)."""
    return getattr(d, 'sight', 'insight') != 'engine'


class _DirectGame:
    """The game, with read() through a process handle of its own; everything else is the game's."""

    def __init__(self, g, reader):
        self._game, self._reader = g, reader

    def __getattr__(self, name):
        return getattr(self._game, name)

    def ctx(self):
        """The game's paths.Ctx with these reads."""
        return self._game.ctx()._replace(read=self.read)

    def read(self, addr, n):
        data = self._reader(addr, n)
        if data is None:
            raise MemoryError('cannot read %d bytes at 0x%X' % (n, addr))
        return data


class ViewReader:
    """read() -> plan.View. lost_events: the last View's events are not all there were (the ring or the buffer
    overflowed). rows: the players as the last read found them (PlayerOps.players). job_ms: what its sight jobs took on
    the game thread, 0 without one. close() takes its tap off the daemon and closes the process handle."""

    def __init__(self, daemon, now=time.monotonic):
        self.d, self.now = daemon, now
        self.lost_events, self.rows, self.job_ms = False, [], 0.0
        self._lock = threading.Lock()
        self._buffer_lock = threading.Lock()
        self._buffer = collections.deque()          # (serial, match key, raw entry)
        self._serial = 0
        self._overflow = 0
        self._lost_seen = (daemon._events_lost, 0)
        self._slow = None                           # (key, read at, {world, cities, goods, caravan_max})
        self._winners = {}                          # (match key, wonder type) -> (read at, who finished it)
        self._places = {}                           # (match key, player, id) -> the tile a named site was seen at
        self._direct = None                         # (game, its dumpwriter.Reader or None when it will not open)
        self._timing = []                           # the ms of this read's sight jobs
        self._percents = planpercent.Percents()
        daemon._event_taps.append(self._tap)

    def close(self):
        if self._tap in self.d._event_taps:
            self.d._event_taps.remove(self._tap)
        with self._lock:
            self._close_direct()

    def forget(self):
        """Read everything anew the next time: what is kept for some seconds may be wrong."""
        with self._lock:
            self._slow, self._winners = None, {}
            self._percents.forget()

    def _close_direct(self):
        if self._direct and self._direct[1]:
            self._direct[1].close()
        self._direct = None

    def _direct_game(self, g):
        """g reading its memory through one handle per game process; g itself when the handle cannot be opened."""
        if not self._direct or self._direct[0] is not g:
            self._close_direct()
            try:
                reader = dumpwriter.Reader(g.pid)
            except OSError:
                reader = None
            self._direct = (g, reader)
        reader = self._direct[1]
        return _DirectGame(g, reader) if reader else g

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

    def read(self, sites=()):
        """sites: plan.Book.sites: (player, id) of others' sites to read into View.ally_sites, and of yours, with
        None for the player, whose percent is wanted though somebody builds them."""
        with self._lock:
            try:
                with one_error():
                    return self._read(sites)
            finally:
                game = self.d.game
                if self._direct and (game is not self._direct[0] or not game.alive()):
                    self._close_direct()            # the handle goes with its process

    def _read(self, sites):
        d = self.d
        game, status = playing(d)
        g = self._direct_game(game)
        key = d._match_key(g)
        filtered = filtered_now(d)
        me = d._me(g)
        d._you_events(d.recorder)                   # drain the ring: the tap gets it, the agent's `events` keeps it
        frame = int(status.get('frame') or 0)
        self._timing = []
        slow = self._slow_reads(g, me, key, filtered)
        d._income_terms(g)          # asked of the game until it answers, once a match; players() then has the income
        rows = d.players(g, calls=False) or []
        row = next((r for r in rows if r.get('player') == me), None)
        if row is None or row.get('pop') is None or row.get('pop_cap') is None:
            raise ViewError('your player record cannot be read')
        buildings = [self._building(b) for b in d._own_buildings(g, me, strict=True)]
        units = self._units(g, me, buildings)
        enemies = self._enemies(g, me, rows, filtered)
        nations = {r['player']: r['nation'] for r in rows if r.get('nation')}
        # after the buildings: a site gone from them is not yet told apart if its winner is read before
        wonders = self._wonders(g, me, rows, filtered)
        self._percents.give(g, me, key, frame / 15.0, buildings, units, wonders,
                            {oid for who, oid in sites if who in (None, me)})
        built = self._built_wonders(g, key, rows)
        allies = self._ally_sites(g, me, key, rows, slow['world'], sites, filtered)
        # taken before the status: an event tapped after it can be from past its frame, and waits for the next read
        with self._buffer_lock:
            batch = list(self._buffer)
        # the reads above are one View only if they all saw the same match under the same switch
        end = g.rpc.status()
        if d.game is not game or not end.get('playing') or d._match_key(g) != key:
            raise ViewError('the match ended during the read')
        if filtered_now(d) and not filtered:
            raise ViewError('Matrix Vision was switched off during the read')
        news = self._events(g, me, key, filtered, int(end.get('frame') or 0), batch)
        d._stamp_units(g, key, units, frame, [(e['id'], e['frame']) for e in news
                                              if e['kind'] in ('died', 'swapped') and e['who'] == me - 1])
        with self._buffer_lock:
            while batch and self._buffer and self._buffer[0][0] <= batch[-1][0]:
                self._buffer.popleft()
        lost = (d._events_lost, self._overflow)
        self.lost_events, self._lost_seen = lost != self._lost_seen, lost
        self.rows, self.job_ms = rows, sum(ms or 0.0 for ms in self._timing)
        return View(t=frame / 15.0, frame=frame, paused=bool(status.get('paused')), me=me, age=row['age'],
                    age_index=row['age_index'], treasury=dict(row['treasury']), per_min=dict(row.get('per_min') or {}),
                    pop=row['pop'], pop_cap=row['pop_cap'], techs=dict(row['techs']), units=units,
                    buildings=buildings, cities=[dict(c) for c in slow['cities']],
                    goods=[dict(x) for x in slow['goods']], caravan_max=slow['caravan_max'], enemies=enemies,
                    events=news, wonders=wonders, built_wonders=built, nations=nations, ally_sites=allies)

    def _slow_reads(self, g, me, key, filtered):
        d = self.d
        cache, wanted = self._slow, (key, me, filtered)
        if cache and cache[0] == wanted and self.now() - cache[1] < SLOW_S:
            if cache[2]['caravan_max'] is None:     # unknown is not kept
                cache[2]['caravan_max'] = d._caravan_max(g, me)
            return cache[2]
        world, cities = d._site_world(g, me)
        got = {'world': world, 'goods': rare_goods(d, g, me, world, filtered), 'caravan_max': d._caravan_max(g, me),
               'cities': own_cities(cities, me)}
        self._slow = (wanted, self.now(), got)
        return got

    def _units(self, g, me, buildings):
        """Your units and what each does, with their health; one that is gone by the time it is asked about is left
        out."""
        d = self.d
        found = d._units_of(g, me, strict=True)
        groups = {i: name for name, members in list(d._group_store(g).items()) for i in list(members)}
        keys = ('id', 'type', 'type_index', 'x', 'y', 'military', 'idle', 'orders', 'inside', 'job', 'at', 'target',
                'goal', 'gathers', 'builds', 'hp', 'max_hp')
        cats = {u['id']: d._type_cat(g, u.get('ptype')) for u in found}
        return [dict({k: u[k] for k in keys}, hurt=u['hp'] < u['max_hp'], group=groups.get(u['id']),
                     cat=cats.get(u['id']))
                for u in d._work_units(g, me, found, buildings)]

    @staticmethod
    def _building(b):
        out = {k: b.get(k) for k in ('id', 'type', 'type_index', 'x', 'y', 'city', 'built', 'queued', 'room', 'hp',
                                     'max_hp')}
        out['hurt'] = b['hp'] < b['max_hp']
        return out

    def _enemies(self, g, me, rows, filtered):
        """The units and buildings of the players at war with you; with Matrix Vision off those in sight now."""
        d = self.d
        world = d._order_world(g, me, filtered)
        found = []
        for r in rows:
            who = r.get('player')
            if who == me or r.get('defeated') or not world.is_enemy(who, strict=True):
                continue
            theirs = d._units_of(g, who, strict=True) + d._buildings_of(g, who, strict=True)
            found += [dict(o, who=who) for o in theirs]
        if filtered and found:
            seen, _explored, _now, err = sight.check_all(g, me, [(o['who'], o['id']) for o in found],
                                                         timing=self._timing)
            if err:
                raise ViewError('the sight could not be read: %s' % err)
            found = [o for o in found if seen.get((o['who'], o['id']))]
        return [dict({k: o[k] for k in ('who', 'id', 'type', 'type_index', 'x', 'y', 'military')},
                     cat=d._type_cat(g, o.get('ptype')) if o['id'] < FIRST_BUILDING_ID else None) for o in found]

    def _wonders(self, g, me, rows, filtered):
        """Every player's started wonder sites, yours from the start, as the game's Wonders page lists them."""
        d = self.d
        found = [dict(s, who=r['player']) for r in rows for s in sitereads.unbuilt(g, r['player'])
                 if s['started'] or r['player'] == me]
        theirs = [(s['who'], s['id']) for s in found if s['who'] != me]
        seen = {}
        if filtered and theirs:
            seen, _explored, _now, err = sight.check_all(g, me, theirs, timing=self._timing)
            if err:
                raise ViewError('the sight could not be read: %s' % err)
        return [{'who': s['who'], 'name': d.type_name(g, s['type_index']), 'type_index': s['type_index'],
                 'id': s['id'] if s['who'] == me or not filtered or seen.get((s['who'], s['id'])) else None,
                 'percent': s['percent']} for s in found]

    def _built_wonders(self, g, key, rows):
        """{wonder type: who finished it, None when that cannot be read}; a winner is asked again after SLOW_S, as
        a wonder can be taken over."""
        out = {}
        for t in sitereads.finished(g):
            kept = self._winners.get((key, t))
            if not kept or self.now() - kept[0] >= SLOW_S:
                try:
                    who = next((r['player'] for r in rows if sitereads.has_wonder(g, r['player'], t)), None)
                except Exception:           # the View stands: the race is lost, only the winner is not named
                    who = None
                kept = self.now(), who
                if who is not None:
                    self._winners[key, t] = kept
            out[t] = kept[1]
        return out

    def _ally_sites(self, g, me, key, rows, world, sites, filtered):
        """View.ally_sites for the sites named, under the order tool's sight test: one out of sight, or not read
        whole, is left out. With Matrix Vision off a site is gone only when the tile it was seen at is in sight and
        it is not there."""
        d = self.d
        players = {r.get('player') for r in rows} - {me}
        wanted = [(who, oid) for who, oid in dict.fromkeys(sites) if who in players]
        if not wanted:
            return {}
        theirs = {(who, b['id']): b for who in {w for w, _ in wanted} for b in d._buildings_of(g, who, strict=True)}
        there = [k for k in wanted if k in theirs]
        places = {k: self._places[(key,) + k] for k in wanted if k not in theirs and (key,) + k in self._places}
        seen, now = {}, {}
        if filtered:
            seen, _explored, now, err = sight.check_all(g, me, there, tiles=list(places.values()),
                                                        bounds=(world['tiles_x'], world['tiles_y']),
                                                        timing=self._timing)
            if err:
                raise ViewError('the sight could not be read: %s' % err)
        order_world = d._order_world(g, me, filtered)
        out = {}
        for k in wanted:
            b = theirs.get(k)
            if b is None:
                if not filtered or now.get(places.get(k)):
                    out[k] = None
            elif not filtered or seen.get(k):
                self._places[(key,) + k] = int(b['x']), int(b['y'])
                done = order_world.built(*k)
                if done is not None:
                    out[k] = {'type': b['type'], 'type_index': b['type_index'], 'x': b['x'], 'y': b['y'],
                              'built': done}
        return out

    def _events(self, g, me, key, filtered, frame, batch):
        """The buffered events `batch` of this match as the player may know them. One from past `frame`, the match's
        own, is left over from the match before."""
        out = []
        for _serial, of, record in batch:
            e = events._parse(record) if of == key else None
            if e is not None and e['frame'] > frame:
                e = None
            if e is not None and filtered:
                e = events.known(e, me)
            if e is not None:
                out.append(dict(e, name=self._event_name(g, e)))
        return out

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
