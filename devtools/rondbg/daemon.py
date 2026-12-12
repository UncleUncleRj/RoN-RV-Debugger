"""rondbg daemon: holds the game session, answers JSON-line requests on 127.0.0.1.

Run by rondbg.py (detached), or by the RoN-RV-Debugger host. One daemon at a time (the mutex
Local\\rvdbg-daemon); the port file <state>\\port.json names it.
It exits after IDLE_S seconds without a request, stopping a game it started and restoring settings.

App mode (the host runs it): the host owns its lifetime, so there is no idle exit. Each start makes a token
for the port file, and a TCP request without it is refused. At start it puts back the settings a killed
program left (the restore marker of a game that has ended).
"""
import hmac
import json
import os
import queue
import re
import secrets
import socketserver
import struct
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agentuse  # noqa: E402  app mode: the agent session's model and tokens
import appmode  # noqa: E402  app mode
import winproc  # noqa: E402
from battle import TEAM_KEY, agent_options, agent_text, team_pins  # noqa: E402
from common import IMAGE_BASE, MAP, MARKER, PDB, PORT_FILE, TMP, VERSION  # noqa: E402  app mode: VERSION
from paths import PathError, evaluate, format_value  # noqa: E402
from boardops import BoardOps  # noqa: E402
from playcheckops import PlayCheckOps  # noqa: E402
from campaign import CampaignOps  # noqa: E402
from play import PlayOps  # noqa: E402
import events  # noqa: E402
import gametext  # noqa: E402
import revived  # noqa: E402
import rpclink  # noqa: E402  the game's link: does it answer?
import slot  # noqa: E402  app mode: the engine slot
import sight  # noqa: E402
from rules import (COMBINATIONS, FILTER_BUILT, HAND_OPS, LIMITS_BUILT, PLAY_LOCK_REASON, PLAY_MODES,  # noqa: E402
                   SIGHT_MODES, SIGHT_TOGGLE, by_hand, console_allowed, debug_call_refusal, decode_arg, map_rule,
                   mode_rule, refusal, trace_spec, you_refusal)
from settings import Backup  # noqa: E402
from symbols import Symbols  # noqa: E402
from talk import Inbox, message_lines, reminder_lines  # noqa: E402

IDLE_S = 3600
AGENT_SOURCES = ('cli', 'mcp')
# autostart.ini's 27 option keys, in the order of their index bytes at GameInfo+0x18 (Atlas devtools.html)
AUTOSTART_KEYS = ('gamestyles', 'mapstyles', 'mapsizes', 'numberofplayers', 'maxobservers', 'gamespeeds', 'gamerules',
                  'difficulties', 'startingtowns', 'startingresources', 'defenderresources', 'techcosts',
                  'revealmaps', 'poplimits', 'rushrules', 'cannontimes', 'startingtechs', 'defendertechs',
                  'endingtechs', 'eliminations', 'victories', 'wonderwins', 'scores', 'popwins', 'timelimits',
                  'chairs', 'econwins')
STORED_PLUS = {'endingtechs': 1}             # "the last age, stored plus one" (Atlas devtools.html)
AGENT_NAME = 'Agent Smith'                   # player 1's name in a match rondbg starts (user, 2026-11-29)
PLAYER_BYTES, PLAYER_TRIBE = 0x8C, 0x32      # GameInfo::player[] records (rise.pdb Player)
PLAYER_TEAM = 0x34                            # Player::team: 0-3 teams 1-4, 8 none (rise.pdb TeamIndex)
VIEWER_FILE = TMP / 'viewer.json'
BUTTON_NAMES = {'end': 'End game', 'restart': 'Restart game', 'ctw': 'Start a New CtW Game',
                'battle': 'Start a New Battle', 'quick': 'Random Quick Match', 'menu': 'Start the Game (Main Menu)',
                'revived': 'Apply & Restart'}
REVIVED_ACTIONS = ('write', 'restart')       # the RoN: Revived switch (docs/revived-switch.md)
PLAYERS = ('agent', 'you')                   # who plays a start (docs/you-play.md)
YOU_TICK_S = 1.0                             # the Recorder's tick (ring sample, log tails, status, freeze check)
AFTER_READ_S = 3.0                           # every player's score for the after-battle report (aftermatch.py)
YOU_FEED_JOIN_S = 5.0                        # at the end: how long the Recorder's feed may take to empty
YOU_EVENTS_KEEP = 2000                       # raw events the You tick drained, kept for the agent's `events`
_EVENT_LINE = re.compile(r'frame (\d+)(?: \([^)]*\))?  (.*)$', re.S)   # events.format's line, its frame apart
# an incident's small dump (docs/debug-sessions.md "The memory dump"): the game's threads() answer and the status
# line, each at most DUMP_RPC_S (else the threads are read from outside); a crash's faulting thread is released after
# CRASH_REPLY_S whatever happened
DUMP_RPC_S = 2.0
CRASH_REPLY_S = 10.0
DUMP_FRAMES = 48
TIMELINE_TAIL = 20
SEVERE_TEXT = 300            # the problem's text in the agent's SEVERE PROBLEM line, at most (the folder must fit)


def you_start_text(what, run, recording):
    """The agent's line as the person's own game starts (docs/archive/plans/2026-12-07-you-play.md Task 2)."""
    text = ('The person started %s and is playing it themselves (You play). Hands off: do not act in the game; read '
            'only if they ask. ' % what)
    if recording:
        return text + 'Recording to %s.' % run
    return text + 'Logs to %s (the game\'s own recording is off).' % run


GAME_GONE = ('the game closed or restarted during this call (the person may have started a new game, restarted or '
             'ended this one): call status, then go on')
_GONE_CLASSES = ('InvalidOperationError', 'ProcessNotFoundError', 'TransportError')
_GONE_WORDS = ('script has been destroyed', 'script is destroyed', 'session is gone', 'process not found')


def game_gone(e):
    """A Frida error that only says the game process went away under the call (its script destroyed, the session
    detached): one plain line instead of a Python trace."""
    text = str(e).lower()
    return type(e).__name__ in _GONE_CLASSES and any(w in text for w in _GONE_WORDS) or \
        'script has been destroyed' in text


def _log(line):
    """A line for daemon.log (the daemon's stderr)."""
    print(line, file=sys.stderr, flush=True)


def _lifecycle(fn):
    """start, attach, stop, restore and shutdown run one at a time (requests arrive on several threads)."""
    def wrapper(self, *a, **k):
        with self.life:
            return fn(self, *a, **k)
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


