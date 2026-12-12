"""The Play and Matrix Vision switches: what the agent may do now, and the viewer's switch routes."""
from rules import COMBINATIONS, PLAY_LOCK_REASON, PLAY_MODES, SIGHT_MODES, SIGHT_TOGGLE, map_rule, mode_rule


class SwitchOps:
    """Daemon mixin: the Play and Matrix Vision switches, what they let the agent do now, and the viewer's routes."""
    def _in_match(self):
        """The game's status while a match plays, else None (the switches apply only then; the menus and the lobby
        take any command). A game whose state cannot be read counts as in a match: {'playing': True}."""
        g = self.game
        if not g or not g.rpc:
            return None
        try:
            if not g.alive():
                return None
            s = g.rpc.status()
            return s if s.get('playing') else None
        except Exception:
            return {'playing': True}

    def mode_of(self, op, args=None):
        """What the switches let op do now (rules.mode_rule): 'run' outside a match, but on the Conquer the World map
        the Play switch counts for the mouse and keys and for campaign (rules.map_rule). A match that turns out
        multiplayer moves Sight to In sight once, as it starts, and the agent is told."""
        s = self._in_match()
        on_map = not s and self._on_ctw_map()
        self._tl.playing = bool(s) or on_map
        self._tl.on_map = on_map
        self._menu_lock_sync(bool(s))
        with self._modes_lock:
            if not s:
                self._mp_match = False
                return map_rule(op, args or {}, self.play_mode, self.sight) if on_map else 'run'
            moved = False
            if s.get('mp') and not self.online and not self._mp_match:    # an online start chose its own
                self._mp_match = True
                moved, self.sight = self.sight != 'insight', 'insight'
        if moved:
            self._tell_modes('notice', 'This match is multiplayer: %s moved to off.' % SIGHT_TOGGLE)
        return mode_rule(op.replace('-', '_'), args or {}, self.play_mode, self.sight)

    def _on_ctw_map(self):
        """True while the Conquer the World map (or a window over it) holds the input and no battle plays
        (campaign.map_up); False when it cannot be read."""
        g = self.game
        if not g or not g.rpc:
            return False
        try:
            import campaign
            return bool(g.alive() and campaign.map_up(g))
        except Exception:
            return False

    def _tell_modes(self, kind, head):
        """The agent's message on a switch: what changed, then the combination and what it may use."""
        text = '%s Now %s' % (head, COMBINATIONS[(self.play_mode, self.sight)])
        if self.online and self.sight == 'engine':
            text += ' This is an online game: do not read anything the other players cannot see.'
        self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': kind, 'text': text}})

    # -- You play and the Main Menu start (docs/you-play.md) -------------------------------------------
    def you_playing(self):
        """True while the person's own game (a You start) runs: the agent only reads and talks (handle)."""
        g = self.game
        return self.player == 'you' and g is not None and bool(g.needs_stop())

    def play_locked(self):
        """A Main Menu start for the agent keeps the Play switch on Play-by-LMH until a battle starts."""
        if not (self.menu_start and self.player == 'agent'):
            return False
        playing = self._in_match() is not None
        self._menu_lock_sync(playing)
        return not playing

    def _menu_lock_sync(self, playing):
        """A Main Menu start: a battle starting unlocks the Play switch (it stays where it is, LMH) and the agent is
        told; back at the menus it locks on Play-by-LMH again (told when that moves it)."""
        if not (self.menu_start and self.player == 'agent'):
            return
        if playing and not self._menu_battle:
            self._menu_battle = True
            self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'notice', 'text': (
                'A battle started: the Play switch is unlocked and stays on %s until the person flips it.'
                % PLAY_MODES[self.play_mode])}})
        elif not playing and self._menu_battle:
            self._menu_battle = False
            if self.play_mode != 'lmh':
                self.play_mode = 'lmh'
                self._events_sync_quiet()
                self._tell_modes('playmode', 'Back at the menus: Play is locked on Play-by-LMH until a battle starts.')

    def set_play_mode(self, mode):
        """The viewer's Play switch: Play-by-Wire, Hybrid or Play-by-LMH (only the person switches; the agent is
        told)."""
        if mode not in PLAY_MODES:
            raise ValueError('play mode must be one of %s' % ', '.join(PLAY_MODES))
        if self.player == 'you':
            raise RuntimeError('the person is playing: the agent switches do not apply')
        if mode != 'lmh' and self.play_locked():
            raise RuntimeError(PLAY_LOCK_REASON)
        before, self.play_mode = self.play_mode, mode
        if mode != before:
            self._events_sync_quiet()
            self._tell_modes('playmode', 'Switched Play to %s.' % PLAY_MODES[mode])
        return {'play_mode': mode, 'name': PLAY_MODES[mode]}

    def set_sight(self, mode):
        """The viewer's Matrix Vision toggle: 'engine' on, 'insight' off (only the person switches; the agent is
        told)."""
        if mode not in SIGHT_MODES:
            raise ValueError('sight must be one of %s' % ', '.join(SIGHT_MODES))
        if self.player == 'you':
            raise RuntimeError('the person is playing: the agent switches do not apply')
        before, self.sight = self.sight, mode
        if mode != before:
            self._events_sync_quiet()
            self._tell_modes('sight', 'Turned %s %s.' % (SIGHT_TOGGLE, 'on' if mode == 'engine' else 'off'))
        return {'sight': mode, 'name': SIGHT_MODES[mode]}

    def _modes_line(self):
        """The status line naming both switches as they are now."""
        return 'play: %s, %s' % (PLAY_MODES[self.play_mode], SIGHT_MODES[self.sight])
