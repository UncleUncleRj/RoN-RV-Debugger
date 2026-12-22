"""Starting, attaching, stopping, restarting and restoring the game, the daemon's shutdown and window placement."""
import os
import threading
import time

import winproc
from battle import AGENT_NAME, TEAM_KEY, agent_options, agent_text, team_pins
from common import MARKER
from daemonutil import _ends_sweep, _lifecycle
from rules import trace_spec
from settings import Backup

# autostart.ini's 27 option keys, in the order of their index bytes at GameInfo+0x18 (Atlas devtools.html)
AUTOSTART_KEYS = ('gamestyles', 'mapstyles', 'mapsizes', 'numberofplayers', 'maxobservers', 'gamespeeds', 'gamerules',
                  'difficulties', 'startingtowns', 'startingresources', 'defenderresources', 'techcosts',
                  'revealmaps', 'poplimits', 'rushrules', 'cannontimes', 'startingtechs', 'defendertechs',
                  'endingtechs', 'eliminations', 'victories', 'wonderwins', 'scores', 'popwins', 'timelimits',
                  'chairs', 'econwins')
STORED_PLUS = {'endingtechs': 1}             # "the last age, stored plus one" (Atlas devtools.html)
PLAYER_BYTES, PLAYER_TRIBE = 0x8C, 0x32      # GameInfo::player[] records (rise.pdb Player)
PLAYER_TEAM = 0x34                            # Player::team: 0-3 teams 1-4, 8 none (rise.pdb TeamIndex)

PLAYERS = ('agent', 'you')                   # who plays a start (docs/you-play.md)


