"""The `status` and `debug_status` ops and the multiplayer debug mode."""
import rpclink
from rules import debug_call_refusal


class StatusOps:
    """Daemon mixin: the `status` and `debug_status` ops and the multiplayer debug mode."""
    def op_status(self):
        """The game's state (pid, run, exe, frame, what plays, the switches, who plays), or no game; a game that does
        not answer is named without a call to it."""
        g = self.game
        if g and getattr(g, 'link_dead', lambda: False)() and g.alive():
            # the game runs but does not answer (rpclink.py): say so at once, so End and the host's question work
            st = g.link_state() or {}
            run = g.run.name if g.run else None
            return {'game': {'pid': g.pid, 'run': run, 'owned': g.owned, 'link': st},
                    'lines': ['pid %d  run %s: %s' % (g.pid, run, rpclink.dead_text(st.get('silent_s', 0)))]}
        s = self.game.status() if self.game else None
        if not s:
            last = self.game.run.name if self.game and self.game.run else None
            return {'game': None, 'last_run': last, 'lines': ['no game' + (' (last run %s)' % last if last else ''),
                                                              self._modes_line()] + self._player_lines()}
        # the Conquer the World map is not "menu/setup": the campaign waits there for the player (campaign reads it)
        on_map = not s['playing'] and self._on_ctw_map()
        lines = ['pid %d  run %s  exe %s  frame %d  %s  pump %s  hooks %d' % (
            s['pid'], s['run'], s.get('exe_variant') or '?', s['frame'],
            ('playing, PAUSED' if s.get('paused') else 'playing') if s['playing'] else
            'on the Conquer the World map (no battle; campaign reads it)' if on_map else 'menu/setup',
            ('%d ms ago' % s['pumpAgeMs']) if s['pumpAgeMs'] >= 0 else 'not yet', s['hooks']),
                 'counts: %d pump calls, %d Game::loop, %d Game::do_frame' % (s['pumpCalls'], s.get('loopCalls', 0),
                                                                          s['frames'])]
        starting = None if on_map else self._starting_line(s)
        if starting:
            lines.insert(1, starting)
        if s.get('mode'):
            lines.append('mode %s  activation %s  drawn %d  flips %d  presented %d  flag found cleared %d' % (
                s['mode'], s.get('activation') or 'off', s.get('drawn', 0), s.get('flips', 0),
                s.get('presented', 0), s.get('activeCleared', 0)))
        w = s.get('window')
        if not w:
            lines.append('window: none')
        else:
            lines.append('window: %r%s%s%s%s%s' % (
                w['title'], ' minimised' if w['minimised'] else '', ' foreground' if w['foreground'] else '',
                ' cloaked' if w.get('cloaked') else '', ' toolwindow' if w.get('toolwindow') else '',
                ' TAKES CLICKS' if w.get('hit') else ''))
        for pu in s.get('popups') or []:
            lines.append('pop-up at frame %s %s: %s: %s' % (
                pu['frame'], 'shown' if pu.get('shown') else 'answered %s' % pu['answer'], pu['caption'],
                ' '.join(pu['text'].split())[:160]))
        dl = s.get('dbgline') or {}
        if dl.get('posted') or dl.get('dropped') or dl.get('error'):
            lines.append('game lines: %d posted, %d dropped%s' % (dl.get('posted', 0), dl.get('dropped', 0),
                                                                  ', last error: %s' % dl['error'] if dl.get('error')
                                                                  else ''))
        if s.get('headlessError'):
            lines.append('headless problem: ' + s['headlessError'])
        s['capture'] = self.capture_status()
        if s.get('captureDll') and s['captureDll'] != 'loaded':
            lines.append('capture DLL: ' + s['captureDll'])
        if s.get('capture'):
            c = s['capture']
            lines.append('capture: %s' % ('error %s' % c['error'] if c.get('error') else
                                          '%s, %d frames, %dx%d' % ('on' if c.get('wanted') else 'idle',
                                                                    c.get('seq', 0) // 2, c.get('width', 0),
                                                                    c.get('height', 0))))
        s['audio'] = self.audio_status()
        if s.get('audio'):
            a = s['audio']
            lines.append('audio: %s' % (a['error'] if a.get('error') else 'off' if a.get('state') == 'off' else
                                        '%s, %s%s, %d callbacks (%d active, peak %.3f)' % (
                                            a.get('state') or 'off',
                                            ('%d Hz' % a['sample_rate']) if a.get('sample_rate') else 'no format yet',
                                            ', streaming' if a.get('wanted') else ', idle',
                                            a.get('callbacks', 0), a.get('active_cbs', 0), a.get('peak', 0.0))))
        lines.append('multiplayer %s  automation flag %s  %s%s' % (s['mp'], s['automation'], self._modes_line(),
                                                                   '  ONLINE MODE' if self.online else ''))
        lines.append(self._steam_line(getattr(self.game, 'info', None) or {}, s))
        lines.append(self._debug_mode_line(self.debug_mode(s)))
        ev = self._ev
        if ev and ev['rpc'] is getattr(self.game, 'rpc', None):
            s['events'] = {k: ev[k] for k in ('on', 'keep_all', 'hooks', 'failed')}
            lines.append(self._events_line(ev))
        lines += self._player_lines()
        return {'game': s, 'lines': lines}

    # -- the multiplayer debug mode (docs/debug-sessions.md) -------------------------------------------------------
    def debug_mode(self, status=None):
        """'multiplayer' while a multiplayer match plays (the Recorder's mp, else the game's status: mp and playing),
        else 'single'. status: a Game.status() already read (else one is read)."""
        rec = self.recorder
        if rec is not None and getattr(rec, 'mp', False):
            return 'multiplayer'
        s = status
        if s is None:
            g = self.game
            if g is None or not getattr(g, 'rpc', None):
                return 'single'
            try:
                s = g.rpc.status()
            except Exception:
                return 'single'
        return 'multiplayer' if s and s.get('mp') and s.get('playing') else 'single'

    def op_debug_status(self):
        """The window's debug status (docs/debug-sessions.md "The window"): the session's mode, its problems (every
        error and warning the timeline counted, severe ones included), the latest of those lines (recent: [{at, kind,
        text, n}], oldest first, Recorder.recent_problems) and severe problems (its incidents), the last incident
        ({kind, text, folder: its full path, at: game time}) and the session (run) folder; '' before the first
        start."""
        return self.debug_status()

    def debug_status(self, status=None):
        """op_debug_status; status: a Game.status() already read (the viewer's second's status), else debug_mode
        reads one."""
        rec = self.recorder
        out = {'mode': self.debug_mode(status), 'problems': 0, 'recent': [], 'severe': 0, 'last': None,
               'folder': ''}
        if rec is None:
            return out
        out['folder'] = str(rec.run)
        try:
            out['problems'] = int(rec.card().get('warnings') or 0)
        except Exception:
            pass
        try:
            out['recent'] = rec.recent_problems()
        except Exception:
            pass
        with rec.book.lock:
            incs = list(rec.book.incidents)
        out['severe'] = len(incs)
        if incs:
            i = incs[-1]
            out['last'] = {'kind': i.kind, 'text': i.text, 'folder': str(i.path), 'at': i.game_time}
        return out

    @staticmethod
    def _debug_mode_line(mode):
        return 'debug mode: multiplayer (reads only)' if mode == 'multiplayer' else 'debug mode: single'

    def _plan_call(self, op, fn):
        """A game call or write the debug sessions make (op names it): refused in the multiplayer debug mode, except
        the message log line (rules.debug_call_refusal); else fn()."""
        why = debug_call_refusal(self.debug_mode(), op)
        if why:
            raise RuntimeError(why)
        return fn()

    @staticmethod
    def _steam_line(info, s):
        """Steam as the start had it, and for Steam on what SteamAPI_Init returned (rpc early; Game.status)."""
        if not info.get('steam'):
            return 'steam: off'
        signed = s.get('steamInit')
        if signed is None:
            return 'steam: on (sign-in not known yet)'
        return 'steam: on (signed in)' if signed else 'steam: on (not signed in)'

    def _player_lines(self):
        """Who plays (You play) and, for a Main Menu start at the menus, the Play lock."""
        lines = ['player: %s  recording: %s' % (self.player, 'on' if self.recording else 'off')]
        try:
            if self.play_locked():
                lines.append('play: locked on LMH until a battle starts')
        except Exception:
            pass
        return lines

    def _starting_line(self, s):
        """While a start that was a match or a campaign has not reached its first frame, status says so: at that
        point the game shows "menu/setup" like a game left at its menus, and the agent hands a starting match to
        its player at once instead of waiting for the load."""
        ls = self.last_start or {}
        if s.get('playing') or s.get('frame') or self.online:
            return None
        if self._ctw_starting is not None:      # _ctw_agent's op_start still runs: last_start is not the campaign's yet
            ls = {'ctw': self._ctw_starting}
        if 'ctw' in ls:
            return 'starting: a Conquer the World campaign%s (no battle playing yet)' % (
                ' as %s' % ls['ctw'] if ls['ctw'] else '')
        if ls.get('autostart'):
            return 'starting: a match is loading; it plays by itself once loaded'
        return None
