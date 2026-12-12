"""RON Revived's ally requests: read from its log, weighed, posted, and its request panel watched."""
import time

from daemonutil import _log


class AllyOps:
    """Daemon mixin: RON Revived's ally requests, read from its log, weighed, posted, and its request panel watched."""
    def _plugin_line(self, name, line, frame):
        """A line RON Revived's log gained (the Recorder's tail, its tick thread, under its lock: no game call). Its
        ally requests (allyask.py): a new one to you wakes the agent like a chat line, and so do the closes and
        marches that follow; while the person plays (You play) nothing goes to the agent."""
        book = self.ally_asks
        if book is None or name != 'ron_camera.log' or 'ally request:' not in line:
            return
        roster = getattr(self, '_roster', None) or {}
        me = roster.get('me')
        ev = book.feed(line, frame if isinstance(frame, int) and frame >= 0 else None,
                       me + 1 if isinstance(me, int) else None)
        if ev is None or self.player == 'you':
            return
        frame = frame if isinstance(frame, int) and frame >= 0 else None
        if ev.get('ask'):
            # a new request: _ally_tick posts it, right after this tail, with the facts it reads from the game
            with self._ally_lock:
                self._ally_pending.append((ev, frame))
            return
        if ev.get('text'):
            self._ally_post(ev, ev['text'], frame)

    def _ally_post(self, ev, text, frame):
        """One ally line to the agent's inbox (kind ally) and the action log."""
        m = self.inbox.post(text, kind='ally', frame=frame)
        self.actions.record('game', 'ally_request', {'text': text, 'id': m['id'],
                                                     **{k: v for k, v in ev.items() if k not in ('text', 'ask')}},
                            {}, 0, frame)

    def _ally_tick(self):
        """Once a second from the Recorder's tick, outside its lock (game reads are allowed): the new ally requests go
        to the agent with the facts to weigh them by, and RON Revived's request panel is watched (allypanel.py)."""
        book, g = self.ally_asks, self.game
        with self._ally_lock:
            pending, self._ally_pending = self._ally_pending, []
        if book is None:
            return
        for ev, frame in pending:
            try:
                facts = self._ally_facts(g, ev['ask'])
            except Exception:
                facts = None
            self._ally_post(ev, book.ask_text(ev['ask'], self._ally_names(), facts), frame)
        try:
            self._ally_panel_tick(g, book)
        except Exception as e:
            _log('ally panel: not read: %s: %s' % (type(e).__name__, e))

    def _ally_facts(self, g, q):
        """What the agent weighs a request by (allyask.Book.ask_text): your stock and income of the resource asked,
        your army, the ally's and your score and military, the name of what the ally saves for. Memory reads; with
        Matrix Vision off only what the game shows every player."""
        if g is None or not g.alive():
            return None
        shared = bool(getattr(self, 'online', False)) or getattr(self, 'sight', 'engine') != 'engine'
        rows = self.players(g, shared=shared, calls=False) or []
        you = next((r for r in rows if r.get('you')), None)
        ally = next((r for r in rows if r.get('player') == q['from']), None)
        facts = {}
        if you:
            facts['you'] = {'score': you.get('score'), 'military': you.get('military')}
            facts['army'] = you.get('military')
            if q['kind'] == 'resources':
                facts['stock'] = (you.get('treasury') or {}).get(q['res'])
                facts['per_min'] = (you.get('per_min') or {}).get(q['res'])
        if ally:
            facts['ally'] = {'score': ally.get('score'), 'military': ally.get('military')}
        if q.get('wants') is not None:
            name = self.type_name(g, q['wants'])
            if name and name != '?':
                facts['want'] = name
        return facts

    def _ally_panel_tick(self, g, book):
        """RON Revived's request panel: its showing and hiding go to the action log and the timeline; up with no
        request read from the log (a line lost) for a few seconds, the agent is told what is on screen."""
        import allypanel
        if g is None or not g.alive() or not g.rpc or (hasattr(g, 'link_dead') and g.link_dead()):
            return
        if self._ally_watch is None:
            self._ally_watch = allypanel.Watch(clock=time.time)
        change = self._ally_watch.tick(g)
        st = self._ally_watch.state
        rec = self.recorder
        frame = getattr(rec, 'frame', None) if rec is not None else None
        a = book.on_panel(frame if isinstance(frame, int) else None)
        if change:
            args = {'shown': change == 'shown', 'player': a}
            if change == 'shown' and st:
                args.update(accept=list(st['accept']), decline=list(st['decline']))
            self.actions.record('game', 'ally_panel', args, {}, 0, frame)
            if rec is not None:
                rec.note("RON Revived's ally request panel %s%s" % (
                    'up' if change == 'shown' else 'closed', ' (player %d\'s request)' % a if a else ''))
        shown = bool(st and st['shown'])
        if not shown or a is not None:
            self._ally_unknown = None
            return
        if self._ally_unknown is None:
            self._ally_unknown = [time.time(), False]
        elif not self._ally_unknown[1] and time.time() - self._ally_unknown[0] >= 2.5 and self.player != 'you':
            self._ally_unknown[1] = True
            text = ("ALLY REQUEST: RON Revived's request panel is on screen, but its log line was not read, so the "
                    "engine cannot tell who asks or what: look at the middle of the screen, weigh it, and answer it "
                    "by hand with your reason: click Accept at (%d, %d) or Decline at (%d, %d)." % (
                        tuple(st['accept']) + tuple(st['decline'])))
            self._ally_post({'what': 'panel'}, text, frame if isinstance(frame, int) else None)

    def ally_panel(self, frame=None):
        """The panel on screen for state and modal lines: {'player', 'accept', 'decline'}, or None (no game read: the
        last tick's)."""
        w = self._ally_watch
        st = w.state if w is not None else None
        if not st or not st['shown'] or self.ally_asks is None:
            return None
        return {'player': self.ally_asks.on_panel(frame), 'accept': st['accept'], 'decline': st['decline']}

    def _ally_names(self):
        """Player number (from 1) -> name, from the roster the last players read kept (no game call)."""
        names = (getattr(self, '_roster', None) or {}).get('names') or {}
        return {who + 1: n for who, n in names.items() if n}

    def ally_lines(self, frame=None):
        """The open ally requests and the allied armies waiting for yours (state, modal); [] without RON Revived's."""
        book = self.ally_asks
        if book is None or self.player == 'you':
            return []
        return book.lines(frame, self._ally_names(), self.ally_panel(frame))
