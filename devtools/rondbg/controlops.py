"""The person's controls in the window: pause and speed, the start/End/Restart buttons, the RoN: Revived switch."""
import threading
import time

import gametext
import revived
from battle import agent_text
from startops import PLAYERS

BUTTON_NAMES = {'end': 'End game', 'restart': 'Restart game', 'ctw': 'Start a New CtW Game',
                'battle': 'Start a New Battle', 'quick': 'Random Quick Match', 'menu': 'Start the Game (Main Menu)',
                'revived': 'Apply & Restart'}
REVIVED_ACTIONS = ('write', 'restart')       # the RoN: Revived switch (docs/revived-switch.md)


def you_start_text(what, run, recording):
    """The agent's message as the person's own game starts: what started, hands off, and where the run is recorded or
    logged."""
    text = ('The person started %s and is playing it themselves (You play). Hands off: do not act in the game; read '
            'only if they ask. ' % what)
    if recording:
        return text + 'Recording to %s.' % run
    return text + 'Logs to %s (the game\'s own recording is off).' % run


class ControlOps:
    """Daemon mixin: the person's controls in the window (pause and speed, the start, End and Restart buttons, the
    RoN: Revived switch)."""
    # -- the viewer's play controls: pause / resume and the game speed ----------------------------------
    def viewer_control(self, action):
        """The play/pause and speed buttons on the viewer's picture: a solo match only (multiplayer and
        online games keep their own pace). Pause and resume are the console's "pause" and "go"; the speed is
        the game's own Game Speed Slower / Faster keys (- and =), so the game keeps its limits (Very Slow to
        Fast). Every change is told to the agent, with the rule that goes with it: keep the speed the person set,
        and leave their pause alone unless they have said nothing for a long time."""
        if action not in ('pause', 'resume', 'toggle', 'slower', 'faster'):
            raise ValueError('unknown play control %r' % action)
        if self.online:
            raise RuntimeError('refused in online mode: pause and speed belong to the game\'s own lobby rules')
        if self.busy:
            raise RuntimeError('still busy with %s' % self.busy)
        g = self._game()
        st = g.rpc.status()
        if st.get('mp'):
            raise RuntimeError('refused in multiplayer: every player\'s game must keep the same pace')
        if not st.get('playing'):
            raise RuntimeError('no match is playing')
        if action == 'toggle':
            action = 'resume' if st.get('paused') else 'pause'
        if action in ('pause', 'resume'):
            rep = self.handle({'op': action, 'args': {'_source': 'viewer'}})
            if rep.get('ok'):
                self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': action, 'text': (
                    'Pressed Pause: the user paused the match. Leave it paused until they resume it; resume it '
                    'yourself only after a long time with no word from them.'
                    if action == 'pause' else
                    'Pressed Play: the user resumed the match. Play on.')}})
            if not rep.get('ok'):
                raise RuntimeError(rep.get('error') or 'failed')
            st = g.rpc.status()
        else:
            before = st.get('speed')
            rep = self.handle({'op': 'key', 'args': {'_source': 'viewer',
                                                     'command': 'SLOWER' if action == 'slower' else 'FASTER'}})
            if not rep.get('ok'):
                raise RuntimeError(rep.get('error') or 'failed')
            # the key is a command the game runs on its next frame: wait a moment for the new speed
            end = time.time() + 0.8
            st = g.rpc.status()
            while st.get('speed') == before and not st.get('paused') and time.time() < end:
                time.sleep(0.05)
                st = g.rpc.status()
            now = st.get('speed')
            names = ('Very Slow', 'Slow', 'Normal', 'Fast')
            where = ('to %s' % names[now] if isinstance(now, int) and 0 <= now < len(names) and now != before else
                     'one step %s' % ('faster' if action == 'faster' else 'slower'))
            self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'speed', 'text': (
                'Pressed %s: the user set the game speed %s. Keep the speed they set: do not change it.' % (
                    'Faster' if action == 'faster' else 'Slower', where))}})
        return {'done': action, 'paused': bool(st.get('paused')), 'speed': st.get('speed')}

    def viewer_button(self, which, nation=None, setup=None, player='agent', recording=True, steam=True,
                      game_lines=True):
        """End game / Restart game / a new CtW campaign / a new battle / a Random Quick Match / Start the Game (Main
        Menu) from the viewer: done at once (the agent may be busy), and told to the agent as a message. The work
        runs in the background; the viewer follows it through status. player: who plays the start ('agent', or 'you':
        the person plays it themselves, You play; recording: the game's own recording of it; steam: the window's Start
        with Steam, for every start but Restart, which keeps the start's; game_lines: Show errors in the game, for this
        start and the ones after it until the window says otherwise)."""
        if which not in ('end', 'restart', 'ctw', 'battle', 'quick', 'menu'):
            raise ValueError('unknown button %r' % which)
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        recording, steam = bool(recording), bool(steam)
        if which in ('restart', 'ctw', 'battle', 'quick', 'menu') and self.online:
            raise RuntimeError('refused in online mode: %s (End game still works)' % BUTTON_NAMES[which])
        if self.busy:
            raise RuntimeError('still busy with %s' % self.busy)
        if which == 'end' and not (self.game and self.game.needs_stop()):
            raise RuntimeError('no game is running')
        if which == 'restart' and not self.last_start:
            raise RuntimeError('nothing to restart: this daemon has not started a game yet')
        you = player == 'you'
        if which == 'restart':              # a restart keeps who played (op_restart)
            you = (self.last_start or {}).get('player') == 'you'
        if which == 'ctw' and not you:
            import ctw
            _tribe, nation = ctw.nation_tribe(nation or 'Americans')     # a wrong name fails here, at once
        summary = None
        if which == 'battle':
            import battle
            _sets, summary = battle.overrides(setup, battle.catalog())  # a wrong setting fails here, at once
        roll = None
        if which == 'quick':                # rolled here, so the agent's message names the match
            import battle
            import random
            roll = battle.new_roll()
            cat = battle.catalog()
            _sets, summary = battle.overrides(battle.quick_match(cat, random.Random(roll)), cat)
        if which != 'end':
            self.game_lines = bool(game_lines)
        self.busy = which

        def say(kind, text):
            self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': kind, 'text': text}})

        def told_you(rep, what):
            # the person's own game: the agent hears of it once it runs, with its run folder (not when it closed
            # during the start: the Recorder's summary says so)
            if rep.get('ok') and self.game and self.game.needs_stop():
                run = self.game.run if self.game and self.game.run else '?'
                say('you', you_start_text(what, run, recording))

        def work():
            try:
                if which == 'end':
                    run = self.game.run.name if self.game and self.game.run else '?'
                    say('end', 'Pressed End game: the game is stopped and closed (run %s). Do not start another '
                               'unless asked.' % run)
                    rep = self.handle({'op': 'stop', 'args': {'_source': 'viewer'}})
                elif which == 'ctw' and you:
                    rep = self.handle({'op': 'ctw', 'args': {'_source': 'viewer', 'player': 'you',
                                                             'recording': recording, 'steam': steam}})
                    told_you(rep, 'Conquer the World (the game opens at the campaign screen)')
                elif which == 'ctw':
                    say('ctw', 'Pressed Start a New CtW Game: a new Conquer the World campaign as %s is starting '
                               '(any running game is closed). Wait for it (rvdbg status, then state), then play the '
                               'campaign.' % ('a random nation' if nation == 'Random' else 'the ' + nation))  # app mode
                    rep = self.handle({'op': 'ctw', 'args': {'_source': 'viewer', 'nation': nation,
                                                             'recording': recording, 'steam': steam}})
                elif which == 'battle' and you:
                    rep = self.handle({'op': 'battle', 'args': {'_source': 'viewer', 'setup': setup, 'player': 'you',
                                                                'recording': recording, 'steam': steam}})
                    told_you(rep, 'a new battle (%s)' % summary['text'])
                elif which == 'battle':
                    say('battle', 'Pressed Start a New Battle: a new match is starting (any running game is closed): '
                                  '%s. Wait for it (rvdbg status, then state), then play the match.'
                                  % summary['text'])     # app mode
                    rep = self.handle({'op': 'battle', 'args': {'_source': 'viewer', 'setup': setup,
                                                                'recording': recording, 'steam': steam}})
                elif which == 'quick' and you:
                    rep = self.handle({'op': 'quick_match', 'args': {'_source': 'viewer', 'seed': roll,
                                                                     'player': 'you', 'recording': recording,
                                                                     'steam': steam}})
                    told_you(rep, 'a Random Quick Match (roll %d: %s)' % (roll, summary['text']))
                elif which == 'quick':
                    say('quick', 'Pressed Random Quick Match: a new random match is starting (any running game is '
                                 'closed), roll %d: %s. Wait for it (rvdbg status, then state), then play the match.'
                                 % (roll, summary['text']))  # app mode
                    rep = self.handle({'op': 'quick_match', 'args': {'_source': 'viewer', 'seed': roll,
                                                                     'recording': recording, 'steam': steam}})
                elif which == 'menu' and you:
                    rep = self.handle({'op': 'menu', 'args': {'_source': 'viewer', 'player': 'you',
                                                              'recording': recording, 'steam': steam}})
                    told_you(rep, 'the game at its main menu')
                elif which == 'menu':
                    say('menu', 'Pressed Start the Game (Main Menu): any running game is closed and the game starts '
                                'at the main menu; Play-by-LMH until a battle starts. Wait for it (rvdbg status), then '
                                'play the menus by look, mouse and hotkeys.')
                    rep = self.handle({'op': 'menu', 'args': {'_source': 'viewer', 'recording': recording,
                                                              'steam': steam}})
                elif you:
                    rep = self.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
                    told_you(rep, 'the same game again (Restart game)')
                else:
                    say('restart', 'Pressed Restart game: the same match is starting again from the beginning, on %s '
                                   '(the switches as they are now). Wait for it (rvdbg status), then carry on from '
                                   'the start.' % agent_text({'play': self.play_mode, 'sight': self.sight}))
                    # app mode: the message names the switches the restart keeps
                    rep = self.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
                if not rep.get('ok'):
                    say(which, '%s failed: %s' % (BUTTON_NAMES[which], rep.get('error')))
            finally:
                self.busy = None

        threading.Thread(target=work, name='viewer-' + which, daemon=True).start()
        return {'started': which}

    # -- the RoN: Revived switch (revived.py; docs/revived-switch.md) ----------------------------------------------
    def _multiplayer(self, st):
        """A multiplayer game or lobby: the agent's online start, or a game status gamekind calls online or LAN."""
        if self.online:
            return True
        if not st:
            return False
        import gamekind
        try:
            return (gamekind.describe(st, online=False) or {}).get('where') not in (None, 'single')
        except Exception:
            return bool(st.get('mp'))

    def revived_status(self, st=None, mods_info=None):
        """The window's switch: revived.state (the setting the next start uses) plus loaded (RON Revived among the
        running game's plugins; None without a game), pending (a running game that loaded otherwise), multiplayer
        (Apply & Restart says the goodbye first) and the goodbye's default text."""
        import common
        out = dict(revived.state(common.GAME))
        loaded = None
        if st is not None and mods_info is not None:
            import gamefind
            want = gamefind.REVIVED.lower()
            loaded = any(str(p.get('name') or '').lower() == want for p in mods_info.get('plugins') or ())
        out['loaded'] = loaded
        out['pending'] = bool(loaded is not None and out.get('on') is not None and out['on'] != loaded)
        out['multiplayer'] = self._multiplayer(st)
        out['goodbye'] = revived.GOODBYE
        return out

    def set_revived(self, on, action, goodbye=None):
        """The person's RoN: Revived switch (the window's route; the agent has no tool for it). action 'write': no game,
        or Apply & Wait: load-order.txt now, the running game left as it is. 'restart': Apply & Restart: the file now,
        then in the background, in a multiplayer game or lobby, the goodbye said to all players and a short wait,
        then the restart (op_restart, or the main menu when this daemon started nothing). The agent is told."""
        if action not in REVIVED_ACTIONS:
            raise ValueError('action must be one of %s' % ', '.join(REVIVED_ACTIONS))
        on = bool(on)
        running = bool(self.game and self.game.needs_stop())
        if action == 'restart' and not running:
            raise ValueError('no game is running: Apply writes the setting for the next start')
        if self.busy:
            raise RuntimeError('still busy with %s' % self.busy)
        import common
        word = 'on' if on else 'off'

        def say(text):
            self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'revived', 'text': text}})
        if action == 'write':
            got = revived.set_on(common.GAME, on)
            say('The person turned RoN: Revived %s for the next start (plugins\\load-order.txt).%s' % (
                word, ' The running game is unchanged until it restarts.' if running else ''))
            return dict(got, action=action)
        self.busy = 'revived'
        try:
            got = revived.set_on(common.GAME, on)
            g = self.game
            st = None
            try:
                st = g.rpc.status() if g and g.rpc else None
            except Exception:
                st = None
            lines = revived.goodbye_lines(goodbye) if self._multiplayer(st) else []
        except Exception:
            self.busy = None
            raise
        say('Pressed Apply & Restart: RoN: Revived is turned %s and the game restarts%s. Wait for it (rvdbg status), '
            'then carry on.' % (word, ', after a goodbye in the chat' if lines else ''))

        def work():
            try:
                if lines:
                    problem = self._say_goodbye(g, st, lines)
                    if problem:
                        say('Apply & Restart: ' + problem)
                    time.sleep(revived.GOODBYE_GAP_S)
                if self.last_start:
                    rep = self.handle({'op': 'restart', 'args': {'_source': 'viewer'}})
                else:
                    rep = self.handle({'op': 'menu', 'args': {'_source': 'viewer', 'player': self.player}})
                if not rep.get('ok'):
                    say('Apply & Restart: %s' % rep.get('error'))
            except Exception as e:  # pragma: no cover - reported, not raised
                say('Apply & Restart: %s' % e)
            finally:
                self.busy = None

        threading.Thread(target=work, name='viewer-revived', daemon=True).start()
        return dict(got, action=action, started='revived')

    def _say_goodbye(self, g, st, lines):
        """The goodbye's lines to all players: in a match by the game's chat command (a flood refusal retried each
        second for up to revived.GOODBYE_RETRY_S), in the setup room by its chat line (op_chat); anywhere else
        nothing is typed, as the letters would be the menus' hotkeys. -> what went wrong, or None."""
        if st and st.get('playing'):
            for line in lines:
                text, to = gametext.chat_check(line, 'all')
                if text[0] in gametext.CHAT_PREFIXES:
                    text = ' ' + text               # as op_chat: else the game reads a mode or command character
                end = time.time() + revived.GOODBYE_RETRY_S
                while True:
                    try:
                        t0 = time.time()
                        said = self._chat_command(g, text, to)
                        break
                    except Exception as e:
                        if 'flood check' not in str(e) or time.time() >= end:
                            return 'the goodbye was not sent (%s); the game restarts all the same' % e
                        time.sleep(1.0)
                try:                                # in the action log, as op_chat's lines
                    self._record('chat_send', {'text': text.strip(), 'to': to, 'how': 'command'},
                                 {'lines': [said]}, t0, self._frame_now())
                except Exception:
                    pass
            return None
        import ctw
        try:
            room = ctw.modal_window(g)[0] == 'SetupWin'
        except Exception:
            room = False
        if not room:
            return 'no goodbye: the game is not in the game\'s setup room or a match, where the chat is'
        for line in lines:
            rep = self.handle({'op': 'chat', 'args': {'_source': 'viewer', 'text': line, 'to': 'all'}})
            if not rep.get('ok'):
                return 'the goodbye was not sent (%s); the game restarts all the same' % rep.get('error')
        return None