class Daemon(PlayOps, CampaignOps, BoardOps, PlayCheckOps):
    def __init__(self, sym=None, types=None, game_factory=None):
        if appmode.APP:
            self._recover_settings()    # app mode: first, so that nothing else failing at this start stops it
        self._play_init()
        self.sym = sym or Symbols.load(MAP)
        self._types = types
        self._types_ready = threading.Event()
        if types is not None:
            self._types_ready.set()
        else:
            threading.Thread(target=self._load_types, daemon=True).start()
        self._game_factory = game_factory
        self.life = threading.RLock()
        self.game = None
        self.last = time.time()
        self.hook_seq = 0
        self.traced = {}
        self.server = None
        self.exiting = False  # set by shutdown and the idle exit: no request is served after it
        self.inbox = Inbox(self.hub)
        self.notices = gametext.Notices()   # the game's lines for the player (gametext.py), with every agent reply
        self._gt_rpc = None                 # the agent whose Game text hooks are on
        self._gt_sent = []                  # (time, text) of the agent's own setup-room lines: their echo is dropped
        self.last_start = None      # the arguments of the last start, for restart
        self._ctw_starting = None   # the nation while _ctw_agent's op_start runs (status's starting: line), else None
        self.busy = None            # 'end' / 'restart' while a viewer button's work runs
        self.online = False         # online mode (start --online), until the next start says otherwise
        self.play_mode = 'hybrid'   # 'wire', 'hybrid' or 'lmh' (rules.PLAY_MODES); each start sets its default
        self.sight = 'engine'       # Matrix Vision: 'engine' on, 'insight' off (rules.SIGHT_MODES); each start sets its default
        self._mp_match = False      # the multiplayer match now playing has had its move to In sight
        self._modes_lock = threading.Lock()
        self._companions = None     # the companion DLLs' maps for dumps (_companion_maps), loaded at the first dump
        self._companions_lock = threading.Lock()
        # You play (docs/you-play.md): who plays the game the last start started, whether the game is recorded
        # (every start, docs/debug-sessions.md), whether it was a Main Menu start (the agent's Play switch is locked
        # on LMH at the menus), and the session's Recorder (youplay.Recorder, every start whoever plays; kept after
        # the end for the window's You card, which shows only a You game's)
        self.player = 'agent'       # 'agent' or 'you'
        self.recording = True
        self.menu_start = False
        self.recorder = None
        self.last_after = None      # the last match's after-battle report (aftermatch.py), for /api/aftermatch
        self._after_read_t = 0.0
        self.ally_asks = None       # RON Revived's ally requests (allyask.Book), the session's: made with its Recorder
        # new requests from the log's tail (under the Recorder's lock: no game reads there), posted with their facts by
        # _ally_tick; the mod's request panel on screen (allypanel.Watch), read there too
        self._ally_pending = []
        self._ally_lock = threading.Lock()
        self._ally_watch = None
        self._ally_unknown = None   # [since, told]: the panel up with no request read from the log
        self._book = None           # the session's incident.Book, made at the first need (_session_book): a crash
                                    # before the Recorder exists opens its incident there, and the Recorder takes it
        # errors on screen (docs/debug-sessions.md "Errors on screen"): the window's Show errors in the game, as the
        # last start from the window sent it; the session's LineGate (youplay.py) throttles what reaches the game
        self.game_lines = True
        self._line_gate = None
        self._menu_battle = False   # a Main Menu start's battle is running (the Play switch unlocked)
        self._you_lock = threading.RLock()
        self._you_buffer = []       # the game's messages before the Recorder exists (the start, the CtW wait)
        self._you_hold = False      # op_ctw starts the Recorder itself, once the campaign screen is up or not
        self._you_setup_text = None
        self._you_tick_stop = None  # threading.Event of the Recorder's 1 s tick thread
        self._you_feed = None       # queue.Queue: the game's messages for the Recorder (_you_feed_loop)
        self._you_feeder = None     # its thread
        self._ev = None             # the agent's event hooks as last set (_events_sync)
        self._ev_lock = threading.Lock()
        self._ev_drain_lock = threading.Lock()  # one drain of the event ring at a time (`events`, the You tick)
        self._ev_pending = []       # raw events the You tick drained, waiting for the agent's `events`
        self._ev_pending_dropped = 0
        self._ev_pending_rpc = None  # the game process they came from
        self.token = secrets.token_hex(16)      # app mode: TCP requests must carry it (the port file has it)
        # app mode: the agent's Claude Code session (its hooks name the transcript): model and tokens for the window,
        # counted from the program's start
        self.agent_use = agentuse.Meter(appmode.STATE / 'agent-session.json', since=appmode.PROGRAM_STARTED)

    def _recover_settings(self):     # app mode
        """A program killed, or an engine that crashed, while a game ran leaves the restore marker, and the game
        may run on: hidden, on the test settings, out of reach of End and of Restart engine. The marker in
        <state> is always this program's own, so this start ends that game (when its pid is still a running
        riseofnations.exe: a reused pid is never touched) and puts the person's settings back. A game it cannot
        end keeps the marker; the next start of a game or of the program tries again. -> the files restored."""
        info = Backup.marker_info(MARKER)
        if not info:
            return []
        run = pid = None
        try:                        # whatever the marker holds, the engine starts
            run, pid = info.get('run'), info.get('pid')
            if type(pid) is int and pid > 0 and winproc.game_running(pid):
                winproc.kill(pid)
                if not winproc.wait_exit(pid, 10):
                    _log('settings: could not end the game run %s left running (pid %d); its settings are '
                         'restored once it has ended' % (run, pid))
                    return []
                _log('settings: ended the game run %s left running (pid %d)' % (run, pid))
            done = Backup.recover(MARKER, is_running=winproc.game_running)
        except Exception as e:
            _log('settings: could not restore what run %s left: %s: %s' % (run, type(e).__name__, e))
            return []
        _log('settings: restored what run %s left: %s' % (run, ', '.join(done) or 'nothing'))
        return done

    def should_idle_exit(self, now):
        """True once IDLE_S seconds passed without a request. Never in app mode: the host owns the lifetime."""
        if appmode.APP:     # app mode
            return False
        return now - self.last > IDLE_S

    def token_ok(self, token):      # app mode
        """True when a request's token is this start's (a constant-time compare)."""
        return hmac.compare_digest(str(token or '').encode('utf-8', 'replace'), self.token.encode('ascii'))

    def _load_types(self):
        from pdbtypes import PdbTypes
        self._types = PdbTypes.load(PDB)
        self._types_ready.set()

    def types(self):
        if not self._types_ready.wait(120):
            raise RuntimeError('rise.pdb is still loading')
        return self._types

    def new_game(self):
        if self._game_factory:
            g = self._game_factory(self)
        else:
            from game import Game
            g = Game(self.sym, self.types)
        g.hub = self.hub
        g.on_gametext = self._on_gametext
        g.on_you = lambda ev, g=g: self._on_you(g, ev)      # You play: the game's messages for the Recorder
        g.on_end = lambda why, g=g: self._you_game_ended(g, why)
        g.on_crash = lambda ev, g=g: self._on_crash_filter(ev, g)   # a crash before the game dies: dumped
        g.on_link = lambda rep, g=g: self._on_link(g, rep)          # the game stopped answering, or answers again
        return g

    # -- dispatch -------------------------------------------------------------------------------
    def handle(self, req):
        self.last = time.time()
        rid = req.get('id')
        op = (req.get('op') or '').replace('-', '_')
        fn = getattr(self, 'op_' + op, None)
        if fn is None:
            return {'id': rid, 'ok': False, 'error': 'unknown op %r' % req.get('op')}
        if self.exiting:
            # a request that reached a daemon on its way out (a "start" right after "shutdown")
            # would start a game that the exit then stops
            return {'id': rid, 'ok': False, 'error': 'the daemon is exiting; run the command again'}
        args = dict(req.get('args') or {})
        mode = 'run'
        self._tl.recheck = None                          # (op, args): a long op re-reads the switches (_limit_now)
        self._tl.by_hand = None                          # Hybrid: the mouse or keys during a match (rules.by_hand)
        self._tl.playing = False                         # mode_of: a match plays, or the CtW map is up
        self._tl.on_map = False                          # mode_of: the Conquer the World map is up (no battle)
        # Hybrid's reason for using the mouse or keys (why=): taken off before the op runs, kept in the action log
        hand_why = args.pop('why', None) if op.replace('-', '_') in HAND_OPS + ('modal',) else None
        trusted = args.get('_source') in ('viewer', 'host') or (args.get('_source') == 'hook' and op == 'agent_event')
        if not trusted and self.you_playing() and \
                os.environ.get('RVDBG_YOU_DEV', '').strip() != '1':
            # You play: the person plays this game; the agent only reads and talks (rules.YOU_ALLOWED). The person's
            # own buttons and the app itself are not the agent (Claude Code's hook only for agent_event). The agent's
            # own routes cannot claim them: the MCP adapter overwrites _source with 'mcp', the CLI sends none but
            # the hook's. RVDBG_YOU_DEV=1: the builder's live checks only (docs/developers.md)
            why = you_refusal(op, args)
            if why:
                return {'id': rid, 'ok': False, 'error': why}
        if args.get('_source') not in ('viewer', 'hook'):     # app mode: 'hook'
            # the switches limit the agent; the user's own viewer buttons (pause, speed, start) are not the agent,
            # nor is Claude Code's hook telling the window what the agent does
            mode = self.mode_of(op, args)
            # 'filtered' and 'limited' ops without a built filter or limits fail closed: on In sight nothing is let
            # through that has not been made to keep to what the player could see (FILTER_BUILT: sight.py filters
            # them; LIMITS_BUILT: sightlimits.py limits them, the op checks what goes in and comes out)
            unbuilt = (mode == 'filtered' and op not in FILTER_BUILT) or (mode == 'limited' and op not in LIMITS_BUILT)
            if mode == 'refused' or unbuilt:
                return {'id': rid, 'ok': False, 'error': refusal(op, self.play_mode, self.sight, mode, args,
                                                                 on_map=self._tl.on_map)}
            self._tl.recheck = (op, args)
            if by_hand(op, args, self.play_mode, self._tl.playing):
                self._tl.by_hand = str(hand_why).strip() if hand_why not in (None, '') else 'no reason given'
        self._tl.mode = mode                             # 'run' / 'filtered' / 'limited', for the op to read
        self.source = args.pop('_source', 'cli')        # 'mcp' from the MCP adapter; kept for the action log
        self._tl.quiet = False                           # set by an op whose failure is not an action
        t0 = time.time()
        try:
            data = fn(**args)
            rep = {'id': rid, 'ok': True, 'data': data}
        except (PathError, KeyError, RuntimeError, ValueError, MemoryError, TypeError) as e:
            msg = e.args[0] if isinstance(e, KeyError) and e.args else str(e)
            rep = {'id': rid, 'ok': False, 'error': str(msg)}
        except Exception as e:  # pragma: no cover - reported, not raised
            if game_gone(e):
                rep = {'id': rid, 'ok': False, 'error': GAME_GONE}
            else:
                rep = {'id': rid, 'ok': False, 'error': '%s: %s' % (type(e).__name__, e),
                       'trace': traceback.format_exc(limit=4)}
        try:
            self.after_op(op, args, rep.get('data'), rep.get('error'), t0)
        except Exception:
            pass
        try:
            self._events_sync()         # a new game, a switch: the event hooks follow (no call when nothing changed)
        except Exception:
            pass
        try:
            self._gametext_sync()       # a new game process: the Game text hooks go on (once per process)
        except Exception:
            pass
        if self.source in AGENT_SOURCES and op not in ('shutdown',):
            # what the game told the player since the last reply, then what the user wrote in the viewer
            lines = gametext.notice_lines(self.notices.drain()) if op != 'notices' else []
            if op not in ('board', 'notices'):
                lines += self._board_digest()        # what matters on the battlefield (docs/board.md, 3)
            if op not in ('board', 'notices', 'playcheck'):
                lines += self._play_check_lines()    # the play rules: 1:00, 3:00, 5:00 ... (docs/play-check.md)
            unread = self.inbox.take() if op != 'inbox' else []
            self._chat_names(unread)
            lines += message_lines(unread)
            # and what it read but has not answered comes back until it does (user, 2026-11-30)
            if op != 'reply':
                fresh = {m['id'] for m in unread + list((rep.get('data') or {}).get('messages') or [])}
                lines += reminder_lines(self.inbox.remind(skip=fresh))
            lines += self._play_check_remind(op)     # a play check that named broken rules waits for its answer
            lines += self._handover_lines()          # a player whose context grew large hands over to a fresh one
            if lines:
                rep['messages'] = lines
        return rep

    def _handover_lines(self):
        """'HANDOVER: ...' once the playing ron-player's context passes agentuse.HANDOVER_TOKENS (and again each
        HANDOVER_AGAIN more): it ends with its handover report and the main agent starts a fresh player with it, so a
        long match does not re-read an ever longer history each turn (docs/design.md, "What the player costs")."""
        try:
            ctx = self.agent_use.handover_due()
        except Exception:
            return []
        if not ctx:
            return []
        return ['HANDOVER: your context is %dk tokens (limit %dk): finish the step under way, then end with your '
                'HANDOVER report (your rules, "Handover"); a fresh player takes the running match over from it.'
                % (ctx // 1000, agentuse.HANDOVER_TOKENS // 1000)]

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
        """The viewer's Play switch: Play-by-Wire, Hybrid or Play-by-LMH (only the user switches; the agent is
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
        """The viewer's Matrix Vision toggle: 'engine' on, 'insight' off (only the user switches; the agent is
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

    def _game(self):
        if not self.game or not self.game.alive() or not self.game.rpc:
            raise RuntimeError('no game: run "start" or "attach" first')
        return self.game

    # -- lifecycle ------------------------------------------------------------------------------
    def op_status(self):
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

    def _modes_line(self):
        return 'play: %s, %s' % (PLAY_MODES[self.play_mode], SIGHT_MODES[self.sight])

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
        self._you_end()                         # an earlier You game's Recorder, if it was not finished yet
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

    def op_results(self, id=None):
        """Calls recorded by hooks placed with start --trace (or any hook id)."""
        g = self.game
        if not g:
            raise RuntimeError('no game this session')
        ids = [id] if id else list(getattr(self, 'traced', {}))
        if not ids:
            return {'lines': ['no start-up traces; use start --trace FN']}
        getattr(g, 'drain', lambda t: True)(1.0)     # the game's messages still queued (Game._on_message)
        evs, _ = g.events_since(0, ('hook',))
        lines = []
        limited = self._limited()
        for hid in ids:
            fn, va, sig, params = self.traced.get(hid, (hid, 0, None, []))
            mine = [e for e in evs if e.get('id') == hid]
            hidden = 0
            if limited:
                mine, hidden = self._limit_calls(g, mine, va)
            lines.append('%s (%s): %d call(s) recorded' % (fn, hid, len(mine) + hidden))
            lines += ['  ' + self._fmt_call(e, sig, params, limited) for e in mine]
            if hidden:
                import sightlimits
                lines.append('  ' + sightlimits.hidden_line(hidden))
        return {'lines': lines}

    @_lifecycle
    def op_attach(self, pid=None):
        if self.game and self.game.needs_stop():
            raise RuntimeError('a game is still running or attached (pid %d); "stop" it first' % self.game.pid)
        self.game = self.new_game()
        s = self.game.attach(pid)
        self.actions.bind(self.game.run)
        return {'game': s, 'lines': ['attached to pid %d, run %s' % (s['pid'], s['run'])]}

    @_lifecycle
    def op_stop(self):
        if not self.game:
            self._you_end('stopped')
            return {'lines': ['no game']}
        out = self.game.stop()          # Game.finalize -> on_end: a You game's Recorder finishes (_you_game_ended)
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
        from paths import evaluate, read_number
        ctx = g.ctx()
        info = evaluate(ctx, 'game.info')
        opt = g.read(info.addr + 0x18, len(AUTOSTART_KEYS))
        players = opt[AUTOSTART_KEYS.index('numberofplayers')] + 1
        tribes = [g.read(info.addr + 0x38 + n * PLAYER_BYTES + PLAYER_TRIBE, 1)[0] for n in range(min(players, 8))]
        return {'map_seed': read_number(ctx, 'world.seed'), 'tribes': tribes, 'options': list(opt),
                'teams': self._teams_of(g, info.addr, players)}

    @_lifecycle
    def op_restart(self):
        """Stop the game and start the same match again: the last start's arguments, with every setup
        option and nation pinned to what the running match resolved, so a Random nation stays the same."""
        if not self.last_start:
            raise RuntimeError('nothing to restart: this daemon has not started a game yet')
        # a You game's summary says how it ended (_stop_before_start): Restart, whichever start runs again below
        self._tl.restart_how = 'Restart pressed' if self.source == 'viewer' else 'restarted'
        try:
            return self._restart()
        finally:
            self._tl.restart_how = None

    def _restart(self):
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

    # -- Conquer the World: a new campaign at once --------------------------------------------------
    def op_ctw_nations(self):
        """The nations a new Conquer the World campaign can start as: Random, then the game's own nation
        names (from its autostart.ini list, so a mod's nations are included), A to Z."""
        import ctw
        names = ctw.nation_names()
        return {'nations': ['Random'] + sorted(n for n in names if n), 'lines': ['Random, ' + ', '.join(
            sorted(n for n in names if n))]}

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

    @_lifecycle
    def op_battle(self, setup, player='agent', recording=True, steam=True):
        """Close any running game and start a new match with the setup from the viewer's New Battle window
        (battle.overrides checks every value against the game's lists), unpaused, with -automation, the agent
        on the window's Agent options (setup['agent']; default Hybrid, Matrix Vision on). player 'you': the person's
        own match (You play): no -automation, never unpaused, the Agent options do not apply."""
        import battle
        return self._battle(setup, battle.catalog(), 'new battle: ', player=player, recording=recording, steam=steam)

    def _battle(self, setup, cat, head, quick=None, player='agent', recording=True, steam=True):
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

    # -- the viewer's play controls: pause / resume and the game speed ----------------------------------
    def viewer_control(self, action):
        """The play/pause and speed buttons on the viewer's picture: a solo match only (multiplayer and
        online games keep their own pace). Pause and resume are the console's "pause" and "go"; the speed is
        the game's own Game Speed Slower / Faster keys (- and =), so the game keeps its limits (Very Slow to
        Fast). Every change is told to the agent, with the user's rule (2026-11-30): keep the speed the user set,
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
            # seat (run 2026-12-10-001: another player's research and buildings were "your" for the first 20 s)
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

    # -- the game's text for the player, and chat (gametext.py; docs/notices-and-chat.md) ----------------------------
    def _gametext_sync(self):
        """The Game text hooks on in a new game process (every mode: what they pass is on the player's screen)."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        if rpc is None or rpc is self._gt_rpc:
            return
        self._gt_rpc = rpc
        self.notices.clear()
        rpc.gametext_on(gametext.agent_config(getattr(g, 'sym', None) or self.sym))

    def _on_link(self, g, rep):
        """The game stopped answering the engine (rep: rpclink's report, with its thread dump) or answers again (None):
        a line in the action feed, so the person sees why calls fail (run 2026-12-10-010 showed only Disconnected)."""
        if g is not self.game:
            return
        if rep:
            op, lines = 'hang', [rpclink.dead_text(rep['silent_s']),
                                 'thread dump: %s' % (rep.get('dump') or 'not written')]
        else:
            op, lines = 'hang over', ['the game answers the engine again']
        try:
            self.actions.record('engine', op, {}, {'lines': lines}, 0, None)
        except Exception:
            pass

    def _on_gametext(self, ev):
        """One line from the Game text hooks (the Frida thread: no calls to the game here)."""
        kind, text, frame = ev.get('kind'), gametext.clean(ev.get('text')), ev.get('frame')
        if not text or gametext.is_ours(text):        # our own message log lines (dbgline): not notices
            return
        frame = frame if isinstance(frame, int) and frame >= 0 else None
        if kind == 'chat':
            x = {k: ev.get(k) for k in ('from', 'me', 'bits', 'room', 'name') if ev.get(k) is not None}
            if x.get('room') == 'setup':
                now = time.time()
                self._gt_sent = [(t, s) for t, s in self._gt_sent if now - t < 15]
                if any(s == text for _t, s in self._gt_sent):
                    return              # the setup room's echo of the agent's own line
            elif isinstance(x.get('from'), int):
                x['name'] = self._chat_name(x['from'])
            m = self.inbox.post(text, kind='chat', frame=frame, extra={'chat': x})
            self.actions.record('game', 'chat', {'text': text, 'chat': x, 'id': m['id']}, {}, 0, frame)
            return
        if kind not in gametext.NOTICE_KINDS:
            return
        self.notices.add(kind, text, frame)
        self.actions.record('game', 'notice', {'kind': kind, 'text': text}, {}, 0, frame, quiet=True)
        rec = self.recorder
        if rec is not None:
            rec.after_notice(kind, text, frame)     # the after-battle report keeps the game's last words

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

    def _chat_name(self, who):
        """A player's name from the roster kept by the last players read (no game call), else None."""
        try:
            return ((getattr(self, '_roster', None) or {}).get('names') or {}).get(who)
        except Exception:
            return None

    def _chat_names(self, msgs):
        """Fill the sender's name into chat messages that have none (the roster was not read yet): one players read,
        on this request's thread."""
        need = [m for m in msgs if m.get('kind') == 'chat' and not (m.get('chat') or {}).get('name')
                and isinstance((m.get('chat') or {}).get('from'), int)]
        if not need:
            return
        try:
            self.players(self.game)
        except Exception:
            return
        for m in need:
            name = self._chat_name(m['chat']['from'])
            if name:
                m['chat'] = dict(m['chat'], name=name)

    def op_notices(self, max=20):
        """The game's latest lines for the player (red warnings, the log, instructions, centre notices), repeats
        folded; read again without handing them out (they come with every reply anyway)."""
        got = self.notices.recent(int(max or 20))
        return {'notices': got, 'lines': gametext.notice_lines(got) or ['no game notices yet']}

    def _chat_command(self, g, text, to):
        """A chat line by the game's own chat command, in a match (LeaderOut::issue_chat on your leader, as the chat
        box's Enter: its flood check, taunt numbers and chat commands) -> the result line; RuntimeError when the game
        refuses it. text and to as op_chat has checked them."""
        import orders
        res = g.job('chat', {'text': text, 'mode': gametext.CHAT_MODES[to], 'who': self._me(g) - 1,
                             'command_manager': orders.COMMAND_MANAGER, 'check_accept': orders.CHECK_ACCEPT,
                             'package_size': orders.PACKAGE_SIZE, 'leaders_va': gametext.LEADERS_VA,
                             'leader_bytes': gametext.LEADER_BYTES,
                             'issue_chat': g.sym.addr(gametext.SYMBOLS['issue_chat']),
                             'string_wctor': g.sym.addr(gametext.SYMBOLS['string_wctor']),
                             'string_default': g.sym.addr(gametext.SYMBOLS['string_default']),
                             'string_dup': g.sym.addr(gametext.SYMBOLS['string_dup'])}, 5000) or {}
        if not res.get('sent'):
            why = {'not_accepted': 'the game takes no commands now (a replay, or not playing)',
                   'not_sent': 'the game did not send it (its flood check: wait a few seconds; or a chat '
                               'command)'}.get(res.get('refused'), str(res.get('refused')))
            raise RuntimeError('chat refused: ' + why)
        return 'said to %s (the chat command): %s' % (gametext.AUDIENCE_WORDS[to], text.strip())

    def op_chat(self, text, to='all'):
        """Say a line in the game's chat. In a match on Play-by-Wire: the game's own chat command (LeaderOut::
        issue_chat, as the chat box's Enter: flood check, taunt numbers); on Play-by-LMH: the chat hotkey (to all
        Shift+Enter, allies Ctrl+Enter, enemies Alt+Enter), the text typed, Enter. In the setup room (no match yet):
        typed into the room's chat line and Enter, in both modes. to: all | allies | enemies."""
        text, to = gametext.chat_check(text, to)
        if text[0] in gametext.CHAT_PREFIXES:
            text = ' ' + text                       # the game would read the first character as a mode or command
        g = self._game()
        t0 = time.time()
        playing = self._in_match() is not None
        if playing and self.play_mode in ('wire', 'hybrid'):
            line = self._chat_command(g, text, to)
            how = 'command'
        else:
            if playing:
                self.op_key(command=gametext.CHAT_COMMANDS[to])
            else:
                self._gt_sent.append((time.time(), gametext.clean(text)))
            self.op_type(text)
            self.op_key(key='Enter')
            line = 'typed into the %s chat and sent with Enter: %s' % (
                'match' if playing else 'setup room', text.strip())
            how = 'keys'
        frame = self._frame_now()
        self._record('chat_send', {'text': text.strip(), 'to': to, 'how': how}, {'lines': [line]}, t0, frame)
        return {'sent': True, 'how': how, 'lines': [line]}

    def _events_sync_quiet(self):
        try:
            self._events_sync()
        except Exception:
            pass

    @staticmethod
    def _events_line(ev):
        if not ev['on']:
            return 'events: hooks off (Play-by-LMH with Matrix Vision off)'
        line = 'events: %d hooks on, %s' % (len(ev['hooks']), 'every player (Matrix Vision on)' if ev['keep_all'] else
                                             'yours and what you see (Matrix Vision off)')
        if ev['failed']:
            line += '; not attached: ' + '; '.join('%s: %s' % kv for kv in sorted(ev['failed'].items()))
        return line

    def _events_take(self, g):
        """One drain of the event ring for `events`: first what the You tick drained from this game (it keeps the raw
        entries for the agent, so neither reader loses any), then the ring. -> events_drain's {'events', 'dropped'}."""
        with self._ev_drain_lock:
            got = g.rpc.events_drain() or {}
            pending, dropped = self._ev_pending, self._ev_pending_dropped
            if self._ev_pending_rpc is not g.rpc:
                pending, dropped = [], 0
            self._ev_pending, self._ev_pending_dropped = [], 0
        # what this drain took from the ring the You tick never saw: the run's timeline gets it too (run 2026-12-10-001
        # lost its "age reached Classical" from the timeline that way)
        self._events_timeline(self.recorder, list(got.get('events') or []), int(got.get('dropped') or 0))
        if not pending and not dropped:
            return got
        return {'events': pending + list(got.get('events') or []),
                'dropped': dropped + int(got.get('dropped') or 0)}

    def _you_events(self, rec):
        """The You tick: drain the event ring and give the Recorder the person's events, as `events` on In sight
        shows them (theirs and what they saw of the others), one timeline line each. The raw entries wait for the
        agent's `events` (_events_take). Nothing is drained while the person's player cannot be read yet."""
        g = self.game
        rpc = getattr(g, 'rpc', None) if g is not None else None
        if rpc is None:
            return 0
        st = self._events_sync()
        if not st or not st['on'] or st['rpc'] is not rpc or st['me'] < 0:
            return 0
        with self._ev_drain_lock:
            got = rpc.events_drain() or {}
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
        """The person's events among raw (entries drained from the ring) as timeline lines, as `events` on In sight
        shows them; every drain writes what it took (the You tick's and the agent's `events`). -> lines written."""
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

    # -- talking with the user --------------------------------------------------------------------
    def op_inbox(self, wait=0, peek=False, watch=None):
        """Messages the user wrote in the viewer (and the buttons they pressed). wait: block up to that many
        seconds for one, so `rondbg inbox --wait 3600` run in the background wakes the agent when they write.
        watch: the waiting client's parent processes (rondbg.py sends them). Once one is gone the wait ends and
        takes nothing: stopping a background command can kill its shell and leave this client running, which
        would take the next message and print it to nobody."""
        handles = winproc.watch(watch) if watch and wait and not peek else []
        try:
            if peek:
                msgs = self.inbox.unread()
            else:
                msgs = self.inbox.take(float(wait or 0), stop=lambda: self.exiting,
                                       abandon=(lambda: winproc.any_exited(handles)) if handles else None)
        finally:
            winproc.close(handles)
        self.last = time.time()
        if not msgs:
            return {'messages': [], 'lines': ['no messages from the user' + (' within %g s' % float(wait)
                                                                              if wait else '')]}
        self._chat_names(msgs)
        return {'messages': msgs, 'lines': message_lines(msgs)}

    def op_reply(self, text, to=None, check=False):
        """Show the agent's answer to the user in the viewer's feed. to: the message number(s) it answers
        (12, "12,14", "#12" or a list); without it every message read so far counts as answered. check: it answers
        the last PLAY CHECK block instead (shown under it in the feed); messages count as answered only with to."""
        text = ' '.join(str(text or '').split())
        if not text:
            raise ValueError('reply needs text')
        ids = None
        if to not in (None, '', []):
            parts = to if isinstance(to, (list, tuple)) else str(to).replace(',', ' ').split()
            try:
                ids = sorted({int(str(p).strip().lstrip('#')) for p in parts if str(p).strip()})
            except ValueError:
                raise ValueError('--to wants message numbers such as 12 or 12,14, not %r' % (to,))
            known = {m['id'] for m in self.inbox.msgs if m['kind'] == 'say'}
            unknown = [i for i in ids if i not in known]
            if unknown:
                raise ValueError('no message #%s from the user' % ', #'.join(str(i) for i in unknown))
        label = self._play_check_answer() if check else None     # ValueError when no check came yet
        frame = self._frame_now()
        args = {'text': text[:2000]}
        if ids:
            args['to'] = ids
        if label:
            args['check'] = label
        self._record('reply', args, {}, time.time(), frame)
        done = self.inbox.answer(ids) if ids or not check else []
        left = [m['id'] for m in self.inbox.pending()]
        lines = ['shown in the viewer: ' + text[:120]]
        if label:
            lines.append('answers the play check at %s' % label)
        if ids:
            lines.append('answers message %s' % ', '.join('#%d' % i for i in ids))
        if left:
            lines.append('still to answer: %s' % ', '.join('#%d' % i for i in left))
        return {'answered': done, 'lines': lines}

    def op_say(self, text, kind='say'):
        """A message from the user (the viewer's Talk to Agent box); kept for the agent's next reply."""
        frame = self._frame_now()
        m = self.inbox.post(text, kind=kind, frame=frame)
        self._record('say', {'id': m['id'], 'text': m['text'], 'kind': kind}, {}, time.time(), frame)
        return {'id': m['id'], 'lines': ['message %d kept for the agent' % m['id']]}

    def op_agent_event(self, kind, message='', transcript=None, session=None):     # app mode
        """What Claude Code is doing, from its hooks (rvdbg agent-event): the window opens the agent's pane when
        the agent waits for the person. It only goes to the window's event stream, and a hook is not the agent,
        so the user's messages stay unread for the agent. transcript/session (every hook has them): the session
        whose model and tokens the window shows (agentuse.py)."""
        kind = str(kind or '').strip()[:64]
        if not kind:
            raise ValueError('agent-event needs a kind')
        if transcript:
            self.agent_use.set(transcript, session)
        self.hub.publish({'type': 'agent', 'kind': kind, 'message': str(message or '')[:2000],
                          't': round(time.time(), 3)})
        return {}

    def _frame_now(self):
        try:
            if self.game and self.game.rpc and self.game.alive():
                return self.game.rpc.status().get('frame')
        except Exception:
            pass
        return None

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

    # -- You play: the Recorder of the person's game (youplay.py; docs/you-play.md) ----------------------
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

    def _stop_before_start(self):
        """A new start closes the running game first; a You game's summary says a new game replaced it (Restart:
        op_restart's restart_how)."""
        if not (self.game and self.game.needs_stop()):
            return []
        self._tl.you_how = getattr(self._tl, 'restart_how', None) or (
            'Start new game pressed' if self.source == 'viewer' else 'a new game was started')
        try:
            return self.op_stop()['lines']
        finally:
            self._tl.you_how = None

    def _you_how(self, why):
        """How the person's game ended, in their words, from Game.finalize's why."""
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
        """Game.on_end (Game.finalize, once per game): the person's game has ended, whichever way (End, the game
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

    def _session_book(self, run):
        """The session's incident.Book for run folder run (under _you_lock): the one a crash before the Recorder
        opened, or a new one; the Recorder is made with it, so its summary lists every incident of the session."""
        import incident
        from pathlib import Path
        run = Path(run)
        if self._book is None or self._book.run != run:
            import shutil
            self._book = incident.Book(run, clock=time.time, free_bytes=lambda p: shutil.disk_usage(p).free,
                                       player=self.player)
        return self._book

    def _you_feed_loop(self, rec, feed):
        """The game's messages for the Recorder, on a thread of their own. Game calls on_you on Frida's message
        thread, and that thread also delivers every RPC reply: an RPC made there (the command decoder reads type names
        from game memory) waits forever, and with it every other call of the engine; a game that then closed was never
        noticed and the person's settings stayed changed (live check 2026-12-07). None ends the loop."""
        while True:
            ev = feed.get()
            if ev is None:
                return
            try:
                rec.on_event(ev)
            except Exception as e:
                _log('you: a message was not recorded: %s: %s' % (type(e).__name__, e))

    def _you_tick_loop(self, rec, stop):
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
        """Finish the Recorder of the person's game (once; Recorder.finish is idempotent) and stop its tick."""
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
            self._you_want = None           # the capture goes back to what the viewer wants (play.py)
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

    def _on_severe(self, inc, crash=None):
        """The Recorder's on_severe: a severe problem's incident folder has its shot and text files; add the dump,
        then tell the agent. Runs on the Recorder's worker thread, never on Frida's message thread (an RPC there
        waits forever: _you_feed_loop). A crash the filter caught has its dump made by _on_crash_filter (with the
        exception record): wait for it (dump_pending), then tell."""
        pending = getattr(inc, 'dump_pending', None)
        if pending is not None:
            pending.wait(CRASH_REPLY_S + 5)
        else:
            self._dump(inc, crash)
        self._tell_severe(inc)

    # -- the small dump (docs/debug-sessions.md "The memory dump") ----------------------------------------------------
    def _dump(self, inc, crash=None):
        """The incident's small dump: game.dmp (dumpwriter: the threads, their stacks and what they point at, the
        modules, the objects dump.txt names) and dump.txt (dumptext: the agent's view). crash: {thread_id,
        exception_ptrs} of a crash the filter caught (the faulting thread waits). The game's threads() answer is
        waited for DUMP_RPC_S; without it the threads are read from outside (eip only). The same in the multiplayer
        debug mode: the dump is small, the game held well under a second. incident.txt says what was made. An incident
        opened past the session's limit (inc.capped) gets no dump and no game call: incident.txt already says so."""
        if getattr(inc, 'capped', None):
            return
        try:
            txt, dmp = self._dump_files(inc, crash)
        except Exception as e:
            _log('dump: %s: %s' % (type(e).__name__, e))
            txt = dmp = 'not made: %s: %s' % (type(e).__name__, str(e)[:160])
        with inc.book.lock:
            inc.files['dump.txt'], inc.files['game.dmp'] = txt, dmp
            try:
                inc.write_incident_txt()
            except OSError as e:
                _log('dump: %s\\incident.txt not written: %s' % (inc.folder, e))

    def _dump_files(self, inc, crash):
        import dumptext
        import dumpwriter
        g = self.game
        pid = getattr(g, 'pid', None)
        if not pid or not winproc.alive(pid):
            return ('not made (the game had ended)',) * 2
        why = inc.book.may_dump(inc)
        note = None
        try:
            got = self._within(lambda: g.rpc.threads(DUMP_FRAMES), DUMP_RPC_S)
            threads, modules = list(got.get('threads') or []), list(got.get('modules') or [])
        except Exception as e:
            how = 'did not answer in %g s' % DUMP_RPC_S if isinstance(e, TimeoutError) else \
                'could not list its threads (%s: %s)' % (type(e).__name__, str(e)[:120])
            note = ('the game %s: the threads were read from outside (Wow64GetThreadContext); each thread\'s frames '
                    'are its eip only' % how)
            try:
                threads, modules = dumpwriter.native_threads(pid), dumpwriter.native_modules(pid)
            except OSError as e2:
                threads, modules = [], []
                note += '; that failed too (%s)' % e2
        namer = dumptext.Namer(self.sym, self._companion_maps(), modules)
        status = None
        try:
            status = self._within(self._you_status_line, DUMP_RPC_S)
        except Exception:
            pass
        exception = None
        report = dict(inc.report_stack) if getattr(inc, 'report_stack', None) else None
        with dumpwriter.Reader(pid) as read:
            if crash:
                exception = self._crash_exception(crash, read, threads, namer)
            objects, regions = dumptext.find_objects(threads, read, namer)
            if report:          # the objects the reporting thread's registers pointed at, kept in game.dmp too
                rep_lines, rep_regions = dumptext.find_objects(
                    [{'id': report.get('thread_id'), 'regs': report.get('regs') or {}}], read, namer)
                report['objects'] = rep_lines
                regions += [r for r in rep_regions if r not in regions]
        if why:
            dmp = 'skipped (%s)' % why
        else:
            notes = []
            try:
                n = dumpwriter.write(pid, inc.path / 'game.dmp', extra=regions, notes=notes,
                                     crash={'thread_id': crash['thread_id'], 'exception_ptrs': crash['exception_ptrs']}
                                     if crash and crash.get('exception_ptrs') else None)
                inc.book.add_dump_bytes(n)
                dmp = 'written, small minidump, %.1f MB%s' % (n / 2 ** 20, ''.join('; ' + x for x in notes))
            except OSError as e:
                dmp = 'not made: %s' % e
        state = ([status] if status else ['status: not read (no match playing, or the game did not answer)'])
        state += ['', 'The timeline\'s last %d lines:' % TIMELINE_TAIL] + \
            ['  ' + ln for ln in self._timeline_tail(inc.book.run)]
        text = dumptext.compose(exception=exception, threads=threads, modules=modules, namer=namer,
                                state_lines=state, objects=objects, note=note, report=report)
        part = inc.path / 'dump.txt.part'
        part.write_bytes(text.encode('utf-8'))
        os.replace(part, inc.path / 'dump.txt')
        return ('written%s' % (' (threads read from outside, eip only)' if note else ''), dmp)

    @staticmethod
    def _crash_exception(crash, read, threads, namer):
        """The crash's exception for dump.txt, read from the game's EXCEPTION_POINTERS; the faulting thread's entry in
        threads gets the fault's registers and stack (it now waits inside the filter)."""
        import dumptext
        import dumpwriter
        tid = crash.get('thread_id')
        try:
            e = dumpwriter.exception32(read, int(crash['exception_ptrs']))
        except (OSError, KeyError, TypeError, ValueError):
            return {'thread_id': tid, 'code': crash.get('code'), 'address': crash.get('address')}
        regs = e['regs']
        entry = {'id': tid, 'pc': regs['eip'], 'sp': regs['esp'], 'regs': regs,
                 'frames': dumptext.scan_frames(read, regs['esp'], regs['eip'], namer, DUMP_FRAMES)}
        for i, t in enumerate(threads):
            if t.get('id') == tid:
                entry['main'] = t.get('main', False)
                threads[i] = entry
                break
        else:
            threads.insert(0, entry)
        return {'thread_id': tid, 'code': e['code'], 'address': e['address'], 'params': e['params'],
                'record': e['record'], 'context': e['context']}

    @staticmethod
    def _within(fn, seconds):
        """fn() on a thread of its own, waited for seconds (TimeoutError after; the thread is left to finish)."""
        box = {}

        def run():
            try:
                box['v'] = fn()
            except Exception as e:
                box['e'] = e
        t = threading.Thread(target=run, name='dump-read', daemon=True)
        t.start()
        t.join(seconds)
        if t.is_alive():
            raise TimeoutError('no answer in %g s' % seconds)
        if 'e' in box:
            raise box['e']
        return box.get('v')

    def _companion_maps(self):
        """The companion DLLs' maps (<game>\\sbl\\), loaded once."""
        with self._companions_lock:
            if self._companions is None:
                from common import GAME
                from symbols import companion_maps
                try:
                    self._companions = companion_maps(GAME / 'sbl')
                except Exception as e:
                    _log('dump: companion maps not loaded: %s' % e)
                    self._companions = {}
            return self._companions

    @staticmethod
    def _timeline_tail(run, n=TIMELINE_TAIL):
        try:
            with open(os.path.join(str(run), 'timeline.txt'), 'rb') as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 64 * 1024))
                lines = f.read().decode('utf-8', 'replace').splitlines()
        except OSError:
            return ['(no timeline)']
        return lines[-n:] or ['(no lines)']

    # -- a crash caught before the game dies (hooks/probes.js crashCatch) -------------------------------------------
    def _on_crash_filter(self, ev, g=None):
        """Game.on_crash, on Frida's message thread: the faulting thread waits in UnhandledExceptionFilter. On a thread
        of its own (an RPC on the message thread waits forever: _you_feed_loop): the Recorder's crash incident, the
        dump with the exception record, then crash-dumped. A timer posts crash-dumped after CRASH_REPLY_S whatever
        happened (incident.txt then says the dump did not finish); only one reply is sent."""
        g = g or self.game
        lock = threading.Lock()
        box = {'by': None, 'inc': None}

        def claim(by):
            with lock:
                if box['by'] is not None:
                    return False
                box['by'] = by
                return True

        def post():
            import game as game_mod
            if not g.post(game_mod.crash_reply(ev.get('id'))):
                _log('crash: crash-dumped not posted (no script)')

        def late():
            if not claim('timer'):
                return
            try:
                with lock:
                    inc = box['inc']
                _log('crash: the game released after %g s; the dump had not finished' % CRASH_REPLY_S)
                if inc is not None:
                    self._crash_unfinished(inc)
            finally:
                post()
        timer = threading.Timer(CRASH_REPLY_S, late)
        timer.daemon = True
        timer.start()

        def work():
            inc = None
            try:
                inc = self._crash_incident(ev, g)
                with lock:
                    box['inc'] = inc
                if inc is not None:
                    self._dump(inc, {'thread_id': ev.get('threadId'), 'exception_ptrs': ev.get('ptrs'),
                                     'code': ev.get('code'), 'address': ev.get('address')})
            except Exception as e:
                _log('crash: %s: %s' % (type(e).__name__, e))
            finally:
                timer.cancel()
                if claim('dump'):
                    post()
                if inc is not None:
                    with lock:
                        late_ = box['by'] == 'timer'
                    if late_:
                        self._crash_unfinished(inc, finished=True)
                    pending = getattr(inc, 'dump_pending', None)
                    if pending is not None:
                        pending.set()
                    elif getattr(inc, 'early', False):     # no Recorder to hand it on: the agent is told here
                        self._tell_severe(inc)
        threading.Thread(target=work, name='crash-dump', daemon=True).start()

    def _crash_incident(self, ev, g):
        """The Recorder's crash incident for the filter's exception: text and key from the code and module. Before
        the Recorder exists (loading, a plugin's start-up) the incident opens in the session's Book in the run folder
        (_session_book; the Recorder takes it over and names it, adopt_early): early, with no shot or logs; its dump
        is made all the same."""
        import dumptext
        import dumpwriter
        if g is not self.game or (self.recorder is None and not getattr(g, 'run', None)):
            return None
        code, addr = ev.get('code'), ev.get('address')
        module = None
        if addr is not None:
            try:
                namer = dumptext.Namer(self.sym, {}, dumpwriter.native_modules(g.pid))
                m = namer.module_at(int(addr))
                module = m['name'] if m else None
            except (OSError, TypeError, ValueError):
                pass
        text = 'the game crashed: exception %s in %s' % (
            dumptext.code_text(int(code)) if code is not None else 'not known', module or 'no module')
        with self._you_lock:
            rec = self.recorder
            if rec is None:
                inc = self._session_book(g.run).open('crash', text, frame=None, game_time=None, where=module)
                if inc is not None:
                    inc.early = True
                    if not inc.capped:
                        for f in ('shot.png', 'before\\', 'match.txt', 'installed.txt', 'match-log.txt'):
                            inc.files[f] = "not made (the crash came before the session's recording started)"
                        inc.write_incident_txt()
                return inc
        return rec.crash_filter(text, module)

    @staticmethod
    def _crash_unfinished(inc, finished=False):
        """incident.txt after the 10 s release: what the dump had not finished; once it has, what it then made."""
        say = 'dump not finished (%g s)' % CRASH_REPLY_S
        with inc.book.lock:
            for f in ('dump.txt', 'game.dmp'):
                cur = inc.files.get(f)
                if not finished and cur == 'not made yet':
                    inc.files[f] = say
                elif finished and not str(cur).startswith(say):
                    inc.files[f] = '%s; later: %s' % (say, cur)
            try:
                inc.write_incident_txt()
            except OSError:
                pass

    def _tell_severe(self, inc):
        """The agent's message about a severe problem (docs/debug-sessions.md "The agent's guess"), after the
        incident's files and dump: one inbox line of kind severe, which wakes inbox --wait and asks no answer. Past
        the session's incident cap (20) the agent is not messaged; incident.txt says so. Under it the agent is told
        even when the dump-size or disk limit left the folder with incident.txt only."""
        try:
            limit = inc.n > inc.book.max_incidents
        except Exception:
            limit = False
        if limit:
            with inc.book.lock:
                inc.guess_note = 'limit'
                try:
                    inc.write_incident_txt()
                except OSError as e:
                    _log('severe: %s\\incident.txt not written: %s' % (inc.folder, e))
            return
        what = ' '.join(str(inc.text or '').split())
        if len(what) > SEVERE_TEXT:
            what = what[:SEVERE_TEXT - 3] + '...'
        text = 'SEVERE PROBLEM #%d: %s: %s at %s; folder %s; write your guess to guess.md there' % (
            inc.n, inc.kind, what, inc.game_time or '--:--', inc.path)
        try:
            self.inbox.post(text, kind='severe', frame=inc.frame)
        except Exception as e:
            _log('severe: the agent was not told about %s: %s: %s' % (inc.folder, type(e).__name__, e))

    def _you_say(self, text):
        """The Recorder's line for the agent (the game ended, where the logs are)."""
        self.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'you', 'text': text}})

    def _you_type_name(self, g):
        def type_name(i):
            try:
                return self.type_name(g, i) or 'type %d' % i
            except Exception:
                return 'type %d' % i
        return type_name

    @staticmethod
    def _you_default_setup(autostart, overrides):
        """The Recorder's setup line for a You start that named none (start --you)."""
        if not autostart:
            return 'the game at its main menu'
        shown = ', '.join('%s=%s' % kv for kv in sorted((overrides or {}).items()))
        return 'a match (autostart%s)' % (': ' + shown if shown else '')

    def _write_installed(self, run):
        """installed.txt in the session folder, once at its start (docs/debug-sessions.md). A failure is logged."""
        try:
            (run / 'installed.txt').write_text(self.installed_text(), encoding='utf-8', newline='\r\n')
        except Exception as e:
            _log('installed.txt not written: %s: %s' % (type(e).__name__, e))

    def installed_text(self):
        """installed.txt's text (installed.py): the plugins (loaded or not), the game's own mod list (read from
        the running game, rpc modlist), mod-status.txt, the Workshop items on disk, the exe, the versions and
        Steam. Reads files and game memory only; never raises (a part that cannot be read says so)."""
        import game as game_mod
        import gamefind
        import installed
        from common import GAME
        g = self.game
        running = bool(g and g.rpc and g.alive())
        info = (getattr(g, 'info', None) or {}) if g else {}
        log = installed.read_loader_log(GAME)
        try:
            plugins = installed.plugins(GAME, g.mod_paths() if running else None, log)
        except Exception as e:
            _log('installed: plugins not read: %s: %s' % (type(e).__name__, e))
            plugins = []
        game_mods, why = None, None
        if running:
            try:
                game_mods = list(g.rpc.modlist(self.sym.addr(installed.MOD_MANAGER),
                                               installed.modlist_layout(self.types())))
            except Exception as e:
                why = 'the read failed: %s: %s' % (type(e).__name__, e)
        workshop, seen = [], set()
        for lib in gamefind.steam_libraries():
            key = os.path.normcase(os.path.normpath(str(lib)))
            if key not in seen:
                seen.add(key)
                workshop += installed.workshop_items(lib)
        exe = {'variant': info.get('exe_variant'), 'sha256': info.get('exe_sha256'), 'folder': str(GAME)}
        if not exe['sha256']:
            try:
                exe['sha256'], exe['variant'] = game_mod.current_variant()
            except Exception:
                pass
        signed = info.get('steam_signed_in')
        if running and signed is None:
            try:
                signed = g.rpc.status().get('steamInit')
            except Exception:
                signed = None
        return installed.text(plugins=plugins, game_mods=game_mods, mods_why=why,
                              mod_status=installed.read_mod_status(GAME / 'mods' / 'mod-status.txt'),
                              workshop=workshop, exe=exe, versions=installed.versions(GAME, VERSION, log),
                              steam={'on': bool(info['steam']) if 'steam' in info else None, 'signed_in': signed})

    def match_text(self):
        """match.txt's text (matchinfo.py): the type of game, every setup option and each player with who controls
        it, read from the running game once: its status (the setup's option bytes), the Players strip's readers
        (play.shared_view in multiplayer, so nothing hidden is read) and the setup's teams. Reads only. Never
        raises: what cannot be read gives the line 'match details not read: <reason>'."""
        import gamekind
        import matchinfo
        g = self.game
        try:
            if not g or not g.rpc or not g.alive():
                return matchinfo.failure('no game is running')
            st = g.rpc.status() or {}
            if not st.get('playing'):
                return matchinfo.failure('no match is playing (the game is at its menus)')
            kind = gamekind.describe(st, online=self.online, quick=(self.last_start or {}).get('quick'))
            from common import USER_DIR
            ap = USER_DIR / 'autostart.ini'
            data = ap.read_bytes() if ap.exists() else b''
            options = matchinfo.setup_options(st.get('opts') or [], AUTOSTART_KEYS,
                                              gamekind.option_lists(data, keys=AUTOSTART_KEYS), STORED_PLUS)
            online = bool(self.online or (kind or {}).get('where') == 'online')
            shared = bool(st.get('mp') or online)
            # multiplayer: reads only, no game call (the income terms only when already read: play._income_terms)
            rows = self.players(g, shared=shared, calls=not shared)
            players = matchinfo.player_rows(rows, self._match_teams(g), player=self.player,
                                            difficulty=options.get(matchinfo.LABELS['difficulties']))
            return matchinfo.text(kind, options, players, online=online)
        except Exception as e:
            return matchinfo.failure('%s: %s' % (type(e).__name__, e))

    @staticmethod
    def _match_teams(g):
        """{leader: Player::team} from the setup's rows (GameInfo::player[]: flags bit 0 a seat in use, 0x50 not
        a player; Player::who the leader), as play._player_name finds a leader's row."""
        from paths import evaluate
        from play import GAME_PLAYERS, PLAYER_FLAGS, PLAYER_WHO
        raw = g.read(evaluate(g.ctx(), GAME_PLAYERS).addr, 8 * PLAYER_BYTES)
        out = {}
        for n in range(8):
            o = n * PLAYER_BYTES
            flags = struct.unpack_from('<H', raw, o + PLAYER_FLAGS)[0]
            if flags & 1 and not flags & 0x50:
                out.setdefault(raw[o + PLAYER_WHO], raw[o + PLAYER_TEAM])
        return out

    def _you_status_line(self):
        """The Recorder's status line, every 60 s of game time: the person's stock, income per minute, population,
        age, score and units, then each other player as the Players strip shows them (play.shared_view). None
        outside a match."""
        from play import score_text, shared_view, treasury_line
        g = self.game
        if not g or not g.rpc or not g.alive():
            return None
        try:
            if not g.rpc.status().get('playing'):
                return None
            rows = self.players(g)
        except Exception:
            return None
        parts = []
        for r in shared_view(rows):
            if r.get('you'):
                txt = 'you (player %d, %s): %s age, %s' % (r['player'], r.get('nation') or '?', r.get('age'),
                                                          score_text(r))
                if r.get('pop_cap') is not None:
                    txt += ', population %s of %s' % (r.get('pop'), r.get('pop_cap'))
                if r.get('military') is not None:
                    txt += ', %s military' % r['military']
                if r.get('cities') is not None:
                    txt += ', %s cities' % r['cities']
                if r.get('treasury'):
                    txt += '; ' + treasury_line(r)
                parts.insert(0, txt)
            else:
                parts.append('player %d %s (%s, %s): %s age, %s%s' % (
                    r['player'], r.get('name') or '?', r.get('nation') or '?',
                    'human' if r.get('human') else 'computer', r.get('age'), score_text(r),
                    ', defeated' if r.get('defeated') else ''))
        return ' | '.join(parts) or None

    @_lifecycle
    def op_restore(self, kill=False):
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
    def op_shutdown(self):
        self.exiting = True
        out = {'lines': ['daemon exiting']}
        try:
            if self.game and self.game.needs_stop():
                r = self.game.stop('daemon shutdown')
                out['lines'].insert(0, 'stopped the game; run %s' % r.get('run'))
        finally:
            self._you_end(self._you_how('daemon shutdown'))      # a You game's summary even if the stop failed
        threading.Thread(target=self._exit_soon, daemon=True).start()
        return out

    def _exit_soon(self):
        time.sleep(0.3)
        if self.server:
            self.server.shutdown()

    WAIT_CAP_S = 120
    WAIT_SLICE = 30             # frames per wait job: a message from the person is noticed within 2 s of game time
    WAIT_SLICE_MS = 5000        # a slice's deadline: a pause in the middle is noticed within 5 s
    WAIT_STALL_S = 20           # wait --seconds: the frame standing still this long (wall clock) ends it
    MAP_POLL_MS = 1000          # wait --playing: how often the Conquer the World map is looked at

    def op_wait(self, frame=None, playing=False, menu=False, timeout=60, seconds=None):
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
        waiting on would only stall the campaign (run 2026-12-09-011 sat out the whole 120 s on the map)."""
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
        from play import treasury_line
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
                # loop runs no frames; run 2026-12-09-011 waited on under one with no end), or nothing moves at all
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

    def op_window(self, action):
        g = self._game()
        w = winproc.main_window(g.pid)
        if not w:
            raise RuntimeError('the game has no visible window')
        ok = winproc.place(w[0], action)
        if action == 'front':
            g.altered.append('window brought to the front')
        return {'ok': ok, 'lines': ['window %s: %s' % (action, 'done' if ok else 'refused by Windows')]}

    # -- reading --------------------------------------------------------------------------------
    def op_get(self, path, max=20):
        g = self._game()
        ctx = g.ctx()
        v = self._limit_target(g, path, 'get') if self._limited() else evaluate(ctx, path)
        return {'lines': format_value(ctx, v, max_lines=max)}

    op_dump = op_get

    def op_members(self, cls, max=60):
        t = self.types()
        lay = t.cls(cls)
        lines = ['%s: size 0x%X, %d members%s' % (lay.name, lay.size, len(lay.members),
                                                    ', bases ' + ', '.join('%s@+0x%X' % (b, o) for o, b in lay.bases)
                                                    if lay.bases else '')]
        flat = t.flat_members(cls)
        for off, name, mt, owner in flat[:max]:
            lines.append('  +0x%-5X %-30s %s%s' % (off, name, mt.name, '  (%s)' % owner if owner else ''))
        if len(flat) > max:
            lines.append('  (+%d more; --max to raise)' % (len(flat) - max))
        return {'lines': lines}

    def op_find_class(self, rx, max=40):
        hits, n = self.types().find(rx, max)
        return {'lines': ['%d classes match' % n] + ['  %-50s size 0x%X' % h for h in hits]}

    def op_sym(self, name, max=20):
        try:
            va = self.sym.addr(name)
            lines = ['%s = 0x%X' % (self.sym.name_at(va), va)]
            sig = self.sym.signature(name)
            if sig:
                lines.append('  ' + sig.text)
            else:
                dt = self.sym.data_type_text(name)
                if dt:
                    lines.append('  type: ' + dt)
            return {'va': va, 'lines': lines}
        except KeyError:
            hits, n = self.sym.search(name, max)
            if not n:
                raise
            return {'lines': ['%d symbols match' % n] + ['  0x%08X %s %s' % (va, 'f' if f else ' ', sh)
                                                         for va, f, _mg, sh in hits]}

    # -- console --------------------------------------------------------------------------------
    def op_console(self, line, allow_sim=False, timeout=10):
        g = self._game()
        st = g.rpc.status()
        if self._limited():
            import sightlimits
            refused = sightlimits.check_console(line)
            if refused:
                raise RuntimeError(refused)
        ok, why = console_allowed(line, st['mp'], allow_sim)
        if not ok:
            raise RuntimeError(why)
        if allow_sim and line.split()[0].lower() not in ('?',):
            g.altered.append('console: ' + line)
        r = g.job('console', {'line': line}, int(timeout * 1000))
        lines = r['lines'] or ['(no console output; parse_cmd returned %s)' % r['ret']]
        return {'ret': r['ret'], 'frame': r['frame'], 'lines': lines}

    # -- hooks ----------------------------------------------------------------------------------
    def _resolve_fn(self, fn):
        va = self.sym.addr(fn)
        return va, self.sym.signature(fn)

    def _inside_fn(self, va, spec, ret=False):
        """A hook not on the first byte of a function the map names takes Frida's probe form (spec['probe']): the
        {onEnter, onLeave} form would overwrite whatever the code keeps at [esp] there (rpc hook). It has no
        caller and no return value, so --ret is refused."""
        if self.sym.is_func_start(va):
            return spec
        if ret:
            raise ValueError('--ret needs the first byte of a function; 0x%X is %s' % (va, self.sym.name_at(va)))
        spec['probe'] = True
        return spec

    def _hook_kind(self, va):
        """What a hooked function's calls are about (sightlimits.hook_kind): 'object', 'leader' or None."""
        import sightlimits
        try:
            types = self.types()
        except Exception:
            types = None
        return sightlimits.hook_kind(self.sym.name_at(va), types)

    def _limit_calls(self, g, evs, va):
        """In sight: the hooked calls about your own or seen objects (or your own leader), and how many are hidden.
        A call that cannot be attributed is hidden."""
        import sightlimits
        try:
            me = self._me(g)
        except Exception:
            return [], len(evs)                 # your player unknown: nothing is attributed
        base = None
        try:
            base = self.sym.addr('leaders') - IMAGE_BASE + g.base
        except Exception:
            pass
        return sightlimits.filter_calls(evs, me, self._hook_kind(va), sightlimits.SightWorld(g, me), base)

    def op_trace(self, fn, n=20, seconds=10, args=True, ret=False):
        g = self._game()
        va, sig = self._resolve_fn(fn)
        spec, params = trace_spec(sig, self.types())
        if not args:
            spec['nargs'], params, spec['strs'] = 0, [], {}
        spec.update({'n': int(n), 'ms': int(seconds * 1000), 'ret': bool(ret)})
        self._inside_fn(va, spec, ret)
        if self._hook_kind(va) == 'object' and spec.get('conv') == 'thiscall':
            spec['owner'] = True                # the hook reads this's owner and id at the call (+0x09, +0x0A)
        self.hook_seq += 1
        hid = 'h%d' % self.hook_seq
        _evs, start_idx = g.events_since(0)
        g.rpc.hook(hid, va, spec)
        done = g.wait_event(lambda e: e.get('type') == 'hook-done' and e.get('id') == hid, seconds + 5)
        evs, _ = g.events_since(start_idx, ('hook',))
        evs = [e for e in evs if e.get('id') == hid]
        limited = self._limit_now()             # a switch to In sight while it waited limits the reply
        hidden = 0
        if limited:
            evs, hidden = self._limit_calls(g, evs, va)
        lines = ['%s @0x%X: %d calls seen, %d shown (%s)' % (
            self.sym.name_at(va), va, done['calls'] if done else -1, len(evs), done['why'] if done else 'no end event')]
        for e in evs:
            lines.append(self._fmt_call(e, sig, params, limited))
        if hidden:
            import sightlimits
            lines.append(sightlimits.hidden_line(hidden))
        if limited:
            evs = self._insight_events(evs, sig, params)
        return {'id': hid, 'calls': done['calls'] if done else None, 'events': evs, 'lines': lines}

    def _ret_is_pointer(self, sig):
        """Does the hooked function return a pointer (or is its return type unknown)? In sight masks it then."""
        try:
            return sig is None or self.types().from_text(sig.ret).kind in ('ptr', 'ref')
        except Exception:
            return True

    def _insight_events(self, evs, sig, params):
        """Hook events as In sight returns them in the reply's data: no this, edx or thread, pointer arguments and a
        pointer return masked, as in the lines."""
        ptr_slots = {slot for _text, t, slot in params if t.kind in ('ptr', 'ref')}
        ret_ptr = self._ret_is_pointer(sig)
        out = []
        for e in evs:
            c = {k: v for k, v in e.items() if k not in ('ecx', 'edx', 'tid')}
            if 'args' in c:
                c['args'] = ['(pointer)' if i in ptr_slots else w for i, w in enumerate(c['args'])]
            if 'ret' in c and ret_ptr:
                c['ret'] = '(pointer)'
            out.append(c)
        return out

    def _fmt_call(self, e, sig, params, insight=False):
        """One hooked call as a line. insight: no raw addresses (this, pointer arguments): In sight names no memory
        of its own."""
        caller = e.get('caller')
        cs = self.sym.name_at(caller) if isinstance(caller, int) else str(caller)
        parts = []
        if insight and isinstance(e.get('own'), (list, tuple)) and len(e['own']) == 2:
            parts.append('object %d of player %d' % (e['own'][1], e['own'][0] + 1))
        elif 'ecx' in e and not insight:
            parts.append('this=%s' % e['ecx'])
        strs = e.get('strs') or {}
        for text, t, slot in params:
            words = e['args'][slot:slot + 2]
            if not words:
                break
            if insight and t.kind in ('ptr', 'ref') and str(slot) not in strs:
                parts.append('(pointer)')
                continue
            v = decode_arg(t, words)
            s = strs.get(str(slot))
            parts.append(v + (' "%s"' % s if s is not None else ''))
        out = '#%d f%d (%s)' % (e['i'], e.get('frame', -1), ', '.join(parts))
        if 'ret' in e:
            out += ' -> %s' % ('(pointer)' if insight and self._ret_is_pointer(sig) else e['ret'])
        return out + '  from ' + cs

    def op_count(self, fns, seconds=5):
        g = self._game()
        ids = {}
        f0 = g.rpc.status()['frames']
        for fn in fns:
            va, _sig = self._resolve_fn(fn)
            self.hook_seq += 1
            hid = 'c%d' % self.hook_seq
            g.rpc.hook(hid, va, self._inside_fn(va, {'count': True, 'ms': int(seconds * 1000)}))
            ids[hid] = (fn, va)
        time.sleep(seconds + 0.3)
        counts = g.rpc.hookcounts()
        frames = g.rpc.status()['frames'] - f0
        g.rpc.unhook('all')
        self._limit_now()                       # a switch while it counted that refuses count refuses the reply
        lines = ['%d sim frames in %.1f s' % (frames, seconds)]
        out = {}
        for hid, (fn, va) in ids.items():
            c = counts.get(hid, {}).get('calls', 0)
            out[fn] = c
            lines.append('  %-40s %8d calls%s' % (self.sym.name_at(va), c,
                                                  ('  %.2f per frame' % (c / frames)) if frames else ''))
        return {'counts': out, 'frames': frames, 'lines': lines}

    def op_hooks(self):
        g = self._game()
        c = g.rpc.hookcounts()
        live = {k: v for k, v in c.items() if not v['done']}
        return {'hooks': c, 'lines': ['%d active hooks' % len(live)] + ['  %s: %d calls' % (k, v['calls'])
                                                                      for k, v in live.items()]}

    def op_unhook(self, id='all'):
        n = self._game().rpc.unhook(id)
        return {'lines': ['removed %d hook(s)' % n]}

    # -- logs -----------------------------------------------------------------------------------
    def op_log(self, grep=None, tail=20, console=False):
        if not self.game:
            raise RuntimeError('no game this session')
        if console and self._limited():
            import sightlimits
            raise RuntimeError(sightlimits.refusal('log', "the console's lines name no writer, so they cannot be held "
                                                          'to what the player could see; console answers its own '
                                                          'commands'))
        kinds = ('console',) if console else ('log', 'agent-error', 'detached')
        getattr(self.game, 'drain', lambda t: True)(1.0)     # the game's messages still queued (Game._on_message)
        evs, _ = self.game.events_since(0, kinds)
        evs = [e for e in evs if e['type'] != 'log' or (e.get('text') or '').strip()]   # bare newlines
        hidden = 0
        if self._limited() and not console:
            # In sight: only lines from the writers classified as showing nothing of the other players; the count
            # is taken before grep, so a pattern cannot probe the hidden lines
            import sightlimits
            evs, hidden = sightlimits.filter_log(evs, sightlimits.class_of_function(self.sym))
        if grep:
            r = re.compile(grep, re.I)
            evs = [e for e in evs if r.search(e.get('text', '') or '')]
        sel = evs[-int(tail):] if tail else evs
        lines = ['%d %s lines%s' % (len(evs), 'console' if console else 'debug-output',
                                    ', last %d:' % len(sel) if len(sel) < len(evs) else ':')]
        if hidden:
            lines.append('  (%d line(s) hidden because Matrix Vision is off: it hides the game log, the command manager, script '
                         'output and any writer not classified)' % hidden)
        for e in sel:
            if e['type'] == 'detached':
                lines.append('  [detached: %s %s]' % (e.get('reason'), e.get('crash') or ''))
            elif e['type'] == 'agent-error':
                lines.append('  [agent error] ' + e.get('text', ''))
            else:
                text = ' '.join((e.get('text') or '').split())          # one line per entry
                lines.append('  f%s %s' % (e.get('frame', '?'), text[:200] + (' [...]' if len(text) > 200 else '')))
        return {'lines': lines}

    # -- writes (opt-in) ------------------------------------------------------------------------
    def op_set(self, path, value, allow_write=False):
        if not allow_write:
            raise RuntimeError('set changes game memory; pass --allow-write (the run is then marked altered)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (a memory write on one machine desyncs the others)')
        ctx = g.ctx()
        v = self._limit_target(g, path, 'set') if self._limited() else evaluate(ctx, path)
        t = v.t
        if t.kind == 'float':
            raw = struct.pack('<f' if t.size == 4 else '<d', float(value))
        elif t.kind in ('int', 'uint', 'char', 'bool', 'enum', 'wchar', 'ptr'):
            n = int(value, 0) if isinstance(value, str) else int(value)
            raw = (n & ((1 << (8 * t.size)) - 1)).to_bytes(t.size, 'little')
        else:
            raise ValueError('set handles numbers and pointers; %s is %s' % (path, t.name))
        old = format_value(ctx, v)[0]
        g.job('write', {'addr': v.addr, 'hex': raw.hex()}, 10000)
        g.altered.append('set %s = %s' % (path, value))
        return {'lines': ['before: ' + old, 'after:  ' + format_value(ctx, v)[0]]}

    def _limit_call(self, g, fn, va, sig, given):
        """In sight: call only a method of your own side's record, named by its path (this), with plain number
        arguments and no pointer coming back: -> the values with this as its address. Raises the refusal line."""
        import sightlimits
        t = self.types()
        name = self.sym.name_at(va).split('(')[0]
        if name not in sightlimits.D.CALL_METHODS:
            raise RuntimeError(sightlimits.refusal('call', '%s is not classified for Matrix Vision off (only %s): a method may '
                                                           "read the computer's planning or the other players"
                                                   % (name, ', '.join(sorted(sightlimits.D.CALL_METHODS)))))
        if sig.conv != 'thiscall' or sig.static:
            raise RuntimeError(sightlimits.refusal('call', '%s has no this to attribute; with Matrix Vision off call a method '
                                                           'of your own record, this named by its path' % fn))
        this = str(given[0]).strip() if given else ''
        if not this or re.fullmatch(r'[-+]?(0[xX][0-9a-fA-F]+|\d+)', this):
            raise RuntimeError(sightlimits.refusal('call', 'this must be a named path of your own side (such as '
                                                           'leaders.list[N]), not a number'))
        v = self._limit_target(g, this, 'call', record_ok=True)
        cls = name.rsplit('::', 1)[0]
        if v.t.kind != 'class' or not sightlimits.derives(t, v.t.cls, cls):
            raise RuntimeError(sightlimits.refusal('call', '%s is not a %s' % (this, cls)))
        for p in sig.params:
            if t.from_text(p).kind in ('ptr', 'ref'):
                raise RuntimeError(sightlimits.refusal('call', '%s takes a pointer (%s), which cannot be attributed'
                                                       % (fn, p)))
        if t.from_text(sig.ret).kind in ('ptr', 'ref'):
            raise RuntimeError(sightlimits.refusal('call', '%s returns a pointer, which cannot be attributed' % fn))
        return ['0x%X' % v.addr] + list(given[1:])

    def op_call(self, fn, values=None, allow_write=False):
        if not allow_write:
            raise RuntimeError('call runs game code; pass --allow-write (the run is then marked altered)')
        g = self._game()
        if g.rpc.status().get('mp'):
            raise RuntimeError('refused: this is a multiplayer game (game code run on one machine desyncs the others)')
        va, sig = self._resolve_fn(fn)
        if not sig:
            raise ValueError('no signature for %s; call needs a C++ function from the map' % fn)
        t = self.types()
        types, vals = [], []
        given = list(values or [])
        if self._limited():
            given = self._limit_call(g, fn, va, sig, given)
        if sig.conv in ('thiscall',) and not sig.static:
            types.append('pointer')
            vals.append(given.pop(0) if given else '0')
        for p in sig.params:
            ti = t.from_text(p)
            if not given:
                raise ValueError('%s needs %d argument(s): %s' % (fn, len(sig.params), ', '.join(sig.params)))
            gv = given.pop(0)
            if ti.kind == 'float':
                types.append('float' if ti.size == 4 else 'double')
                vals.append(float(gv))
            elif ti.kind in ('ptr', 'ref'):
                types.append('pointer')
                vals.append(gv)
            else:
                types.append('int' if ti.size <= 4 else 'int64')
                vals.append(int(gv, 0))
        rt = t.from_text(sig.ret)
        ret = 'void' if rt.kind == 'void' else 'float' if rt.kind == 'float' and rt.size == 4 else \
            'double' if rt.kind == 'float' else 'pointer' if rt.kind in ('ptr', 'ref') else 'int'
        conv = {'thiscall': 'thiscall', 'stdcall': 'stdcall', 'fastcall': 'fastcall'}.get(sig.conv, 'mscdecl')
        r = g.job('call', {'va': va, 'types': types, 'values': vals, 'ret': ret, 'conv': conv}, 10000)
        g.altered.append('call %s(%s)' % (fn, ', '.join(map(str, vals))))
        return {'ret': r['ret'], 'lines': ['%s -> %s' % (sig.text, r['ret'])]}


