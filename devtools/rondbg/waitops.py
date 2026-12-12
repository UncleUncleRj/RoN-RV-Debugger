"""The `wait` op: a frame, a match, the menus or an amount of game time."""
import time


class WaitOps:
    """Daemon mixin: the `wait` op."""
    WAIT_CAP_S = 120
    WAIT_SLICE = 30             # frames per wait job: a message from the person is noticed within 2 s of game time
    WAIT_SLICE_MS = 5000        # a slice's deadline: a pause in the middle is noticed within 5 s
    WAIT_STALL_S = 20           # wait --seconds: the frame standing still this long (wall clock) ends it
    MAP_POLL_MS = 1000          # wait --playing: how often the Conquer the World map is looked at

    def op_wait(self, frame=None, playing=False, menu=False, timeout=60, seconds=None):
        """Wait for a frame, a playing match, the menus, an amount of game time (seconds), or else the next pump."""
        g = self._game()
        if seconds is not None:
            return self._wait_seconds(g, float(seconds))
        if playing and frame is None:
            return self._wait_playing(g, float(timeout))
        cond = {'frame': int(frame)} if frame is not None else {'menu': True} if menu else {'pump': True}
        r = g.job('wait', cond, int(timeout * 1000))
        return dict(r, lines=['reached %s: frame %d, %s' % (cond, r['frame'], 'playing' if r['playing'] else 'not playing')])

    def _wait_playing(self, g, timeout):
        """wait --playing: until a match plays, or until the Conquer the World map waits for the player (any phase
        but the other nations' turns, seen twice in a row): no battle plays there until campaign fight starts one, so
        waiting on would only stall the campaign (a wait for a match would sit out its whole 120 s on the map)."""
        import campaign
        end = time.time() + max(0.0, timeout)
        cond = {'playing': True}
        seen = None
        while True:
            left = end - time.time()
            try:
                r = g.job('wait', cond, int(max(50, min(left * 1000, self.MAP_POLL_MS))))
                return dict(r, lines=['reached %s: frame %d, %s' % (cond, r['frame'],
                                                                    'playing' if r['playing'] else 'not playing')])
            except RuntimeError as e:
                if 'not reached' not in str(e):
                    raise
                err = e
            try:
                v = campaign.read_view(g)
            except Exception:
                v = None
            ph = v['phase'] if v else None
            if ph and ph != 'busy':
                if seen == ph:
                    head = campaign.view_lines(v)[0]
                    return {'frame': 0, 'playing': False, 'ctw_map': ph,
                            'lines': ['no battle plays: the Conquer the World map waits for you. %s' % head,
                                      'campaign shows the turn; campaign fight starts a battle']}
                seen = ph
            else:
                seen = None
            if time.time() >= end:
                raise RuntimeError('wait {"playing":true} not reached within %d ms (%s)' % (
                    int(timeout * 1000), str(err).split('\n')[0].split(' ms ', 1)[-1].strip(' ()')))

    def _wait_seconds(self, g, seconds):
        """wait --seconds: that much game time (15 frames a second), no game event ending it, at most WAIT_CAP_S;
        a message from the person in the window ends it at once (the agent answers every message first); paused:
        returns at once (the pause is the person's); a game window that stops the frames, or no frame for
        WAIT_STALL_S, ends it within a slice. Then one status line: time, treasury, population."""
        from leaderdata import treasury_line
        lines = []
        if seconds > self.WAIT_CAP_S:
            lines.append('(wait is at most %d s at a time)' % self.WAIT_CAP_S)
            seconds = self.WAIT_CAP_S
        st = g.rpc.status()
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        f0 = cur = st['frame']
        target = f0 + int(round(seconds * 15))
        why = None
        moved = time.time()             # when the frame last moved (wall clock)
        while why is None and cur < target:
            if self.inbox.unread():
                why = 'a message from the person came: read it and answer first'
                break
            st = g.rpc.status()
            if st.get('paused'):
                why = 'the game is paused (the pause is the person\'s)%s' % ('' if cur > f0 else ': nothing waited')
                break
            if not st.get('playing'):
                why = 'the match ended'
                break
            try:
                r = g.job('wait', {'frame': min(target, cur + self.WAIT_SLICE)}, self.WAIT_SLICE_MS)
            except RuntimeError as e:
                if 'not reached' not in str(e):
                    raise
                # a slice that timed out: the frame stood still (or crawled). A game window holds it (the modal
                # loop runs no frames: a wait under one would never end), or nothing moves at all
                st = g.rpc.status()
                now = st.get('frame', cur)
                if now > cur:
                    moved = time.time()
                cur = now
                if st.get('modal') and not st.get('paused'):
                    why = 'a game window is open and holds the match: modal reads it, modal --press answers it'
                elif time.time() - moved >= self.WAIT_STALL_S:
                    why = 'the match did not move for %d s: state, modal or look tell why' % self.WAIT_STALL_S
                continue
            if r['frame'] > cur:
                moved = time.time()
            cur = r['frame']
            if not r.get('playing'):
                why = 'the match ended'
        head = 'waited %d s of game time: frame %d' % (round((cur - f0) / 15.0), cur)
        if why:
            head += ' (%s)' % why
        lines.append(head)
        try:
            me = [p for p in self.players(g) if p.get('you')][0]
            lines.append('  ' + treasury_line(me))
            if me.get('pop_cap'):
                lines.append('  population %d of %d' % (me['pop'], me['pop_cap']))
        except Exception:
            pass
        return {'frame': cur, 'waited_frames': cur - f0, 'lines': lines}
