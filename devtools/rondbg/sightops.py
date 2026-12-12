"""SightOps: the In sight limits each request is held to, and `eval` and `watch`, which check them first.

Daemon.handle gives each request a mode in `_tl.mode`. `_filtered` (answers limited to what the player could see)
and `_limited` (the raw tools held to the In sight limits of sightlimits.py) read it, `_limit_now` reads the
switches again before a long op answers, and `_limit_me` / `_limit_target` raise the one-line refusals. The other
op mixins call them too (inspectops, hookops, playerops, unitops, mapops, orderops, playcheckops). `eval` checks
each script call against the Atlas's table of script functions before it runs; `watch` sets a hardware watchpoint.
"""
len_ = len      # op_watch has a parameter called len
READONLY_PREFIXES = ('get_', 'is_', 'num_', 'find_', 'has_', 'can_', 'count', 'population', 'score',
                     'resource_position', 'timer_expired', 'involved_', 'object_near', 'building_near')
# script functions that only move the view (ScenarioFuncSet::move_camera sets the camera's pan target at
# MiscAccess::camera+0x2A0..+0x2B0, tile * 192 + 96): no allow_sim, and the run is not marked altered
VIEW_ONLY = ('move_camera', 'jump_camera', 'center_camera_on')


class SightOps:
    # -- watch ------------------------------------------------------------------------------------
    def op_watch(self, path, kind='write', len=4, seconds=10, n=20):
        """Hardware watchpoint on a state path (game.frame, va:0x..): who writes (or reads) it."""
        size = int(len)
        if size not in (1, 2, 4):
            raise ValueError('watch length must be 1, 2 or 4')
        if kind not in ('write', 'rw'):
            raise ValueError('kind must be write or rw')
        from paths import evaluate
        g = self._game()
        started_limited = self._limited()
        v = self._limit_target(g, path, 'watch') if started_limited else evaluate(g.ctx(), path)
        self.hook_seq += 1
        wid = 'w%d' % self.hook_seq
        _e, start = g.events_since(0)
        g.rpc.watch(wid, v.addr, size, 'rw' if kind == 'rw' else 'w', int(n))
        done = g.wait_event(lambda e: e.get('type') == 'watch-done' and e.get('id') == wid, float(seconds))
        if not done:
            g.rpc.unwatch(wid)
            done = g.wait_event(lambda e: e.get('type') == 'watch-done' and e.get('id') == wid, 3)
        evs = [e for e in g.events_since(start, ('watch',))[0] if e.get('id') == wid]
        limited = self._limit_now()             # a switch to In sight while it waited limits the reply
        if limited and not started_limited:
            self._limit_target(g, path, 'watch')    # the target as In sight would have checked it: else refused
        where = '' if limited else ' @0x%X' % v.addr          # In sight names no memory of its own
        lines = ['%s%s (%d bytes, %s): %d hits, %d shown' % (path, where, size, kind,
                                                             done['hits'] if done else -1, len_(evs))]
        for e in evs:
            pc = e['pc']
            name = self.sym.name_at(pc) if isinstance(pc, int) else pc
            # only the game's own frames (the fuzzy backtrace also finds addresses in system DLLs)
            stack = [self.sym.name_at(a) for a in e.get('stack', []) if isinstance(a, int)][:4]
            lines.append('  f%s  %s (the instruction after the access)%s' % (
                e.get('frame'), name, ('  <- ' + ' <- '.join(stack)) if stack else ''))
        return {'id': wid, 'events': evs, 'lines': lines}

    # -- eval -------------------------------------------------------------------------------------
    def op_eval(self, expr, allow_sim=False, timeout=10):
        """One script expression through the console's eval, checked first against the Atlas's table of
        the game's script functions (names and argument counts). Read-only calls (get_, is_, num_ ...)
        need no allow_sim; anything else does, and marks the run altered."""
        from atlas import eval_calls
        idx = self.atlas()
        calls = eval_calls(expr)
        if not calls:
            raise ValueError('eval wants a call such as num_players() or population(1)')
        problems = []
        for name, n in calls:
            f = idx.script_function(name)
            if not f:
                near = idx.near_functions(name)
                problems.append('%s is not a game script function%s' % (
                    name, ' (did you mean %s?)' % ', '.join(near) if near else ''))
                continue
            need = len([p for p in f.params if '=' not in p])
            if not need <= n <= len(f.params):
                problems.append('%s takes %d argument(s): %s(%s), got %d' % (name, len(f.params), name,
                                                                             ', '.join(f.params), n))
        if problems:
            raise ValueError('; '.join(problems) + ' (Atlas: script-functions.html#reference)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game')
        if self._limited() and not getattr(self._tl, 'orders_checked', False):
            # In sight: every call checked before anything runs (sightlimits.check_eval); script orders that army
            # checked itself (your own units, orders_checked) are not checked again
            import sightlimits
            me = self._limit_me(g, 'eval')
            why = sightlimits.check_eval(expr, me, sightlimits.SightWorld(g, me))
            if why:
                raise RuntimeError(why)
        readonly = all(name.startswith(READONLY_PREFIXES) or name in VIEW_ONLY for name, _n in calls)
        if not readonly and not allow_sim:
            raise RuntimeError('%s may change the game; pass allow_sim to run it (the run is then marked altered)'
                               % ', '.join(sorted({n for n, _ in calls if not n.startswith(READONLY_PREFIXES)})))
        if not readonly:
            g.altered.append('eval: ' + expr)
        r = g.job('console', {'line': 'eval ' + expr}, int(timeout * 1000))
        lines = r['lines'] or ['(no output)']
        return {'value': lines[-1] if lines else None, 'frame': r['frame'], 'lines': lines}

    # -- the In sight limits of this request ----------------------------------------------------------
    def _filtered(self):
        """True when this request's answer is limited to what the player could see (Play-by-Wire + In sight during
        a match; Daemon.handle sets the mode). A request with no mode set is filtered (fail closed)."""
        return getattr(self._tl, 'mode', 'filtered') == 'filtered'

    def _limited(self):
        """True when this request runs within the In sight limits on what goes in and comes out (the raw tools and
        script orders on Play-by-Wire + In sight during a match; Daemon.handle sets the mode, sightlimits.py)."""
        return getattr(self._tl, 'mode', None) == 'limited'

    def _limit_now(self):
        """_limited() for a long raw op (trace, watch, count) about to answer: the switches are read again, as the
        person may have flipped them while it waited. A switch to In sight limits the reply (never the other way:
        an op that started limited stays limited); a switch to a combination that refuses the op refuses the
        reply. Only the agent's requests are re-read (Daemon.handle sets _tl.recheck)."""
        rc = getattr(self._tl, 'recheck', None)
        if rc:
            op, args = rc
            mode, source = getattr(self._tl, 'mode', None), getattr(self, 'source', None)
            try:
                now = self.mode_of(op, args)
            finally:        # mode_of can tell the agent (a nested handle on this thread): this request's state stays
                self._tl.mode, self._tl.recheck, self.source = mode, rc, source
            if now == 'refused':
                from rules import refusal
                raise RuntimeError(refusal(op, self.play_mode, self.sight, now))
            if now == 'limited':
                self._tl.mode = 'limited'
        return self._limited()

    def _limit_me(self, g, op):
        """Your player (from 1) for an In sight limit; raises the one-line refusal when it cannot be read (nothing can
        be attributed then)."""
        import sightlimits
        try:
            return self._me(g)
        except Exception as e:
            raise RuntimeError(sightlimits.refusal(op, 'your player cannot be read, so nothing is attributed: %s' % e))

    def _limit_target(self, g, path, op, record_ok=False):
        """A named path for get, dump, watch, set and call's this, held to In sight (sightlimits.check_target):
        -> its Value; raises the one-line refusal. Your player and your setup row from _seat."""
        import sightlimits
        try:
            slot, who = self._seat(g)
        except Exception as e:
            raise RuntimeError(sightlimits.refusal(op, 'your player cannot be read, so nothing is attributed: %s' % e))
        why, v = sightlimits.check_target(g.ctx(), path, who + 1, slot, op, record_ok)
        if why:
            raise RuntimeError(why)
        return v