# -- server ---------------------------------------------------------------------------------------
class _YouShots:
    """The Recorder's ShotSource (youplay.py) over the capture DLL's shared memory (framebuf.FrameReader): the ring
    of small JPEGs (want / latest) and the full-size shot of the next drawn frame (png). The daemon keeps the ring's
    rate and quality while the Recorder runs, whatever the viewer asks (PlayOps._capture_want)."""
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


class _TypeNames:
    """events.format's world: type names by type index, read once per game (PlayOps.type_name)."""
    def __init__(self, d, g):
        self.d, self.g = d, g

    def type_name(self, i):
        return self.d.type_name(self.g, i)

    def tech_label(self, i, player):
        """A tech as player (from 1) sees it now (PlayOps.tech_label: the game's name for it in that player's age)."""
        return self.d.tech_label(self.g, i, player - 1)


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        d = self.server.daemon_obj
        for raw in self.rfile:
            try:
                req = json.loads(raw.decode('utf-8'))
            except ValueError:
                req = None
            if not isinstance(req, dict):
                rep = {'ok': False, 'error': 'bad request'}
            elif appmode.APP and not d.token_ok(req.get('token')):     # app mode: the port file's token
                rep = {'id': req.get('id'), 'ok': False, 'error': 'bad token'}
            else:
                rep = d.handle(req)
            try:
                self.wfile.write((json.dumps(rep) + '\n').encode('utf-8'))
                self.wfile.flush()
            except OSError:
                return              # the caller hung up before the answer (a cancelled call): nothing to tell it


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def _idle_watch(d):
    while True:
        time.sleep(30)
        if d.should_idle_exit(time.time()):     # app mode: never there
            d.exiting = True
            try:
                with d.life:
                    if d.game and d.game.needs_stop():
                        d.game.stop('idle timeout')
            finally:
                d.server.shutdown()
            return