class StartOps:
    """Daemon mixin: start, attach, stop, restart and restore the game, the daemon's shutdown and the game window."""
    # -- lifecycle ------------------------------------------------------------------------------
    @_ends_sweep
    @_lifecycle
    def op_start(self, autostart=False, set=None, switches=None, steam=True, loud=False, logs=False,
                 reveal=False, deadline=30, trace=None, n=20, unpause=False, loads=False, headless=True, draw=True,
                 activation='pointer', size='1920x1080', solo=False, next_game=None, online=False, agent=None,
                 player='agent', recording=True, main_menu=False):
        """agent: the start's Agent options {'play', 'sight'} (battle.agent_options); without them a single-player
        start is on Hybrid with Matrix Vision on and an online one on Hybrid with it off. Restart passes the switches
        as they are at Restart (op_restart).
        player 'you' (You play, docs/you-play.md): the person plays in the game's own window with their own settings
        and input, never unpaused, no agent name, Sight on Engine; the agent only reads and talks (handle), and a
        Recorder logs the game into the run folder (recording: the game's own recording too). main_menu: a Main
        Menu start (op_menu)."""
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        you = player == 'you'
        if you and online:
            raise ValueError('You play is for single-player starts: an online start is the agent\'s')
        if you and agent is not None:
            raise ValueError('Agent options do not apply when the person plays (You play)')
        if online:
            # online play starts at the main menu, headless and drawing, and joins through the game's own lobby
            bad = ['--' + w for w, on in (('autostart', autostart), ('solo', solo), ('set', set), ('reveal', reveal),
                                          ('trace', trace), ('unpause', unpause), ('visible', not headless),
                                          ('no-draw', not draw), ('loud', loud), ('next-game', next_game is not None))
                   if on]
            if agent is not None:       # not a flag: the New battle window's setting (battle.agent_options)
                bad.append('Agent options (a New battle window setting; an online start is on Hybrid with '
                           'Matrix Vision off, and the user switches in the viewer)')
            if bad:
                raise ValueError('online mode cannot be combined with %s: it starts at the main menu, headless '
                                 'and drawing, and joins a game through the game\'s own lobby' % ', '.join(bad))
            steam = True                        # the online service signs in with Steam
        if self.game and self.game.needs_stop():
            raise RuntimeError('a game is still running or not cleaned up (pid %d); "stop" it first' % self.game.pid)
        self.online = bool(online)
        agent = agent_options({'agent': agent}) if agent is not None else None     # a wrong one fails here
        self.play_mode, self.sight = ('hybrid', 'insight') if self.online else ('hybrid', 'engine')
        if agent:               # set as the start's own: no "switched" message, the reply names them
            self.play_mode, self.sight = agent['play'], agent['sight']
        self._mp_match = False
        # who plays: set before the game exists, so the agent's gate is on from the first instruction
        self._you_end()                         # an earlier session's Recorder, if it was not finished yet
        with self._you_lock:
            self.recorder = None
            self._book = None
            self._you_buffer = []
        self.player, self.recording = player, bool(recording)
        self.menu_start, self._menu_battle = bool(main_menu), False
        if you:
            unpause = False                     # the person's "Start Game Paused" stays theirs
            switches = [w for w in (switches or []) if w != '-automation']
        elif main_menu:
            self.play_mode = 'lmh'              # locked on LMH at the menus (play_locked)
        autostart = autostart or solo           # solo is a match: restart must see it as one
        self.last_start = {'autostart': autostart, 'set': list(set or []), 'switches': list(switches or []),
                           'steam': steam, 'loud': loud, 'logs': logs, 'reveal': reveal, 'deadline': deadline,
                           'trace': list(trace or []), 'n': n, 'unpause': unpause, 'loads': loads,
                           'headless': headless, 'draw': draw, 'activation': activation, 'size': size,
                           'solo': solo, 'online': self.online, 'agent': agent, 'player': player,
                           'recording': bool(recording)}
        if main_menu:
            self.last_start['menu'] = True
        early = []
        self.traced = {}
        for fn in trace or []:
            va, sig = self._resolve_fn(fn)
            spec, params = trace_spec(sig, self.types())
            spec.update({'n': int(n), 'ms': 0, 'ret': False})
            self._inside_fn(va, spec)
            if self._hook_kind(va) == 'object' and spec.get('conv') == 'thiscall':
                spec['owner'] = True            # results on In sight attributes each call to its object
            self.hook_seq += 1
            hid = 'h%d' % self.hook_seq
            early.append((hid, va, spec))
            self.traced[hid] = (fn, va, sig, params)
        overrides = {}
        for kv in set or []:
            if '=' not in kv:
                raise ValueError('--set wants key=value, got %r' % kv)
            k, v = kv.split('=', 1)
            overrides[k.strip()] = v.strip()
        # PLAYERn_TEAM: not an autostart key (the game has none); the agent writes these teams as the match
        # starts (battle.team_overrides, hooks/battle-teams.js)
        import battle
        teams, overrides = battle.team_overrides(overrides)
        # a map style or size the game does not list would start on another map with no error: refuse it here,
        # and put a plain name ('Great Lakes') in the game's own spelling
        overrides = battle.check_map_options(overrides)
        if teams and not autostart:
            raise ValueError('PLAYERn_TEAM needs an autostart match: a game started at its menus gets its teams '
                             'from its own setup screen')
        if solo:
            # a match with no opponent: the player count is stored counted from 0 (Atlas devtools.html#autostart);
            # observed: one player plays on with no victory screen
            given = {k.lower(): k for k in overrides}
            if 'numberofplayers' in given and overrides[given['numberofplayers']] != '0':
                raise ValueError('solo wants numberofplayers=0, but --set gave %s' % overrides[given['numberofplayers']])
            overrides.setdefault(given.get('numberofplayers', 'numberofplayers'), '0')
        if autostart and not you and not any(k.upper() == 'PLAYER0_NAME' for k in overrides):
            overrides['PLAYER0_NAME'] = AGENT_NAME        # the agent's player; --set PLAYER0_NAME=... overrides
        self.game = self.new_game()
        s = self.game.start(autostart_on=autostart, overrides=overrides, switches=switches, steam=steam,
                            loud=loud, logs=logs, reveal=reveal, deadline=deadline, early_hooks=early, loads=loads,
                            headless=headless, draw=draw, activation=activation, size=size, next_game=next_game,
                            teams=teams, player=player, recording=bool(recording))
        self.actions.bind(self.game.run)
        info = getattr(self.game, 'info', None)
        if isinstance(info, dict):
            info['online'] = self.online                      # run.json
            if hasattr(self.game, '_save_info'):
                self.game._save_info()
        att = s.get('attempts') or []
        early = att[-1]['early'] if att else {}
        run = os.path.basename(s.get('run') or '')
        lines = ['started pid %s, run %s, %d attempt(s): %s' % (s.get('pid'), run, len(att),
                                                               ', '.join(a['outcome'] for a in att)),
                 'steam %s, bcrypt warm-up %s, quiet hooks %s' % (
                     'kept out' if early.get('steamHooked') else ('on' if s.get('steam') else 'NOT stubbed'),
                     early.get('warmed'), early.get('quiet'))]
        hd = getattr(self.game, 'headless', None) or {}
        if hd.get('on'):
            dr = self.game.info.get('drawing') or {}
            if not hd.get('draw'):
                state = 'not drawing (--no-draw)'
            elif dr.get('ok'):
                state = 'drawing (%s%s)' % (dr.get('activation'),
                                            ', after falling back from pointer' if dr.get('fell_back') else '')
            else:
                state = 'NOT drawing: %s' % (dr.get('fallback_error') or 'no frames after both methods')
            lines.append('headless: cloaked, off the taskbar; ' + state)
        else:
            lines.append('visible window (--visible or --loud)')
        for hid, (fn, va, _sig, _p) in self.traced.items():
            lines.append('tracing %s from the first instruction as %s ("results" reads it)' % (fn, hid))
        if teams:
            name = {5: 'random', 8: 'none'}
            lines.append('teams written as the match starts (Game::init_rules_and_teams): %s; `log --grep teams` '
                         'shows what the game made of them' % ', '.join(
                             'player %d %s' % (n + 1, name.get(b, 'team %d' % (b + 1))) for n, b in sorted(teams.items())))
        if self.online:
            lines.append('online mode, Hybrid with Matrix Vision off: Steam on; at the menus and in the lobby every command '
                         'works; in a match orders first, the mouse and keys when no order can do it (the user can switch modes in the '
                         'viewer). Join only a game the user names; after an order in a match each input waits '
                         'two turns (at most 2.5 s) before it reports')
        if agent:
            lines.append('the agent on %s (the start\'s Agent options)' % agent_text(agent))
        if main_menu and not you:
            lines.append('a Main Menu start: Play-by-LMH, locked until a battle starts (then the person may flip it)')
        if you:
            lines.append('You play: the person plays this game in its own window; the agent only reads and talks. '
                         'Logs in %s%s' % (run, ', the game\'s recording in its recording folder' if recording else
                                           ' (Recording off)'))
        # every start is a debug session (docs/debug-sessions.md): its Recorder, whoever plays
        if not self._you_hold:              # op_ctw for You starts its Recorder once the campaign screen is up (or not)
            text, self._you_setup_text = self._you_setup_text, None
            self._you_begin(text or self._you_default_setup(autostart, overrides))
        if unpause:
            try:
                lines += self.op_unpause(timeout=deadline * 6)['lines']
            except Exception as e:      # the game is started either way; say so instead of failing the start
                lines.append('unpause failed: %s. The game is running; "stop" ends it.' % e)
        return {'game': s, 'lines': lines}

    def op_unpause(self, timeout=180):
        """Wait for a solo match to be playing; if it is paused (the profile's "Start Game Paused" or
        rise2.ini StartPaused), unpause it with the console's "go" (observed: "pause" only pauses, "go"
        unpauses; "go" also turns reveal off and closes the console window)."""
        g = self._game()
        g.job('wait', {'playing': True}, int(timeout * 1000))
        st = g.rpc.status()
        if not st['paused']:
            return {'lines': ['match playing, not paused (frame %d)' % st['frame']]}
        self.op_console('go')
        f0 = st['frame']
        end = time.time() + 10
        while time.time() < end:
            time.sleep(0.5)
            st = g.rpc.status()
            if not st['paused'] and st['frame'] > f0:
                return {'lines': ['unpaused: frame %d -> %d' % (f0, st['frame'])]}
        raise RuntimeError('sent "go" but the match is still paused (frame %d)' % st['frame'])

    @_lifecycle
    def op_attach(self, pid=None):
        """Attach to a running game (pid, else the first riseofnations.exe found) instead of starting one."""
        if self.game and self.game.needs_stop():
            raise RuntimeError('a game is still running or attached (pid %d); "stop" it first' % self.game.pid)
        self.game = self.new_game()
        s = self.game.attach(pid)
        self.actions.bind(self.game.run)
        return {'game': s, 'lines': ['attached to pid %d, run %s' % (s['pid'], s['run'])]}

    @_ends_sweep
    @_lifecycle
    def op_stop(self):
        """Stop the game, end the session's Recorder and restore the settings the start changed."""
        if not self.game:
            self._you_end('stopped')
            return {'lines': ['no game']}
        out = self.game.stop()          # Game.finalize -> on_end: the session's Recorder finishes (_you_game_ended)
        self._you_end(self._you_how('stop'))
        lines = ['stopped; run %s' % out.get('run')]
        if out.get('restored') is not None:
            lines.append('restored: ' + (', '.join(out['restored']) or 'nothing'))
        uf = out.get('user_folder')
        if uf:
            lines.append('game wrote in the user folder: %d added, %d changed, %d removed' % (
                len(uf['added']), len(uf['changed']), len(uf['removed'])))
        return dict(out, lines=lines)

    # -- restart: the same match again ----------------------------------------------------------
    def _match_recipe(self, g):
        """The running match as autostart overrides: every setup option and each player's nation as the
        game resolved them (a Random nation becomes the one it drew), named from the [OPTIONS] lists the
        game wrote into autostart.ini. Plus a fingerprint (map seed, nations) to compare after a restart."""
        from common import USER_DIR
        from settings import get_ini
        from paths import evaluate, read_number
        ap = USER_DIR / 'autostart.ini'
        data = ap.read_bytes() if ap.exists() else b''
        lists = {}
        for k in AUTOSTART_KEYS + ('PLAYER#_TRIBE',):
            v = get_ini(data, 'OPTIONS', k)
            if v:
                lists[k] = [x.strip() for x in v.split(',')]
        ctx = g.ctx()
        info = evaluate(ctx, 'game.info')
        opt = g.read(info.addr + 0x18, len(AUTOSTART_KEYS))
        sets = {}
        for i, k in enumerate(AUTOSTART_KEYS):
            names = lists.get(k)
            at = opt[i] - STORED_PLUS.get(k, 0)
            if names and 0 <= at < len(names) and names[at]:
                sets[k] = names[at]
        players = opt[AUTOSTART_KEYS.index('numberofplayers')] + 1
        tribes = []
        for n in range(min(players, 8)):
            t = g.read(info.addr + 0x38 + n * PLAYER_BYTES + PLAYER_TRIBE, 1)[0]
            tribes.append(t)
            names = lists.get('PLAYER#_TRIBE')
            if names and t < len(names) and names[t]:
                sets['PLAYER%d_TRIBE' % n] = names[t]
        teams = self._teams_of(g, info.addr, players)
        if any(TEAM_KEY.match(kv.split('=', 1)[0].strip()) for kv in (self.last_start or {}).get('set') or []):
            # a start with teams: each team as the match dealt it (a Random one stays the team it drew)
            sets.update(team_pins(teams))
        try:
            seed = read_number(ctx, 'world.seed')
        except Exception:
            seed = None
        return sets, {'map_seed': seed, 'tribes': tribes, 'options': list(opt), 'teams': teams}

    @staticmethod
    def _teams_of(g, info_addr, players):
        """Each player's team byte in the running match (Player::team: 0-3, 8 none)."""
        return [g.read(info_addr + 0x38 + n * PLAYER_BYTES + PLAYER_TEAM, 1)[0] for n in range(min(players, 8))]

    def _fingerprint(self, g):
        """The running match's map seed, nations, option bytes and teams, to compare after a restart."""
        from paths import evaluate, read_number
        ctx = g.ctx()
        info = evaluate(ctx, 'game.info')
        opt = g.read(info.addr + 0x18, len(AUTOSTART_KEYS))
        players = opt[AUTOSTART_KEYS.index('numberofplayers')] + 1
        tribes = [g.read(info.addr + 0x38 + n * PLAYER_BYTES + PLAYER_TRIBE, 1)[0] for n in range(min(players, 8))]
        return {'map_seed': read_number(ctx, 'world.seed'), 'tribes': tribes, 'options': list(opt),
                'teams': self._teams_of(g, info.addr, players)}

    @_ends_sweep
    @_lifecycle
    def op_restart(self):
        """Stop the game and start the same match again: the last start's arguments, with every setup
        option and nation pinned to what the running match resolved, so a Random nation stays the same."""
        if not self.last_start:
            raise RuntimeError('nothing to restart: this daemon has not started a game yet')
        # the session's summary says how it ended (_stop_before_start): Restart, whichever start runs again below
        self._tl.restart_how = 'Restart pressed' if self.source == 'viewer' else 'restarted'
        try:
            return self._restart()
        finally:
            self._tl.restart_how = None

    def _restart(self):
        """op_restart's work: the last start again (a campaign, a battle, the main menu or a plain start), who plays
        and the switches kept."""
        # the switches stay as they are at Restart (the person may have flipped them on purpose), not the start's
        # defaults or the battle's Agent options; an online start keeps its own rules
        player = self.last_start.get('player', 'agent')     # who plays stays as it was (You play)
        recording = self.last_start.get('recording', True)
        steam = self.last_start.get('steam', True)         # Steam as the start had it (the online start's own: on)
        you = player == 'you'
        keep = None if (self.last_start.get('online') or you) else {'play': self.play_mode, 'sight': self.sight}
        kept = ('the switches kept as they were at Restart: %s' % agent_text(keep)) if keep else None
        if 'ctw' in self.last_start:
            try:
                out = self.op_ctw(nation=self.last_start['ctw'] or 'Americans', player=player, recording=recording,
                                  steam=steam)
            finally:
                if keep:            # a campaign's start sets the defaults: put the switches back, without a message
                    self.play_mode, self.sight = keep['play'], keep['sight']
            out['lines'].insert(0, 'restart of a Conquer the World run: %s' % (
                'the game opens at the campaign screen again, the person\'s' if you else 'a new campaign from the start'))
            if kept:
                out['lines'].insert(1, kept)
            return out
        if self.last_start.get('menu'):            # a Main Menu start: the main menu again (locked LMH for the agent)
            out = self.op_menu(player=player, recording=recording, steam=steam)
            out['lines'].insert(0, 'restart of a Main Menu start: the game opens at its main menu again')
            return out
        args = dict(self.last_start)
        if keep:
            args['agent'] = keep        # op_start sets them as the start's own: no "switched" message
        extras = {k: args.pop(k) for k in ('setup', 'quick', 'you_setup') if k in args}   # a battle's setup and roll
        if extras.get('you_setup'):
            self._you_setup_text = extras['you_setup']     # the Recorder's setup line, as at the first start
        lines = []
        before = None
        g = self.game
        if args.get('autostart') and g and g.rpc and g.alive():
            try:
                st = g.rpc.status()
                if st.get('playing'):
                    pinned, before = self._match_recipe(g)
                    given = [kv for kv in args.get('set') or [] if kv.split('=', 1)[0].strip() not in pinned]
                    args['set'] = given + ['%s=%s' % kv for kv in pinned.items()]
                else:
                    lines.append('the game was not in a match yet: starting it again with the same settings')
            except Exception as e:
                lines.append('could not read the running match (%s): starting with the same settings' % e)
        elif not args.get('autostart'):
            lines.append('the last start had no autostart: the game starts again at its menus')
        lines += self._stop_before_start()
        try:
            out = self.op_start(**args)
        finally:
            if self.last_start is not None and extras:
                self.last_start.update(extras)
        started_on = 'the agent on %s (the start\'s Agent options)' % agent_text(keep) if keep else None
        lines += [kept if ln == started_on else ln for ln in out['lines']]
        if before:
            try:
                g2 = self.game
                g2.job('wait', {'playing': True}, 120000)
                after = self._fingerprint(g2)
                same = after == before
                diff = [k for i, k in enumerate(AUTOSTART_KEYS) if before['options'][i] != after['options'][i]]
                lines.insert(0, 'restarted; same match: %s (map seed %s -> %s, nations %s -> %s%s)' % (
                    'yes' if same else 'NO', before['map_seed'], after['map_seed'], before['tribes'], after['tribes'],
                    ', options differ: ' + ', '.join(diff) if diff else ', all 27 setup options equal'))
                out['same_match'] = same
            except Exception as e:
                lines.append('could not compare the new match with the old one: %s' % e)
        return dict(out, lines=lines)

    def _stop_before_start(self):
        """A new start closes the running game first; the session's summary says a new game replaced it (Restart:
        op_restart's restart_how). The coexistence check runs first: when it refuses, the running game goes on."""
        if not (self.game and self.game.needs_stop()):
            return []
        from game import coexistence_guard            # game imports frida: loaded when a game runs
        coexistence_guard(own=self.game.pid)
        self._tl.you_how = getattr(self._tl, 'restart_how', None) or (
            'Start new game pressed' if self.source == 'viewer' else 'a new game was started')
        try:
            return self.op_stop()['lines']
        finally:
            self._tl.you_how = None

    @_lifecycle
    def op_restore(self, kill=False):
        """Restore the settings a game that ended without its stop left changed (the restore marker); kill: end that
        game first if it still runs."""
        if self.game and self.game.owned and self.game.needs_stop():
            raise RuntimeError('this daemon\'s game is not stopped yet; "stop" restores its settings')
        lines = []
        info = Backup.marker_info(MARKER)
        pid = (info or {}).get('pid')
        if kill and pid and winproc.game_running(pid):
            winproc.kill(pid)
            winproc.wait_exit(pid, 10)
            lines.append('ended the game left by run %s (pid %d)' % (info.get('run'), pid))
        done = Backup.recover(MARKER, is_running=winproc.game_running)
        lines.append('restored: ' + (', '.join(done) if done else 'nothing to restore'))
        return {'restored': done, 'lines': lines}

    @_lifecycle
    def op_shutdown(self, quick=False):
        """Stop the game this daemon runs, then end the daemon (the reply goes out first). quick: Windows is ending the
        session and allows only seconds, so a started game is end-tasked at once (no recording close, no 8 s wait for
        its window) and its settings put back."""
        self.exiting = True
        out = {'lines': ['daemon exiting']}
        try:
            if self.game and self.game.needs_stop():
                r = self.game.stop('session end' if quick else 'daemon shutdown', quick=bool(quick))
                out['lines'].insert(0, 'stopped the game; run %s' % r.get('run'))
        finally:
            self._you_end(self._you_how('daemon shutdown'))      # the session's summary even if the stop failed
        threading.Thread(target=self._exit_soon, daemon=True).start()
        return out

    def _exit_soon(self):
        """End the server a moment after shutdown, so its reply is sent."""
        time.sleep(0.3)
        if self.server:
            self.server.shutdown()

    def op_window(self, action):
        """Place the game's window: front (takes focus), back, min or restore (winproc.place)."""
        g = self._game()
        w = winproc.main_window(g.pid)
        if not w:
            raise RuntimeError('the game has no visible window')
        ok = winproc.place(w[0], action)
        if action == 'front':
            g.altered.append('window brought to the front')
        return {'ok': ok, 'lines': ['window %s: %s' % (action, 'done' if ok else 'refused by Windows')]}
