"""BoardOps: the board's scanner, the board tool, the digest on replies and the way warning on orders (docs/board.md).

The pure parts (memory, forces, the map, the digest rules) are board.py. A scan reads every player's objects by memory
reads (units.py), asks the game which of the others the player sees in one sight job (sight.check_all), and keeps the
last snapshot with both views: Matrix Vision on reads 'engine', off reads 'insight' (yours, seen now, remembered), so
switching Matrix Vision off hides at once what only the engine knew. A background thread scans every BOARD_SCAN_S while
a match plays and the switches allow the board; the digest and the warning read the last snapshot, never scan.
"""
import threading
import time

import board
import sight
from rules import mode_rule

BOARD_SCAN_S = 3.0          # wall seconds between scans
ONLINE_JOB_MS = 5           # online, the scanner and the digest run only while the sight job takes less on the game thread
CITY_REFRESH_S = 30.0       # the city list (one tile job) is read at most this often
STALE_S = 15.0              # a snapshot older than this gives no digest and no warning
WAY_VERBS = ('move', 'attack', 'patrol', 'advance')


class BoardOps:
    """The Daemon's board ops and the scanner behind them (a mixin: the methods it calls on self, such as _me,
    players, _units_of and _group_store, are the other ops')."""
    _BOARD_LOCK = threading.RLock()         # the board's state: held briefly, never across a read of the game
    _SCAN_LOCK = threading.Lock()           # one scan at a time

    # -- state ---------------------------------------------------------------------------------------------------------
    def _board_state(self, key):
        """The board's state for one match (GroupOps._match_key): a new match starts with a fresh memory and digest."""
        st = getattr(self, '_board', None)
        if st is None or st['key'] != key:
            st = self._board = {'key': key, 'memory': board.Memory(), 'digest': board.Digest(), 'snap': None,
                                'render': None, 'cities': (0.0, set()), 'job_ms': None, 'first': True}
        return st

    def _board_sight(self):
        """The Sight switch as the board reads it: 'engine' (Matrix Vision on), anything else 'insight'."""
        return 'engine' if getattr(self, 'sight', 'insight') == 'engine' else 'insight'

    def _board_allowed(self):
        """The switches allow the board (rules: seen's row) and the agent, not the person, plays."""
        try:
            if self.you_playing():
                return False
        except Exception:
            return False
        return mode_rule('board', {}, getattr(self, 'play_mode', 'hybrid'), self._board_sight()) != 'refused'

    def _board_live(self, status):
        """The scanner and the digest may run: a match plays, the board is allowed, and online the last sight job took
        under ONLINE_JOB_MS (unmeasured yet: one scan measures it)."""
        if not status.get('playing') or not self._board_allowed():
            return False
        if status.get('mp'):
            st = getattr(self, '_board', None)
            ms = st.get('job_ms') if st else None
            return ms is None or ms < ONLINE_JOB_MS
        return True

    # -- the scan --------------------------------------------------------------------------------------------------------
    def _board_bounds(self, g):
        """The map's size in tiles (across, down)."""
        import tiles
        w = tiles.world_info(tiles.Reader(g.read, g.base))
        return (w['tiles_x'], w['tiles_y'])

    def _board_objs(self, g, who, objs, kind):
        """Player who's units or buildings as board objects: with who, kind, the type's category and, for a
        building, its reach."""
        out = []
        for x in objs:
            info = self._type_info(g, x.get('ptype'))
            out.append(dict(x, who=who, kind=kind, cat=info['cat'] if info else -1,
                            reach=board.reach(info) if kind == 'building' else 0.0))
        return out

    def _board_scan(self, g, cities=False):
        """One scan -> the snapshot (kept as the last one). cities: read the city list now (else every
        CITY_REFRESH_S, and not online, where only board calls read it). Scans run one at a time (_SCAN_LOCK); the
        game is read outside _BOARD_LOCK, which is held only to take and store the board's state, so a reply's
        digest never waits for a scan."""
        with self._SCAN_LOCK:
            status = g.rpc.status()
            me = self._me(g)
            key = self._match_key(g)
            with self._BOARD_LOCK:
                st = self._board_state(key)         # only scans replace the state, and they run one at a time
                when, city_ids = st['cities']
                tiles = st['memory'].tiles()
                last_bounds = st['snap']['bounds'] if st.get('snap') else (0, 0)
            frame = int(status.get('frame') or 0)
            t = frame / 15.0
            rows = self.players(g, calls=False) or []
            whos = [p['player'] for p in rows if p.get('player') != me and not p.get('defeated')]
            world = self._order_world(g, me, True)
            enemies = {w for w in whos if world.is_enemy(w)}
            own = self._board_objs(g, me, self._units_of(g, me), 'unit') + \
                self._board_objs(g, me, self._buildings_of(g, me), 'building')
            others = []
            for w in whos:
                others += self._board_objs(g, w, self._units_of(g, w), 'unit') + \
                    self._board_objs(g, w, self._buildings_of(g, w), 'building')
            read_cities = cities or (not status.get('mp') and time.time() - when > CITY_REFRESH_S)
            if read_cities:
                try:
                    _w, cs = self._site_world(g, me)
                    city_ids = {(c['who'] + 1, c['o']) for c in cs if c.get('o') is not None}
                except Exception:
                    pass
            for x in own + others:
                x['city'] = (x['who'], x['id']) in city_ids
            try:
                bounds = self._board_bounds(g)
            except Exception:
                bounds = last_bounds
            timing = []
            seen, _x, in_sight, err = sight.check_all(g, me, [(x['who'], x['id']) for x in others],
                                                      tiles, bounds, timing=timing)
            with self._BOARD_LOCK:
                if read_cities:
                    st['cities'] = (time.time(), city_ids)
                st['job_ms'] = timing[0] if timing and timing[0] is not None else st.get('job_ms')
                st['memory'].update(others, seen, in_sight, t)
                snap = board.make_snapshot(me, t, frame, bounds, own, others, seen, st['memory'], enemies, city_ids)
                snap.update(key=key, wall=time.time(), err=err)
                st['snap'] = snap
                return snap

    def _board_ensure(self):
        """The scanner thread runs (it idles while no match plays or the board is not allowed)."""
        if getattr(self, '_board_wake', None) is None:
            self._board_wake = threading.Event()
        t = getattr(self, '_board_thread', None)
        if t is None or not t.is_alive():
            self._board_thread = threading.Thread(target=self._board_loop, name='board-scan', daemon=True)
            self._board_thread.start()

    def _board_kick(self):
        """Scan soon (after an order: the ground the units now move on)."""
        self._board_ensure()
        self._board_wake.set()

    def _board_loop(self):
        """The scanner thread: a scan every BOARD_SCAN_S, or at once when kicked, while the board may run."""
        while not getattr(self, 'exiting', False):
            self._board_wake.wait(BOARD_SCAN_S)
            self._board_wake.clear()
            g = self.game
            try:
                if not g or not g.rpc or not g.alive():
                    continue
                if self._board_live(g.rpc.status()):
                    self._board_scan(g)
            except Exception:
                continue

    # -- reading the snapshot --------------------------------------------------------------------------------------------
    def _board_fresh(self, g):
        """The last snapshot when it is of this match, under STALE_S old, and the board may run; else None."""
        st = getattr(self, '_board', None)
        snap = st.get('snap') if st else None
        if not snap or time.time() - snap['wall'] > STALE_S:
            return None
        if snap['key'] != self._match_key(g) or not self._board_live(g.rpc.status()):
            return None
        return snap

    def _board_forces(self, g, snap, objs):
        """Your forces on the board (board.forces): the agent's named groups, then the other soldiers clustered."""
        groups = self._group_store(g)
        return board.forces(objs, snap['me'], groups, self._group_orders)

    def _board_digest(self):
        """The BOARD: lines for this reply (at most 3), from the last snapshot; [] when there is nothing to say."""
        g = getattr(self, 'game', None)
        try:
            if not g or not g.rpc or not g.alive():
                return []
            status = g.rpc.status()
            if not status.get('playing'):
                return []
            if self._board_live(status):
                self._board_ensure()
            snap = self._board_fresh(g)
            if not snap:
                return []
            mode = self._board_sight()
            objs = board.view(snap, mode)
            fs = self._board_forces(g, snap, objs)
            with self._BOARD_LOCK:
                st = self._board
                if st['key'] != snap['key']:
                    return []
                first = st['first'] and mode == 'engine'
                st['first'] = False
                return st['digest'].lines(objs, snap['me'], snap['enemies'], fs, snap['t'], first=first)
        except Exception:
            return []

    def _board_warning(self, g, me, verb, ids, x, y, target):
        """The WARNING line for an order whose straight way crosses an enemy defence's reach (board.way_warning), from
        the last snapshot as the player knows it; None otherwise or when there is no fresh snapshot."""
        import orders
        if verb not in WAY_VERBS:
            return None
        try:
            snap = self._board_fresh(g)
            if not snap:
                return None
            objs = board.view(snap, self._board_sight())
            want = {oid for who, oid in orders.refs(ids, me) if who == me}
            us = [o for o in objs if o['who'] == me and o['kind'] == 'unit' and o['id'] in want and o.get('military')]
            if not us:
                return None
            skip = None
            if x is not None and y is not None:
                dest = (float(x), float(y))
            elif target is not None:
                refs = orders.refs(target, me)
                if not refs:
                    return None
                skip = tuple(refs[0])
                hit = [o for o in objs if (o['who'], o['id']) == skip]
                if not hit:
                    return None
                dest = (hit[0]['x'], hit[0]['y'])
            else:
                return None
            return board.way_warning(objs, snap['enemies'], board.centre(us), dest, skip)
        except Exception:
            return None

    # -- the tool --------------------------------------------------------------------------------------------------------
    def _board_around(self, g, around, objs, snap):
        """around -> ((x, y), label): @NAME (a group's living units), an id or PLAYER:ID (as the player knows it), x,y."""
        import orders
        a = str(around).strip()
        if a.startswith('@'):
            name = a[1:].lower()
            groups = self._group_store(g)
            if name not in groups:
                raise ValueError('no group named %s (group lists them)' % name)
            live = [o for o in objs if o['who'] == snap['me'] and o['id'] in set(groups[name]) and o['kind'] == 'unit']
            if not live:
                raise ValueError('group %s has no living units' % name)
            return board.centre(live), '@' + name
        if ',' in a:
            x, y = (float(v) for v in a.split(',', 1))
            return (x, y), None
        refs = orders.refs(a, snap['me'])
        if not refs:
            raise ValueError('around: @NAME, an id, PLAYER:ID or x,y (not %r)' % a)
        k = tuple(refs[0])
        hit = [o for o in objs if (o['who'], o['id']) == k]
        if not hit:
            raise ValueError('around: %s is not on the board (not there, or not known to your player)' % a)
        return (hit[0]['x'], hit[0]['y']), '%s %d:%d' % (hit[0]['type'], k[0], k[1])

    def op_board(self, around=None, radius=12):
        """The battlefield in text (docs/board.md): a map (the whole map in at most 48 columns, or around a group, an
        object or a tile at 1 character per tile) with a key of enemy defences and their reach, cities, enemy armies
        and your groups with their last orders, and what changed since the last board. With Matrix Vision off only
        what your player sees or remembers (buildings as last seen, units for 60 s); on, everything, the unseen marked
        [engine]."""
        g = self._game()
        status = g.rpc.status()
        if not status.get('playing'):
            raise RuntimeError('no match is playing')
        snap = self._board_scan(g, cities=True)
        if self._board_live(status):
            self._board_ensure()
        mode = self._board_sight()
        objs = board.view(snap, mode)
        fs = self._board_forces(g, snap, objs)
        center, label = self._board_around(g, around, objs, snap) if around not in (None, '') else (None, None)
        explored = None
        if mode != 'engine' and snap['bounds'][0] > 0:
            box = board.grid_box(snap['bounds'], center, int(radius))
            _s, ex, _n, _e = sight.check_all(g, snap['me'], (), board.cell_tiles(box), snap['bounds'])
            explored = lambda x, y: bool(ex.get((x, y)))       # noqa: E731
        with self._BOARD_LOCK:
            st = self._board
            # the changes line compares boards drawn under the same switch: after a switch it starts again, so
            # what only Matrix Vision showed never reads as "gone"
            last = st.get('render')
            prev = last[1] if last and last[0] == mode else None
            r = board.render(objs, snap['me'], snap['enemies'], fs, snap['bounds'], around=center, radius=int(radius),
                             explored=explored, prev=prev, t=snap['t'], label=label)
            if self.source != 'plan':       # a plan rule's look: the agent's next board still tells it what changed
                st['render'] = (mode, r['state'])
        lines = list(r['lines'])
        if snap.get('err'):
            lines.append(sight.unreadable_line(snap['err'], mode != 'engine'))
        return {'lines': lines, 'frame': snap['frame']}