def _single_instance():
    """The engine slot, a named mutex: its handle while this daemon holds it, None while another daemon does.
    The handle CreateMutexW gives for a mutex that exists already is closed at once: kept, it would hold the
    mutex alive after the other daemon exits, and slot.take could never get the slot."""
    import ctypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateMutexW(None, False, appmode.MUTEX)    # app mode: Local\rvdbg-daemon
    if not h:
        return None
    if ctypes.get_last_error() == 183:                   # ERROR_ALREADY_EXISTS
        k32.CloseHandle(h)
        return None
    return h


def _slot_log(line):      # app mode: the host logs the engine's stderr
    print(line, file=sys.stderr, flush=True)


def _write_port_file(path, port, http_port, token):     # app mode
    """The port file: port, http_port (the viewer's; 0 without one), pid, version and the token TCP requests
    carry in app mode. Written whole, so a reader (the host, a client) never sees half of it."""
    part = path.with_name(path.name + '.part')
    part.write_text(json.dumps({'port': port, 'http_port': http_port, 'pid': os.getpid(), 'version': VERSION,
                                'token': token}), encoding='utf-8')
    os.replace(part, path)


def serve():
    TMP.mkdir(parents=True, exist_ok=True)
    mutex = _single_instance()
    if mutex is None and appmode.APP:      # app mode: take the slot back from a standalone rondbg (slot.py)
        take_over = os.environ.get('RVDBG_TAKE_OVER', '').strip() == '1'     # the person pressed Restart engine
        mutex, why = slot.take(_single_instance, appmode.standalone_state() / 'port.json', take_over, _slot_log)
        if mutex is None:
            print('error: ' + why, file=sys.stderr, flush=True)     # the host's banner shows the sentence
            raise SystemExit(slot.BUSY_EXIT)
    if mutex is None:
        print('another rvdbg engine is running; exiting', file=sys.stderr)
        return
    appmode.use_state_tmp()     # app mode: Frida's temporary files in <state>\tmp, old ones deleted
    d = Daemon()
    if appmode.APP:     # app mode: the agent session the last hook named, read as it grows
        d.agent_use.load()
        d.agent_use.start()
    try:
        import viewer
        d.viewer = viewer.from_env(d).start()     # app mode: RVDBG_HTTP_PORT, and the host's secret
        VIEWER_FILE.write_text(json.dumps({'url': d.viewer.url, 'port': d.viewer.port, 'pid': os.getpid()}),
                               encoding='utf-8')
        if d.viewer.secret == '':                                                   # app mode
            _log('viewer: RVDBG_HTTP_SECRET is not set, so every HTTP request is refused')
    except Exception as e:      # the debugger works without its viewer
        print('viewer not started: %s' % e, file=sys.stderr)
    srv = _Server(('127.0.0.1', 0), _Handler)
    srv.daemon_obj = d
    d.server = srv
    _write_port_file(PORT_FILE, srv.server_address[1], d.viewer.port if d.viewer else 0, d.token)   # app mode
    threading.Thread(target=_idle_watch, args=(d,), daemon=True).start()
    try:
        srv.serve_forever(poll_interval=0.5)
    finally:
        try:
            with d.life:
                if d.game and d.game.needs_stop():
                    d.game.stop('daemon exit')
        finally:
            try:
                info = json.loads(PORT_FILE.read_text(encoding='utf-8'))
                if info.get('pid') == os.getpid():
                    PORT_FILE.unlink()
            except (OSError, ValueError):
                pass


if __name__ == '__main__':
    serve()
