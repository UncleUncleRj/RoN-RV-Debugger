"""rondbg daemon: holds the game session, answers JSON-line requests on 127.0.0.1.

Run by rondbg.py (detached), or by the RoN-RV-Debugger host. One daemon at a time (the mutex
Local\\rvdbg-daemon); the port file <state>\\port.json names it.
It exits after IDLE_S seconds without a request, stopping a game it started and restoring settings.

App mode (the host runs it): the host owns its lifetime, so there is no idle exit. Each start makes a token
for the port file, and a TCP request without it is refused. At start it puts back the settings a killed
program left (the restore marker of a game that has ended).

Daemon is the core: its state, the dispatch of requests (handle, dispatch) and what every reply to the agent carries.
Its ops come from the mixins it is built from, one job each: switchops, statusops, startops, newgameops, controlops,
eventops, talkops, allyops, recorderops, sessioninfoops, incidentops, waitops, hookops and inspectops (what they
share is in daemonutil), then the play ops: viewerops, lookops, inputops, interfaceops, modalops, sightops, infoops,
typeops, needops, playerops, unitops, groupops, mapops, planops (the standing orders; before orderops, whose hooks it
fills in), orderops, diplomacyops, buttonops and cameraops (their pure leader and setup-row arithmetic is in leaderdata), then
campaign.py's CampaignOps, boardops and playcheckops, and Code Mode's codeops (run_code: a program whose API calls
come back through dispatch), sweepops (seed sweeps: one battle over many map seeds, a background job) and
soloplayerops (the stand-alone players' runner).
"""
import hmac
import json
import os
import secrets
import socketserver
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agentuse  # noqa: E402  app mode: the agent session's model and tokens
import appmode  # noqa: E402  app mode
import winproc  # noqa: E402
from common import MAP, MARKER, PDB, PORT_FILE, TMP, VERSION  # noqa: E402  app mode: VERSION
from paths import PathError  # noqa: E402
from daemonutil import _log  # noqa: E402
from switchops import SwitchOps  # noqa: E402
from statusops import StatusOps  # noqa: E402
from startops import StartOps  # noqa: E402
from newgameops import NewGameOps  # noqa: E402
from controlops import ControlOps  # noqa: E402
from eventops import EventOps  # noqa: E402
from talkops import TalkOps  # noqa: E402
from soloplayerops import SoloPlayerOps  # noqa: E402
from allyops import AllyOps  # noqa: E402
from recorderops import RecorderOps  # noqa: E402
from sessioninfoops import SessionInfoOps  # noqa: E402
from incidentops import IncidentOps  # noqa: E402
from waitops import WaitOps  # noqa: E402
from hookops import HookOps  # noqa: E402
from inspectops import InspectOps  # noqa: E402
from boardops import BoardOps  # noqa: E402
from playcheckops import PlayCheckOps  # noqa: E402
from campaign import CampaignOps  # noqa: E402
from viewerops import ViewerOps  # noqa: E402
from lookops import LookOps  # noqa: E402
from inputops import InputOps  # noqa: E402
from interfaceops import InterfaceOps  # noqa: E402
from modalops import ModalOps  # noqa: E402
from sightops import SightOps  # noqa: E402
from infoops import InfoOps  # noqa: E402
from typeops import TypeOps  # noqa: E402
from needops import NeedOps  # noqa: E402
from playerops import PlayerOps  # noqa: E402
from unitops import UnitOps  # noqa: E402
from groupops import GroupOps  # noqa: E402
from citysiteops import CitySiteOps  # noqa: E402
from mapops import MapOps  # noqa: E402
from planops import PlanOps  # noqa: E402
from orderops import OrderOps  # noqa: E402
import orderturns  # noqa: E402
from diplomacyops import DiplomacyOps  # noqa: E402
from buttonops import ButtonOps  # noqa: E402
from cameraops import CameraOps  # noqa: E402
from codeops import CodeOps  # noqa: E402
from sweepops import SweepOps  # noqa: E402
import routines  # noqa: E402
import gametext  # noqa: E402
import rpclink  # noqa: E402  the game's link: does it answer?
import slot  # noqa: E402  app mode: the engine slot
from rules import FILTER_BUILT, HAND_OPS, HOOK_OPS, LIMITS_BUILT, by_hand, refusal, you_refusal  # noqa: E402
from settings import Backup  # noqa: E402
from symbols import Symbols  # noqa: E402
from talk import Inbox, message_lines, reminder_lines  # noqa: E402

