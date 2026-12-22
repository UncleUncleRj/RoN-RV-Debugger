"""The agent's event hooks, their drain for the timeline and the `events` op."""
import re
import time

import events
import sight
from daemonutil import _log
from rules import refusal

YOU_EVENTS_KEEP = 2000                       # raw events the Recorder's tick drained, kept for `events`
_EVENT_LINE = re.compile(r'frame (\d+)(?: \([^)]*\))?  (.*)$', re.S)   # events.format's line, its frame apart


class EventOps:
    """Daemon mixin: the agent's event hooks, their drain for the timeline and the `events` op."""
    # -- events (events.py; hooks/events.js) ---------------------------------------------------------
    events_poll_s = 0.25        # how often events --wait asks the agent for new entries
    EVENTS_ME_RETRY_S = 2.0     # while your player cannot be read (the menus), ask again at most this often
    EVENTS_ME_CHECK_S = 5.0     # once read, check it again this often (two reads; the hooks change only if it did)

    def _events_sync(self, force=False):
        """The agent's event hooks follow the switches: on while events may be used (Wire, Hybrid, or LMH with Matrix
        Vision on), off on LMH with it off (the agent detaches them and empties its ring). With Matrix Vision off the
        agent keeps only your events and what you see, and a switch to off drops what was kept with it on. No call to
        the game when nothing changed; force: read your player again (events does, a new match may seat you elsewhere). -> the state."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        with self._ev_lock:
            if rpc is None:
                self._ev = None
                return None
            on = (self.play_mode, self.sight) != ('lmh', 'insight')
            keep_all = self.sight == 'engine'
            st = self._ev
            same = st is not None and st['rpc'] is rpc and st['on'] == on and st['keep_all'] == keep_all
            # your player is read again now and then even once known: read as a match loads, it can name another
            # seat (another player's research and buildings were then "yours" for the first 20 s)
            again = self.EVENTS_ME_CHECK_S if st is not None and st['me'] >= 0 else self.EVENTS_ME_RETRY_S
            if same and (not on or (not force and time.time() - st['asked'] < again)):
                return st
            me = -1
            if on and self._types_ready.is_set():      # never wait here for rise.pdb (every op passes by)
                try:
                    me = self._me(g) - 1
                except Exception:
                    me = -1
            if same and me == st['me']:
                st['asked'] = time.time()
                return st
            if on:
                fns = sight.allowed_functions(getattr(g, 'sym', None) or self.sym)
                res = rpc.events_on(True, events.hook_config(me, keep_all, fns)) or {}
            else:
                res = rpc.events_on(False) or {}
            self._ev = {'rpc': rpc, 'on': on, 'keep_all': keep_all, 'me': me, 'asked': time.time(),
                        'hooks': list(res.get('hooks') or []), 'failed': dict(res.get('failed') or {})}
            return self._ev

    def _events_sync_quiet(self):
        """_events_sync where a failure must not stop the caller."""
        try:
            self._events_sync()
        except Exception:
            pass

    @staticmethod
    def _events_line(ev):
        """The status line of the event hooks (_events_sync's state)."""
        if not ev['on']:
            return 'events: hooks off (Play-by-LMH with Matrix Vision off)'
        line = 'events: %d hooks on, %s' % (len(ev['hooks']), 'every player (Matrix Vision on)' if ev['keep_all'] else
                                             'yours and what you see (Matrix Vision off)')
        if ev['failed']:
            line += '; not attached: ' + '; '.join('%s: %s' % kv for kv in sorted(ev['failed'].items()))
        return line

    def _events_drained(self, got):
        """What one drain took from the ring (held under _ev_drain_lock, so the taps get the batches in order): the
        overflow is counted and each tap gets its own copy of the raw entries. A tap that fails changes nothing."""
        self._events_lost += int(got.get('dropped') or 0)
        raw = got.get('events') or []
        for tap in list(self._event_taps) if raw else ():
            try:
                tap([dict(e) if isinstance(e, dict) else list(e) for e in raw])
            except Exception as e:
                _log('an event tap failed: %s: %s' % (type(e).__name__, e))

    def _events_take(self, g):
        """One drain of the event ring for `events`: first what the Recorder's tick drained from this game (it keeps
        the raw entries for the agent, so neither reader loses any), then the ring. -> events_drain's {'events',
        'dropped'}."""
        with self._ev_drain_lock:
            got = g.rpc.events_drain() or {}
            self._events_drained(got)
            pending, dropped = self._ev_pending, self._ev_pending_dropped
            if self._ev_pending_rpc is not g.rpc:
                pending, dropped = [], 0
            self._ev_pending, self._ev_pending_dropped = [], 0
        # what this drain took from the ring the Recorder's tick never saw: the run's timeline gets it too (else an
        # event the agent drained first, such as "age reached Classical", is missing from the timeline)
        self._events_timeline(self.recorder, list(got.get('events') or []), int(got.get('dropped') or 0))
        if not pending and not dropped:
            return got
        return {'events': pending + list(got.get('events') or []),
                'dropped': dropped + int(got.get('dropped') or 0)}

    def _you_events(self, rec):
        """The Recorder's tick, every session: drain the event ring and give the Recorder your player's events, as
        `events` on In sight shows them (yours and what you saw of the others), one timeline line each. The raw
        entries wait for the agent's `events` (_events_take). Nothing is drained while your player cannot be read
        yet."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        if rpc is None:
            return 0
        st = self._events_sync()
        if not st or not st['on'] or st['rpc'] is not rpc or st['me'] < 0:
            return 0
        with self._ev_drain_lock:
            got = rpc.events_drain() or {}
            self._events_drained(got)
            raw = list(got.get('events') or [])
            dropped = int(got.get('dropped') or 0)
            if self._ev_pending_rpc is not rpc:
                self._ev_pending, self._ev_pending_dropped, self._ev_pending_rpc = [], 0, rpc
            self._ev_pending += raw
            self._ev_pending_dropped += dropped
            over = len(self._ev_pending) - YOU_EVENTS_KEEP
            if over > 0:
                del self._ev_pending[:over]
                self._ev_pending_dropped += over
        return self._events_timeline(rec, raw, dropped)

    def _events_timeline(self, rec, raw, dropped=0):
        """Your player's events among raw (entries drained from the ring) as timeline lines, as `events` on In sight
        shows them; every drain writes what it took (the Recorder's tick's and the agent's `events`). -> lines
        written."""
        st, g = self._ev, self.game
        if rec is None or not st or st.get('me', -1) < 0:
            return 0
        if dropped:
            rec.on_event({'type': 'note', 'text': 'the event ring overflowed: %d events lost' % dropped})
        if not raw:
            return 0
        lines = events.format(raw, st['me'] + 1, 'insight', _TypeNames(self, g))
        for ln in lines:
            m = _EVENT_LINE.match(ln)
            if m:
                rec.on_event({'type': 'event', 'text': m.group(2), 'frame': int(m.group(1))})
            else:
                rec.on_event({'type': 'event', 'text': ln})
        return len(lines)

    def op_events(self, wait=0, max=50, raw=False):
        """What happened in the match, from engine hooks: under attack, unit trained, building finished, research
        done, techs granted (start, bonus and age techs, one line per player and frame), age reached, unit or building
        lost, converted or captured, city captured or lost, and from the
        agent's poll: spotted, citizen idle, resources low or at the cap. One line each: frame, kind, ids, tile,
        oldest first; each event is handed out once. On In sight only your events and what your player saw of
        others (at the moment it happened); on Engine every player's, each line In sight would not show marked
        [engine]. wait: block up to that many seconds for the first event that may be shown (like inbox --wait);
        max: the newest lines kept."""
        g = self._game()
        st = self._events_sync(force=True)
        most = int(max) if max else 50
        wait_s = float(wait or 0)
        end = time.time() + (wait_s if wait_s > 0 else 0)
        raw_lines = raw                         # events --raw: one line per hit, as before the merging
        raw, lost, lost_engine = [], 0, 0      # overflow of drains made for In sight / for Engine

        def side_now():
            # the switches as they are now: everything drained is filtered by the side at the time it is handed out
            insight = self.sight == 'insight' or getattr(self._tl, 'mode', 'filtered') == 'filtered'
            st = self._ev
            return insight, ('insight' if insight else 'engine'), (st['me'] + 1 if st and st['me'] >= 0 else None)
        while True:
            st = self._ev
            if not st or not st['on']:
                break
            for_engine = st['keep_all']
            got = self._events_take(g)
            raw += got.get('events') or []
            if for_engine or (self._ev or {}).get('keep_all'):
                lost_engine += int(got.get('dropped') or 0)     # never told on In sight: it counts hidden events
            else:
                lost += int(got.get('dropped') or 0)
            _i, side, me = side_now()
            if events.select(raw, me, side) or time.time() >= end or self.exiting:
                break
            time.sleep(self.events_poll_s)
        self.last = time.time()
        st = self._ev
        insight, side, me = side_now()
        if not insight:
            lost += lost_engine
        picked = events.select(raw, me, side)
        lines = events.format(raw, me, side, _TypeNames(self, g), raw_lines=bool(raw_lines))
        head = []
        if not st or not st['on']:
            head.append('events: the hooks are off: ' + refusal('events', self.play_mode, self.sight))
        else:
            if st['failed']:
                head.append(self._events_line(st))
            if st['me'] < 0:
                head.append('(your player cannot be read yet: no events of yours or of what you see are shown)')
        if lost:
            head.append('(the event ring overflowed: some events were lost; read events more often)' if insight else
                        '(the event ring overflowed: %d events lost; read events more often)' % lost)
        if len(lines) > most:
            head.append('(%d earlier event lines left out: max %d)' % (len(lines) - most, most))
            lines = lines[-most:]
        if not lines:
            lines = ['no events' + (' within %g s' % wait_s if wait_s > 0 else '')]
        return {'events': picked, 'lines': head + lines, 'dropped': bool(lost) if insight else lost}


class _TypeNames:
    """events.format's world: type names by type index, read once per game (TypeOps.type_name)."""
    def __init__(self, d, g):
        self.d, self.g = d, g

    def type_name(self, i):
        return self.d.type_name(self.g, i)

    def tech_label(self, i, player):
        """A tech as player (from 1) sees it now (TypeOps.tech_label: the game's name for it in that player's age)."""
        return self.d.tech_label(self.g, i, player - 1)
