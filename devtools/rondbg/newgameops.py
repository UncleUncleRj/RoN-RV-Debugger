"""The named starts: a Conquer the World campaign, a New Battle, a Random Quick Match, the Main Menu."""
import time

from daemonutil import _ends_sweep, _lifecycle, _log
from startops import PLAYERS


class NewGameOps:
    """Daemon mixin: the named starts (Conquer the World, New Battle, Random Quick Match, Main Menu)."""
    # -- Conquer the World: a new campaign at once --------------------------------------------------
    def op_ctw_nations(self):
        """The nations a new Conquer the World campaign can start as: Random, then the game's own nation
        names (from its autostart.ini list, so a mod's nations are included), A to Z."""
        import ctw
        names = ctw.nation_names()
        return {'nations': ['Random'] + sorted(n for n in names if n), 'lines': ['Random, ' + ', '.join(
            sorted(n for n in names if n))]}

    @_ends_sweep
    @_lifecycle
    def op_ctw(self, nation='Americans', timeout=60, player='agent', recording=True, steam=True):
        """A new Conquer the World campaign as `nation` for the agent (_ctw_agent), or, with player 'you', the game
        opened at the campaign screen for the person (_ctw_you; nation does not apply). steam: let SteamAPI_Init
        run (docs/debug-sessions.md "Steam")."""
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        if player == 'you':
            return self._ctw_you(timeout, recording, steam)
        return self._ctw_agent(nation, timeout, steam, recording)

    def _ctw_clear_start_marker(self):
        """A Conquer the World start reached a game screen: its start counts as good for the plugin loader, which
        would otherwise keep plugins\\.start-marker and load no plugins at the next start (ctw.clear_start_marker)."""
        import common
        import ctw
        if ctw.clear_start_marker(common.GAME):
            _log("ctw: the plugin loader's start marker deleted (a Conquer the World start never draws the main menu)")

    def _ctw_you(self, timeout, recording, steam=True):
        """You play: the game opens (its menu loop's next game set to Conquer the World, as for the agent), and the
        person gets it at the Conquer the World campaign screen, the one the main menu's Conquer the World button
        opens: no click, no nation preselection, nothing past that screen. When the main menu comes up instead, or
        nothing within `timeout`, they get the game where it is; the reply and the Recorder's setup line say so."""
        import ctw
        lines = []
        lines += self._stop_before_start()
        self._you_hold = True                   # the Recorder starts below, once the screen is known
        try:
            lines += self.op_start(autostart=False, next_game=ctw.GAME_TYPE_CTW, player='you',
                                   recording=recording, steam=steam)['lines']
        finally:
            self._you_hold = False
        self.last_start = {'ctw': None, 'player': 'you', 'recording': bool(recording),     # restart: the screen again
                           'steam': self.last_start['steam']}
        g = self._game()
        try:
            first, _setup = ctw.wait_modal(g, ('ConquestSetupWin', 'TopMenu'), timeout, alive=g.alive)
        except RuntimeError as e:
            first, why = None, str(e)
        if not g.alive():
            first, head = None, 'Conquer the World: the game closed before the campaign screen'
        elif first == 'ConquestSetupWin':
            head = 'Conquer the World: handed over at the campaign screen'
        elif first == 'TopMenu':
            head = 'Conquer the World: handed over at the main menu (the campaign screen did not open)'
        else:
            head = 'Conquer the World: handed over where the game is (the campaign screen did not open: %s)' % why
        if first:
            self._ctw_clear_start_marker()
        # a game that has closed gets its timeline and summary too: the Recorder ends at once (_you_begin)
        self._you_begin(head + ' (recording is not forced in Conquer the World battles: the game never records them)')
        return {'ctw': None, 'handed_over': first, 'lines': [head] + lines}

    def _ctw_agent(self, nation='Americans', timeout=60, steam=True, recording=True):
        """Close any running game and start a new Conquer the World campaign of The Entire World as `nation`
        (default Americans; Random lets the game draw one), up to the strategic map. The engine does most of
        it: the game starts with the menu loop's next game set to Conquer the World (no main menu), and the
        nation list and the nation's introduction are answered in the game (rpc ctwskip). Two clicks
        remain, on the setup screen: The Entire World and New Campaign. Autostart cannot start a campaign
        (GameInfo::load_from_config only starts a match or the unit-balance run), and the -automation switch is
        left off: it turns a battle's end-of-game window into Quit."""
        import ctw
        tribe, nation = ctw.nation_tribe(nation)
        lines = []
        lines += self._stop_before_start()
        t0 = time.time()
        self._you_setup_text = 'a new Conquer the World campaign as %s (The Entire World)' % nation
        self._ctw_starting = nation     # status says "starting:" while op_start runs (its own last_start has no ctw)
        try:
            lines += self.op_start(autostart=False, size=ctw.CTW_SIZE, next_game=ctw.GAME_TYPE_CTW, steam=steam,
                                   recording=recording)['lines']
            self.last_start = {'ctw': nation, 'player': 'agent', 'recording': bool(recording),  # restart: a new one
                               'steam': self.last_start['steam']}
        finally:
            self._you_setup_text = None
            self._ctw_starting = None
        g = self._game()
        g.job('wait', {'menu': True}, int(timeout * 1000))

        def click(xy, then, wait=timeout, tries=3):
            # observed: a click in the first moments after a screen opens is not taken (the main menu showed
            # the button lit but stayed open), so a missed click is repeated
            for n in range(tries):
                self.op_click(xy[0], xy[1])
                try:
                    return ctw.wait_modal(g, then, 8 if n < tries - 1 else wait, alive=g.alive)
                except RuntimeError:
                    if n == tries - 1 or not g.alive():
                        raise

        first, setup = ctw.wait_modal(g, ('ConquestSetupWin', 'TopMenu'), timeout, alive=g.alive)
        self._ctw_clear_start_marker()
        if first == 'TopMenu':      # the main menu came up after all: click through it
            time.sleep(ctw.MENU_SETTLE_S)
            _, setup = click(ctw.MAIN_MENU_CTW, ('ConquestSetupWin',))
        g.rpc.ctwskip({'nationSelect': g.sym.addr('ConquestSetupWin::exec_nation_select'), 'tribe': tribe,
                       'introExec': g.sym.addr('ConquestIntroWin::exec')})
        time.sleep(ctw.SCREEN_SETTLE_S)
        for _ in range(3):
            self.op_click(*ctw.WORLD_TILE)
            time.sleep(0.4)
            got = ctw.read_i32(g, setup + ctw.SETUP_MAP)
            if got == ctw.WORLD_INDEX:
                break
        else:
            raise RuntimeError('clicked "The Entire World", but the setup window has campaign %d selected' % got)
        # one click: the nation list and the introduction answer themselves, and a repeat would land on the map
        click(ctw.NEW_CAMPAIGN, ('ConquestWin',), wait=max(timeout, 120), tries=1)
        s = None
        end = time.time() + 20
        while time.time() < end and not s:
            s = ctw.summary(g)
            if not s:
                time.sleep(0.25)
        if not s:
            raise RuntimeError('the strategic map is open, but the campaign state could not be read')
        names = ctw.nation_names()
        me = s['player_tribe']
        playing = names[me] if 0 <= me < len(names) and names[me] else 'tribe %d' % me
        if tribe >= 0 and me != tribe:
            raise RuntimeError('asked for %s, but the campaign started as %s' % (nation, playing))
        lines.insert(0, 'new Conquer the World campaign as %s%s: on the strategic map after %.1f s%s' % (
            playing, ' (Random)' if tribe < 0 else '', time.time() - t0,
            '' if first == 'ConquestSetupWin' else ' (through the main menu)'))
        lines += ctw.summary_lines(s)
        return {'ctw': s, 'nation': playing, 'lines': lines}

    # -- New Battle: the setup screen's settings, from the viewer --------------------------------------
    def op_battle_options(self):
        """What the viewer's New Battle window offers: the game's own option lists and nations, and the
        settings autostart.ini holds now as the starting point."""
        import battle
        cat = battle.catalog()
        return dict(cat, lines=['%d setup options, %d nations, %d players by default' % (
            len(cat['lists']), len(cat['nations']) - 1, len(cat['players']))])

    @_ends_sweep
    @_lifecycle
    def op_battle(self, setup, player='agent', recording=True, steam=True):
        """Close any running game and start a new match with the setup from the viewer's New Battle window
        (battle.overrides checks every value against the game's lists), unpaused, with -automation, the agent
        on the window's Agent options (setup['agent']; default Hybrid, Matrix Vision on). player 'you': the person's
        own match (You play): no -automation, never unpaused, the Agent options do not apply."""
        import battle
        return self._battle(setup, battle.catalog(), 'new battle: ', player=player, recording=recording, steam=steam)

    def _battle(self, setup, cat, head, quick=None, player='agent', recording=True, steam=True):
        """A match from a New Battle setup (op_battle, op_quick_match): checked against the game's lists, started
        through op_start, and kept with the last start so that Restart replays it. head: the reply's first words."""
        import battle
        import copy
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        you = player == 'you'
        sets, summary = battle.overrides(setup, cat)
        lines = []
        lines += self._stop_before_start()
        before = self.last_start
        self._you_setup_text = head + summary['text']          # the session's setup line, whoever plays
        try:
            if you:
                out = self.op_start(autostart=True, set=sets, solo=summary['solo'], player='you',
                                    recording=recording, steam=steam)
            else:
                out = self.op_start(autostart=True, set=sets, switches=['-automation'], unpause=True,
                                    solo=summary['solo'], agent=summary['agent'], steam=steam, recording=recording)
        finally:
            self._you_setup_text = None
            if self.last_start is not None and self.last_start is not before:     # this start's own record
                self.last_start['setup'] = copy.deepcopy(setup)        # restart replays it (op_restart)
                if quick:
                    self.last_start['quick'] = quick
                self.last_start['you_setup'] = head + summary['text']
        out['lines'] = [head + summary['text']] + lines + out['lines']
        out['battle'] = summary
        return out

    @_ends_sweep
    @_lifecycle
    def op_quick_match(self, seed=None, player='agent', recording=True, steam=True):
        """Close any running game and start a Random Quick Match: 2 to 8 players on random nations, fixed teams,
        a random map, size and rules (battle.quick_match), the agent on Hybrid, Matrix Vision on. seed: the roll
        (the same roll gives the same match); without one a new roll. Restart replays the same roll."""
        import battle
        import random
        roll = battle.parse_roll(seed)
        cat = battle.catalog()
        setup = battle.quick_match(cat, random.Random(roll))
        quick = battle.quick_summary(roll, setup)
        out = self._battle(setup, cat, 'Random Quick Match, roll %d: ' % roll, quick=quick, player=player,
                           recording=recording, steam=steam)
        out['quick'] = quick
        return out

    # -- Start the Game (Main Menu) ------------------------------------------------------------------
    @_ends_sweep
    @_lifecycle
    def op_menu(self, player='agent', recording=True, steam=True):
        """Close any running game and start the game at its main menu (steam: SteamAPI_Init runs). For the agent: headless,
        on Play-by-LMH, the Play switch locked there until a battle starts (play_locked), then free for the person
        to flip; Sight as for any single-player start. player 'you': the person's own game from the main menu on
        (You play)."""
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        lines = []
        lines += self._stop_before_start()
        self._you_setup_text = 'the game at its main menu (Start the Game (Main Menu))'
        try:
            out = self.op_start(autostart=False, player=player, recording=recording, main_menu=True, steam=steam)
        finally:
            self._you_setup_text = None
        if player == 'agent':
            self.play_mode, self.menu_start = 'lmh', True
        out['lines'] = ['the game at its main menu%s' % (' (You play)' if player == 'you' else
                                                         '; Play-by-LMH until a battle starts')] + lines + out['lines']
        return out