IDLE_S = 3600
AGENT_SOURCES = ('cli', 'mcp')
VIEWER_FILE = TMP / 'viewer.json'


GAME_GONE = ('the game closed or restarted during this call (the person may have started a new game, restarted or '
             'ended this one): call status, then go on')
_GONE_CLASSES = ('InvalidOperationError', 'ProcessNotFoundError', 'TransportError')
_GONE_WORDS = ('script has been destroyed', 'script is destroyed', 'session is gone', 'process not found')


# what a `plan` call can bring besides notes for the next player
_PLAN_WORK = ('rules', 'orders', 'drop', 'undo', 'first', 'hold', 'sync', 'now', 'resync', 'reply', 'check', 'lesson')


def _only_notes(args):
    """Whether a `plan` call brings notes for the next player and nothing else."""
    return bool(args.get('notes')) and not any(args.get(k) not in (None, False, [], '') for k in _PLAN_WORK)


def game_gone(e):
    """A Frida error that only says the game process went away under the call (its script destroyed, the session
    detached): one plain line instead of a Python trace."""
    text = str(e).lower()
    return (type(e).__name__ in _GONE_CLASSES and any(w in text for w in _GONE_WORDS)) or \
        'script has been destroyed' in text


class Daemon(SwitchOps, StatusOps, StartOps, NewGameOps, ControlOps, EventOps, TalkOps, AllyOps, RecorderOps,
             SessionInfoOps, IncidentOps, WaitOps, HookOps, InspectOps,
             ViewerOps, LookOps, InputOps, InterfaceOps, ModalOps, SightOps, InfoOps, TypeOps, NeedOps, PlayerOps,
             UnitOps, GroupOps, MapOps, CitySiteOps, PlanOps, OrderOps, DiplomacyOps, ButtonOps, CameraOps,
             CampaignOps, BoardOps, PlayCheckOps, CodeOps, SweepOps, SoloPlayerOps):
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
        # last start from the window sent it; the session's LineGate (gamelines.py) throttles what reaches the game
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
        self._ev_drain_lock = threading.Lock()  # one drain of the event ring at a time (`events`, the Recorder's tick)
        self._ev_pending = []       # raw events the Recorder's tick drained, waiting for the agent's `events`
        self._ev_pending_dropped = 0
        self._ev_pending_rpc = None  # the game process they came from
        self._event_taps = []       # callables that get their own copy of each batch drained from the ring
        self._events_lost = 0       # events the ring dropped, over all drains
        self._code_lock = threading.Lock()  # one Code Mode program at a time (op_run_code)
        self._code_call = None      # the API path the running program's call is on, for the refusal of another
        self._code_plan = None      # the running program's (planclient.PlanClient, when its limit is, answers)
        self.memory = routines.Store(appmode.state_path('codemode'))     # Code Mode's saved routines and notes
        self._order_turns = orderturns.Turns()      # one order leaves at a time (order, army and the plan's)
        self._plan_init()
        self._sweep = None          # the seed sweep running now, or the last one (sweepops._Job)
        self._sweeps = {}           # every sweep of this engine run by id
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
        """True once IDLE_S seconds passed without a request. Never in app mode: the host owns the lifetime, nor while
        a seed sweep runs: its runs are requests that never pass through handle."""
        if appmode.APP:     # app mode
            return False
        if self._sweep is not None and not self._sweep.done.is_set():
            return False
        return now - self.last > IDLE_S

    def token_ok(self, token):      # app mode
        """True when a request's token is this start's (a constant-time compare)."""
        return hmac.compare_digest(str(token or '').encode('utf-8', 'replace'), self.token.encode('ascii'))

    def _load_types(self):
        """rise.pdb's class layouts (pdbtypes.py), loaded on a thread of their own at start (types waits for them)."""
        from pdbtypes import PdbTypes
        self._types = PdbTypes.load(PDB)
        self._types_ready.set()

    def types(self):
        """rise.pdb's class layouts, waited for up to 120 s while they still load."""
        if not self._types_ready.wait(120):
            raise RuntimeError('rise.pdb is still loading')
        return self._types

    def new_game(self):
        """A Game (or the factory's, in tests) with the daemon's callbacks on it; nothing is started here."""
        if self._game_factory:
            g = self._game_factory(self)
        else:
            from game import Game
            g = Game(self.sym, self.types)
        g.hub = self.hub
        g.on_gametext = self._on_gametext
        g.on_you = lambda ev, g=g: self._on_you(g, ev)      # the game's messages for the Recorder (every start)
        g.on_end = lambda why, g=g: self._you_game_ended(g, why)
        g.on_crash = lambda ev, g=g: self._on_crash_filter(ev, g)   # a crash before the game dies: dumped
        g.on_link = lambda rep, g=g: self._on_link(g, rep)          # the game stopped answering, or answers again
        return g

    # -- dispatch -------------------------------------------------------------------------------
    def handle(self, req):
        """One request {id, op, args}: dispatch, then a reply to the agent carries its messages (add_messages). A
        request refused before its op ran carries none. -> the reply {id, ok, data | error[, messages]}."""
        rep, source = self._dispatch(req)
        if source is None:
            return rep
        return self.add_messages((req.get('op') or '').replace('-', '_'), rep, source)

    def dispatch(self, req):
        """One request {id, op, args} without the reply's messages: op_<op> runs if the You gate and the switches let
        it (mode_of), then the action log, the event and Game text hooks follow. An op that makes calls of its own
        sends each through here, so the person's messages are added once, to its own reply. -> the reply
        {id, ok, data | error}."""
        return self._dispatch(req)[0]

    def _dispatch(self, req):
        """dispatch's work. -> (the reply, the request's source), the source None when the op did not run (an
        unknown op, the daemon exiting, a refusal)."""
        self.last = time.time()
        rid = req.get('id')
        op = (req.get('op') or '').replace('-', '_')
        fn = getattr(self, 'op_' + op, None)
        if fn is None:
            return {'id': rid, 'ok': False, 'error': 'unknown op %r' % req.get('op')}, None
        if self.exiting:
            # a request that reached a daemon on its way out (a "start" right after "shutdown")
            # would start a game that the exit then stops
            return {'id': rid, 'ok': False, 'error': 'the daemon is exiting; run the command again'}, None
        args = dict(req.get('args') or {})
        mode = 'run'
        self._tl.recheck = None                          # (op, args): a long op re-reads the switches (_limit_now)
        self._tl.by_hand = None                          # Hybrid: the mouse or keys during a match (rules.by_hand)
        self._tl.playing = False                         # mode_of: a match plays, or the CtW map is up
        self._tl.on_map = False                          # mode_of: the Conquer the World map is up (no battle)
        # Hybrid's reason for using the mouse or keys (why=): taken off before the op runs, kept in the action log
        hand_why = args.pop('why', None) if op in HAND_OPS + ('modal',) else None
        trusted = args.get('_source') in ('viewer', 'host') or (args.get('_source') == 'hook' and op in HOOK_OPS)
        if not trusted and self.you_playing() and \
                os.environ.get('RVDBG_YOU_DEV', '').strip() != '1':
            # You play: the person plays this game; the agent only reads and talks (rules.YOU_ALLOWED). The person's
            # own buttons and the app itself are not the agent (the source 'hook' only for HOOK_OPS). The agent's
            # own routes cannot claim them: the MCP adapter overwrites _source with 'mcp', the CLI sends none but
            # the hook's. RVDBG_YOU_DEV=1: the builder's live checks only (docs/developers.md)
            why = you_refusal(op, args)
            if why:
                return {'id': rid, 'ok': False, 'error': why}, None
        if args.get('_source') not in ('viewer', 'hook'):     # app mode: 'hook'
            # the switches limit the agent; the person's own viewer buttons (pause, speed, start) are not the agent,
            # nor is Claude Code's hook telling the window what the agent does, nor the stand-alone players' runner
            mode = self.mode_of(op, args)
            # 'filtered' and 'limited' ops without a built filter or limits fail closed: on In sight nothing is let
            # through that has not been made to keep to what the player could see (FILTER_BUILT: sight.py filters
            # them; LIMITS_BUILT: sightlimits.py limits them, the op checks what goes in and comes out)
            unbuilt = (mode == 'filtered' and op not in FILTER_BUILT) or (mode == 'limited' and op not in LIMITS_BUILT)
            if mode == 'refused' or unbuilt:
                return {'id': rid, 'ok': False, 'error': refusal(op, self.play_mode, self.sight, mode, args,
                                                                 on_map=self._tl.on_map)}, None
            self._tl.recheck = (op, args)
            if by_hand(op, args, self.play_mode, self._tl.playing):
                self._tl.by_hand = str(hand_why).strip() if hand_why not in (None, '') else 'no reason given'
        why = self._handover_refusal(op, args)
        if why:
            return {'id': rid, 'ok': False, 'error': why}, None
        self._tl.mode = mode                             # 'run' / 'filtered' / 'limited', for the op to read
        source = self.source = args.pop('_source', 'cli')   # 'mcp' from the MCP adapter; kept for the action log
        self._tl.quiet = False                           # set by an op whose failure is not an action
        if source in AGENT_SOURCES and (op in HAND_OPS or op == 'look'):
            self._camera_touched('agent')                # the plan's camera must not move under its hands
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
        return rep, source

    def add_messages(self, op, rep, source=None):
        """A reply to the agent (source in AGENT_SOURCES; None: this thread's request's) gets what it has not seen:
        the game's lines for the player, the board digest, the play check, the person's messages and the reminders
        of those not answered, the end of a seed sweep, the handover line. -> rep, with 'messages' when there are any."""
        if source is None:
            source = self.source
        if isinstance(rep.get('data'), dict) and rep['data'].get('pending'):
            return rep                  # a slice of a `plan` call that sleeps on: the agent never sees it
        if source in AGENT_SOURCES and op not in ('shutdown',):
            # what the game told the player since the last reply, then what the person wrote in the viewer
            lines = self._notice_lines(op, rep) if op != 'notices' else []
            if op not in ('board', 'notices'):
                lines += self._board_digest()        # what matters on the battlefield (docs/board.md, 3)
            if op not in ('board', 'notices', 'playcheck'):
                lines += self._play_check_lines()    # the play rules: 1:00, 3:00, 5:00 ... (docs/play-check.md)
            unread = self.inbox.take() if op != 'inbox' else []
            self._chat_names(unread)
            lines += message_lines(unread)
            # and what it read but has not answered comes back until it does
            if op != 'reply':
                fresh = {m['id'] for m in unread + list((rep.get('data') or {}).get('messages') or [])}
                lines += reminder_lines(self.inbox.remind(skip=fresh))
            lines += self._play_check_remind(op)     # a play check that named broken rules waits for its answer
            lines += self._sweep_lines()             # a seed sweep that ended: once
            lines += self._handover_lines()          # a player whose context grew large hands over to a fresh one
            self._player_model_feed()                # a player on another model than picked: the person is told
            if lines:
                rep['messages'] = lines
        return rep

    def _notice_lines(self, op, rep):
        """The game's lines for the player since the last reply. A `plan` answer leaves out those its report tells
        itself (gametext.report_tells), while a plan runs and can read the match."""
        entries, runner = self.notices.drain(), self._plan_live()
        if op == 'plan' and rep.get('ok') and runner is not None and not runner.failing and not self._plan_blind():
            entries = [e for e in entries if not gametext.report_tells(e)]
        return gametext.notice_lines(entries)

    def _handover_lines(self):
        """'HANDOVER: ...' once the playing ron-player's context passes its limit (agentuse.py; again as it grows): it
        ends, and a fresh player goes on from its notes, so a long match does not re-read an ever longer history each
        turn (docs/design.md, "What the player costs"). The line states what the meter read and names the player's own
        rule: an order inside a tool's reply is what a careful model refuses."""
        try:
            due = self.agent_use.handover_due()
        except Exception:
            return []
        if not due:
            return []
        return ['HANDOVER: your context is %dk tokens (limit %dk). The rule "Handover" of your own sheet applies: you '
                'end with the one word HANDOVER, and a fresh player takes the running match over from your notes.'
                % (due[0] // 1000, due[1] // 1000)]

    def _handover_refusal(self, op, args):
        """Why a turn or a program is not taken: its player was asked to hand over and plays on (agentuse.overdue).
        A stand-alone player is ended by its runner; a subagent of the main session only ends itself, so the
        engine stops working for it. None for everything else, a handshake (a new player: the meter is told) and
        a `plan` call that only brings notes included."""
        if op not in ('plan', 'run_code') or args.get('_source', 'cli') not in AGENT_SOURCES:
            return None
        try:
            if op == 'plan' and args.get('handshake') not in (None, False):
                self.agent_use.new_player()
                return None
            due = self.agent_use.overdue() if self._tl.playing else None
        except Exception:
            return None
        if not isinstance(due, tuple) or (op == 'plan' and (args.get('cont') or _only_notes(args))):
            return None
        return ('HANDOVER: this player\'s context is %dk tokens and it was asked to hand over at %dk. The engine takes '
                'no more turns or programs from it. The rule "Handover" of the player\'s sheet applies: it ends with '
                'the one word HANDOVER, and a fresh player takes the running match over from its notes.'
                % (due[0] // 1000, due[1] // 1000))

    def _player_model_feed(self):
        """A line in the viewer's feed, once per player, when it runs on another model than the one picked in the
        window (the main session runs on the picked one, so its model stands for the choice)."""
        try:
            pair = self.agent_use.model_mismatch()
            if pair:
                line = 'The player runs on %s, not the %s picked here' % pair
                self.actions.record('engine', 'player_model', {'text': line}, {'lines': [line]}, 0, self._frame_now())
        except Exception as e:                  # the line is for the feed: the agent's reply goes out without it
            _log("the player's model could not be told: %s: %s" % (type(e).__name__, e))

    def _game(self):
        """The running game that answers calls; RuntimeError without one."""
        if not self.game or not self.game.alive() or not self.game.rpc:
            raise RuntimeError('no game: run "start" or "attach" first')
        return self.game

    def _on_link(self, g, rep):
        """The game stopped answering the engine (rep: rpclink's report, with its thread dump) or answers again (None):
        a line in the action feed, so the person sees why calls fail, not only that the game is disconnected."""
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

    def op_agent_event(self, kind, message='', transcript=None, session=None):     # app mode
        """What Claude Code is doing, from its hooks (rvdbg agent-event): the window opens the agent's pane when
        the agent waits for the person. It only goes to the window's event stream, and a hook is not the agent,
        so the person's messages stay unread for the agent. transcript/session (every hook has them): the session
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
        """The game's frame now, or None (no game, or it does not answer)."""
        try:
            if self.game and self.game.rpc and self.game.alive():
                return self.game.rpc.status().get('frame')
        except Exception:
            pass
        return None


# -- server ---------------------------------------------------------------------------------------
class _Handler(socketserver.StreamRequestHandler):
    """One TCP client: a JSON line per request, the daemon's reply as a JSON line each."""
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
    """Every 30 s: once the daemon has been idle IDLE_S (never in app mode), stop the game it runs and end the
    server."""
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


_slot_log = _log           # app mode: the host logs the engine's stderr


def _write_port_file(path, port, http_port, token):     # app mode
    """The port file: port, http_port (the viewer's; 0 without one), pid, version and the token TCP requests
    carry in app mode. Written whole, so a reader (the host, a client) never sees half of it."""
    part = path.with_name(path.name + '.part')
    part.write_text(json.dumps({'port': port, 'http_port': http_port, 'pid': os.getpid(), 'version': VERSION,
                                'token': token}), encoding='utf-8')
    os.replace(part, path)


def serve():
    """The daemon process: take the engine slot, start the viewer, write the port file and answer requests until
    shutdown; then stop the game it runs and remove the port file if it is still this process's."""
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
