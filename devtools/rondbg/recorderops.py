"""The session's Recorder: its start, feed, tick and end, the after-battle report, marks and errors on screen."""
import queue
import threading
import time

import gametext
from daemonutil import _log

YOU_TICK_S = 1.0                             # the Recorder's tick (ring sample, log tails, status, freeze check)
AFTER_READ_S = 3.0                           # every player's score for the after-battle report (aftermatch.py)
YOU_FEED_JOIN_S = 5.0                        # at the end: how long the Recorder's feed may take to empty


class RecorderOps:
    """Daemon mixin: the session's Recorder (every start, whoever plays), the after-battle report, marks and errors on
    screen."""
    # -- the after-battle report (aftermatch.py, docs/aftermatch.md) --------------------------------------------------
    def _after_args(self, g):
        """The Recorder's after-battle report arguments for game g: the setup's options, whether it runs with
        -automation (then it quits at a match's end and the window shows our end screen), the Wonder test for its
        key moments, and the receiver."""
        info = getattr(g, 'info', None) or {}
        argv = [str(a).lower() for a in info.get('argv') or ()]
        return {'rules': dict(info.get('overrides') or {}), 'automation': '-automation' in argv,
                'wonder': self._wonder_test(g), 'on_after': self._after_done}

    def _wonder_test(self, g):
        """name -> True for a Wonder of the data files game g reads (gamedata.py), read once, on the first ask."""
        names = []

        def wonder(name):
            import gamedata
            if not names:
                try:
                    import mods
                    from pathlib import Path
                    from common import GAME
                    stems = [Path(p['file']).stem for p in mods.describe(GAME, g.mod_paths()).get('plugins') or ()]
                    names.append({gamedata.key(e.name) for e in gamedata.cached(GAME, stems).wonders()})
                except Exception:
                    names.append(set())
            return gamedata.key(name) in names[0]
        return wonder

    def _after_done(self, report):
        """A match's after-battle report (the Recorder's): kept for /api/aftermatch and sent to the window, which
        shows it as the end screen after an automation match."""
        self.last_after = report
        try:
            self.hub.publish({'type': 'aftermatch', 't': round(time.time(), 3), **report})
        except Exception as e:
            _log('aftermatch: not sent: %s: %s' % (type(e).__name__, e))

    # -- the session's Recorder, every start whoever plays (youplay.py; docs/debug-sessions.md) -----------
    def op_mark(self, via=None, severe=False):
        """Mark this moment of the recorded game, whoever plays it (the mark key, the You card's Mark now, or the
        agent): a screenshot with the frames before it and a "marked" line in the timeline (not limited by the
        throttle, only by the cap). via 'key': the app's mark key (believed from the person's own sources only).
        severe: the severe mark (the severe mark key, Severe mark in the window, or the agent's tool when the person
        asks): an incident folder of its own, always new, with its dump and the agent's message
        (docs/debug-sessions.md "Severe problems")."""
        rec = self.recorder
        if rec is None or rec.card().get('ended'):
            raise RuntimeError('no game is being recorded')
        if self.source in ('viewer', 'host'):
            source = 'key' if via == 'key' or self.source == 'host' else 'button'
        else:
            source = 'agent'
        severe = bool(severe)
        got = rec.mark(source, severe=True) if severe else rec.mark(source)
        lines = ['%s (%s)' % ('severe mark' if severe else 'marked',
                              {'key': 'the %smark key' % ('severe ' if severe else ''),
                               'button': 'Severe mark' if severe else 'Mark now'}.get(source, 'by the agent'))]
        if isinstance(got, str) and got:
            lines.append(got)
        elif isinstance(got, dict) and got.get('lines'):
            lines += list(got['lines'])
        return {'mark': source, 'severe': severe, 'lines': lines}

    def _on_you(self, g, ev):
        """Game.on_you: a message of game g for the session's Recorder (every start, whoever plays); kept until the
        Recorder exists (the start, the Conquer the World wait)."""
        with self._you_lock:
            if g is not self.game:
                return
            feed = self._you_feed
            if feed is None:
                if self.recorder is None and len(self._you_buffer) < 5000:
                    self._you_buffer.append(ev)
                return
            feed.put(ev)        # never rec.on_event here: this runs on Frida's message thread (_you_feed_loop)

    def _you_how(self, why):
        """How the session's game ended, in the words of its summary, from Game.finalize's why."""
        how = getattr(self._tl, 'you_how', None)
        if how:
            return how
        why = str(why or '')
        if why == 'stop':
            return {'viewer': 'End pressed', 'host': 'stopped by the app'}.get(self.source, 'stopped')
        if why == 'daemon shutdown':
            return 'the debugger closed'
        if why.startswith('game exited'):
            return 'the game closed'
        if why.startswith('start error'):
            return 'the start failed'
        return why or 'ended'

    def _you_game_ended(self, g, why):
        """Game.on_end (Game.finalize, once per game): the session's game has ended, whichever way (End, the game
        closed or crashed, the engine shutting down): its Recorder finishes."""
        if g is self.game:
            self._you_end(self._you_how(why))

    def _you_begin(self, setup_text):
        """Start the session's Recorder (after every start, whoever plays: docs/debug-sessions.md), hand it what the
        game sent meanwhile, and tick it once a second. The engine runs on without it when youplay.py is missing or
        the Recorder fails."""
        g = self.game
        if g is None or not g.run:
            return None
        try:
            import commands
            import youplay
        except ImportError as e:
            _log('you: no Recorder (%s); the game runs unrecorded' % e)
            return None
        from pathlib import Path
        from common import GAME, USER_DIR
        run = Path(g.run)
        with self._you_lock:
            book = self._session_book(run)      # a crash while loading may have opened an incident in it already
        try:
            import allyask
            self.ally_asks = allyask.Book(*allyask.settings(GAME))     # before the Recorder's tail can feed it
        except Exception as e:
            self.ally_asks = None
            _log('ally requests: not read: %s: %s' % (type(e).__name__, e))
        try:
            # the plugins' logs (RON Revived's, the loader's), RON Revived's crash folder and the game's gamelog.txt
            # (AllowLogs is on for every start; game.py copies it to game-logs\ at the end): read only. A severe
            # problem's incident gets match.txt and installed.txt from our readers, then _on_severe (the dump, the
            # agent) on the Recorder's worker thread.
            rec = youplay.Recorder(run, clock=time.time, shots=_YouShots(self), say=self._you_say,
                                   decoder=commands.Decoder(), type_name=self._you_type_name(g),
                                   plugin_logs=youplay.default_plugin_logs(GAME), crash_dir=youplay.crash_dir(GAME),
                                   status_line=self._you_status_line, func_name=youplay.func_namer(self.sym),
                                   recording=bool(self.recording), background=True, player=self.player,
                                   on_severe=self._on_severe, post_line=self._post_line, match_text=self.match_text,
                                   installed_text=self.installed_text, game_log=USER_DIR / 'Logs' / 'gamelog.txt',
                                   book=book, plugin_line=self._plugin_line, after_tick=self._ally_tick,
                                   **self._after_args(g))
            self._line_gate = youplay.LineGate(time.time)     # the session's own throttle
            rec.start(setup_text)
        except Exception as e:
            _log('you: the Recorder did not start: %s: %s' % (type(e).__name__, e))
            return None
        self._write_installed(run)
        with self._you_lock:
            if g is not self.game:          # the game went while the Recorder was made
                return None
            self.recorder = rec
            feed = queue.Queue()
            for ev in self._you_buffer:     # what the game sent before the Recorder existed, first and in order
                feed.put(ev)
            self._you_buffer = []
            feeder = threading.Thread(target=self._you_feed_loop, args=(rec, feed), name='you-feed', daemon=True)
            self._you_feed, self._you_feeder = feed, feeder
        # a crash before this (opened under _you_lock while recorder was None): its timeline line; from here on a
        # crash goes through the Recorder
        try:
            rec.adopt_early()
        except Exception as e:
            _log('you: early incidents not named: %s: %s' % (type(e).__name__, e))
        feeder.start()
        stop = threading.Event()
        self._you_tick_stop = stop
        threading.Thread(target=self._you_tick_loop, args=(rec, stop), name='you-tick', daemon=True).start()
        if not g.needs_stop():              # the game ended before the Recorder was there
            self._you_end(self._you_how((g.info.get('end') or {}).get('why') if isinstance(g.info, dict) else None))
        return rec

    def _you_feed_loop(self, rec, feed):
        """The game's messages for the Recorder, on a thread of their own. Game calls on_you on Frida's message
        thread, and that thread also delivers every RPC reply: an RPC made there (the command decoder reads type names
        from game memory) waits forever, and with it every other call of the engine; a game that then closed was never
        noticed and the person's settings stayed changed. None ends the loop."""
        while True:
            ev = feed.get()
            if ev is None:
                return
            try:
                rec.on_event(ev)
            except Exception as e:
                _log('you: a message was not recorded: %s: %s' % (type(e).__name__, e))

    def _you_tick_loop(self, rec, stop):
        """The Recorder's tick, every YOU_TICK_S until stop is set: your player's events, rec.tick, the after-battle
        scores and the held game line; a failed step is logged and the tick goes on."""
        while not stop.wait(YOU_TICK_S):
            try:
                self._you_events(rec)
            except Exception as e:      # the game closing under the drain: the tick goes on
                _log('you: events failed: %s: %s' % (type(e).__name__, e))
            try:
                rec.tick()
            except Exception as e:      # one failed tick (a game closing under it) never ends the recording
                _log('you: tick failed: %s: %s' % (type(e).__name__, e))
            try:
                self._after_read(rec)
            except Exception as e:      # the game closing under the read: the report keeps what it has
                _log('you: score read failed: %s: %s' % (type(e).__name__, e))
            try:
                self._line_flush()      # a line the throttle held back, once its gap has passed
            except Exception as e:
                _log('you: game line failed: %s: %s' % (type(e).__name__, e))

    def _after_read(self, rec):
        """Every player's row (the Players strip's) for the after-battle report, every AFTER_READ_S while a match
        plays; the viewer need not be open."""
        now = time.monotonic()
        if (not getattr(rec, 'match', False) or not hasattr(rec, 'after_players')
                or now - self._after_read_t < AFTER_READ_S):
            return
        self._after_read_t = now
        g = self.game
        if not (g and g.rpc and g.alive()):
            return
        st = g.status()
        if st.get('playing'):
            rec.after_players(self.players(g, shared=bool(st.get('mp') or self.online)), st.get('frame'))

    def _you_end(self, how='ended'):
        """Finish the session's Recorder (once; Recorder.finish is idempotent) and stop its tick."""
        with self._you_lock:
            rec, stop = self.recorder, self._you_tick_stop
            feed, feeder = self._you_feed, self._you_feeder
            self._you_tick_stop = None
            self._you_feed = self._you_feeder = None
        if stop is not None:
            stop.set()
        if feed is not None:
            feed.put(None)                  # the messages already sent reach the timeline before it ends
            if feeder is not None and feeder is not threading.current_thread():
                feeder.join(YOU_FEED_JOIN_S)
        if rec is None:
            return None
        try:
            out = rec.finish(how)
            g = self.game
            if g is not None and isinstance(getattr(g, 'info', None), dict):
                g.info.update(rec.run_info())   # run.json: who played, Recording, how it ended (kept by later saves)
            return out
        except Exception as e:
            _log('you: the Recorder did not finish: %s: %s' % (type(e).__name__, e))
            return None
        finally:
            self._you_want = None           # the capture goes back to what the viewer wants (viewerops.py)
            try:
                r = self.frames(need=False)
                if r:
                    self._capture_want(r)
            except Exception:
                pass

    # -- errors on screen (docs/debug-sessions.md "Errors on screen") ---------------------------------------------
    def _post_line(self, text):
        """The Recorder's post_line (on its worker thread): a problem's line for the game's message log, through the
        session's LineGate (the same text once per 30 s, a line per 2 s, the rest folded), then rpc dbgline,
        which queues it for the next Game::loop. Nothing when Show errors in the game is off."""
        gate = self._line_gate
        if not self.game_lines or gate is None:
            return None
        line = gate.offer(text)
        return self._send_line(line) if line else None

    def _line_flush(self):
        """Each second: what the LineGate still holds, once it may show."""
        gate = self._line_gate
        if not self.game_lines or gate is None:
            return None
        line = gate.flush()
        return self._send_line(line) if line else None

    def _send_line(self, line):
        """rpc dbgline (hooks/errors-on-screen.js): the one game call the multiplayer debug mode keeps (it only queues;
        the game thread adds the line at its next Game::loop)."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        if rpc is None:
            return None
        cfg = gametext.line_config(getattr(g, 'sym', None) or self.sym)
        return self._plan_call('dbgline', lambda: rpc.dbgline(line, cfg))

    def _you_say(self, text):
        """The Recorder's line for the agent (the game ended, where the logs are)."""
        self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'you', 'text': text}})

    def _you_type_name(self, g):
        """The Recorder's type names for game g: type_name that never raises ('type N' when it cannot read one)."""
        def type_name(i):
            try:
                return self.type_name(g, i) or 'type %d' % i
            except Exception:
                return 'type %d' % i
        return type_name

    @staticmethod
    def _you_default_setup(autostart, overrides):
        """The Recorder's setup line for a start that named none (every start, whoever plays)."""
        if not autostart:
            return 'the game at its main menu'
        shown = ', '.join('%s=%s' % kv for kv in sorted((overrides or {}).items()))
        return 'a match (autostart%s)' % (': ' + shown if shown else '')


class _YouShots:
    """The Recorder's ShotSource (youplay.py) over the capture DLL's shared memory (framebuf.FrameReader): the ring
    of small JPEGs (want / latest) and the full-size shot of the next drawn frame (png). The daemon keeps the ring's
    rate and quality while the Recorder runs, whatever the viewer asks (ViewerOps._capture_want)."""
    def __init__(self, d):
        self.d = d

    def want(self, on, rate=4, quality=60):
        self.d._you_want = (int(rate), int(quality)) if on else None
        r = self.d.frames(need=False)
        if r:
            self.d._capture_want(r)

    def latest(self, after=None):
        r = self.d.frames(need=False)
        if r is None or not r.ready():
            return None
        return r.latest(0, after=after)

    def png(self, timeout_s, jpeg=0):
        r = self.d.frames(need=False)
        if r is None:
            raise RuntimeError('no game: no screenshot')
        return r.request_png(timeout_s, jpeg=jpeg)
