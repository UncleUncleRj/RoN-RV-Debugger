"""One game process under Frida: start (with test settings) or attach, events, stop and restore."""
import collections
import json
import os
import queue
import shutil
import sys
import threading
import time
from pathlib import Path

import frida

import gamefind
import rpclink
import winproc
from common import (AGENT_SYMBOLS, AUTOMATION_FLAG_VA, BACKUP_DIR, CONSOLE_LIST_FIELDS, D3DGL_IMAGE, D3DGL_MAP,
                    D3DGL_ORIGINAL, D3DGL_SYMBOLS, EXE, GAME, HERE, MARKER, MP_FLAG, STOCK_SHA256, TMP, USER_DIR,
                    exe_variant, runs_root, sha256_file)
from paths import Ctx
from rules import classify_start
from settings import (DEFAULT_SIZE, QUIET_RISE2, RECORD_DIR_KEY, RISE2_SECTION, RONDBG_OWNS, Backup, parse_size,
                      autostart, diff, get_ini, ini_value, listing, new_run_dir, rondbg_owner, set_ini)
from symbols import Symbols

# The Frida script loaded into the game: the files of hooks/, joined in this order by agent_source.
AGENT_DIR = HERE / 'hooks'
AGENT_PARTS = ('state', 'jobs', 'headless', 'input', 'revived-play', 'input-hooks', 'capture', 'probes',
               'battle-teams', 'you-play', 'mod-list', 'quit-guard', 'rpc-exports', 'tiles', 'sight', 'events',
               'orders', 'buttons', 'diplomacy', 'game-text', 'errors-on-screen', 'campaign', 'deferred-calls')


def agent_source(folder=AGENT_DIR):
    """The Frida script: hooks/<name>.js for each name of AGENT_PARTS, in that order, each after a
    '// file: hooks/<name>.js' line. One script, one scope: a part may use what any other part declares."""
    parts = []
    for name in AGENT_PARTS:
        text = (folder / (name + '.js')).read_text(encoding='utf-8')
        if not text.endswith('\n'):
            text += '\n'
        parts.append('// file: hooks/' + name + '.js\n' + text)
    return ''.join(parts)


AGENT_SRC = agent_source()
OUR_FILES = ('rise2.ini', 'autostart.ini', 'rise.ini')
_D3DGL = {}
FOREIGN_GAME = ('Rise of Nations is already running (pid %d) and this program did not start it. Close it first '
                '(in Task Manager if you cannot see its window).')
PLAY_LINE = 'play: pressed PLAY (RON Revived)'
MODS_EVERY_S = 10     # how often the loaded DLLs are listed again (the plugin loader loads them at start)
RECORD_CLOSE_WAIT_S = 8   # stop: the recording's close (a 5 s job) waited for at most this, answered or not
DETACH_WAIT_S = 5         # stop of an attached game: unloading the script waited for at most this
PLAYERS = ('agent', 'you')       # who plays a started game (docs/you-play.md)
# You play: what hooks/you-play.js hooks in the person's game (docs/you-play.md)
YOU_RECORD_TEST = 0x0058473A     # Game::run+0x1AA: test dword ptr [0xECD064], 0x1000000 (Record games), before the
                                 # recording check; LoadGame::load_game's own test runs inside the same window
YOU_PREFS = 0x00ECD064           # player_profile+0x34: PlayerProfile::prefs (PlayerPrefs::prefs, int)
YOU_RECORD_BIT = 0x1000000       # the profile option "Record games"
YOU_PROCESS = 0x0094A700         # CommandPackage::process(Command *) -> the command's length; package +4 play
YOU_REPORT = 0x00A2E550          # Error::report(int, String const &msg, int, String const &, uchar *, int level)
YOU_CONSOLE_REF = 0x00C06210     # MiscAccess::console (a pointer); Console +0x2A0 play: the local seat
YOU_CONSOLE_PLAY = 0x2A0
YOU_RECORD_GAME = 0x00E8F7A8     # record_game (RecordGame), rise_z.map ?record_game@@3URecordGame@@A
YOU_RECORD_CLOSE = 0x00953990    # RecordGame::close(void): finalize (gzip) and close the recording, as Game::run does
                                 # on record_game at every match end (0x00585A64, 0x00585B4C)
YOU_PROFILE_SAVE = 0x005D1340    # PlayerProfile::save(void), rise_z.map ?save@PlayerProfile@@QAEHXZ: writes prefs
                                 # (+0x34); 31 callers (setup screens, saves, options), any of which may run while the
                                 # forced bit is set: hooks/you-play.js takes it out for the save, puts it back after
YOU_GAP_MS = 250                 # a gap between two drawn frames longer than this, while active in a match
YOU_WAIT_FLAG = 0x00EA5148       # CommandManager::message_set (+0x151E8 of command_manager, 0x00E8FF60): 1 while a
                                 # multiplayer turn waits for another player's commands and the game shows "Waiting on
                                 # <player>" (CommandManager::process_turn sets it after 1 s, 0x0093F744; clears it when
                                 # the turn runs, 0x0093FB59)
_SPAWNED = set()       # every game pid this engine started (pruned to the running ones at each check)


def crash_reply(id_):
    """The reply that releases a crash-filter's waiting thread: its own message type per id (hooks/probes.js crashCatch
    waits on recv('crash-dumped-' + id)), so two threads crashing at once never take each other's reply."""
    return {'type': 'crash-dumped-%s' % id_, 'id': id_}


def ini_path(path):
    """A path as set_ini takes it for rise.ini (the game reads it in the system's ANSI code page): the path itself,
    else its 8.3 short form, else None when neither can be written in that code page."""
    for text in (str(path), winproc.short_path(path)):
        if text:
            try:
                return ini_value(text)
            except UnicodeEncodeError:
                continue
    return None


def d3dgl_offsets():
    """{key: offset from d3dgl.dll's load address} for D3DGL_SYMBOLS, from the renderer's map (cached)."""
    if not _D3DGL:
        sym = Symbols.load(D3DGL_MAP)
        for k, name in D3DGL_SYMBOLS.items():
            _D3DGL[k] = sym.addr(name) - D3DGL_IMAGE
    return dict(_D3DGL)


def d3dgl_cfg():
    """What the agent needs to find and check the renderer's flag and its two readers."""
    return {'off': d3dgl_offsets(), 'orig': {k: [o, b] for k, (o, b) in D3DGL_ORIGINAL.items()}}


def cap_dll():
    """The capture DLL, when it is built (capture/build.ps1); without it there are no pictures."""
    p = HERE / 'capture' / 'build' / 'rondbg_cap.dll'
    return str(p) if p.exists() else None


def auto_play():
    """RVDBG_AUTO_PLAY: '0' leaves RON Revived's PLAY button to the agent (it presses Enter itself); unset or
    anything else lets the engine press it at each match start of a headless run (hooks/revived-play.js)."""
    return os.environ.get('RVDBG_AUTO_PLAY', '1').strip() != '0'


def revived_winmm():
    """True when the older RON Revived build (winmm.dll and ron_camera.ini in the game folder) is there: its PLAY
    wait runs in that winmm.dll, so hooks/revived-play.js answers it there too (cfg revivedWinmm)."""
    return gamefind.revived_winmm(GAME) is not None


def game_pids():
    """The pids of every running riseofnations.exe."""
    return [p.pid for p in frida.get_local_device().enumerate_processes() if p.name.lower() == 'riseofnations.exe']


def coexistence_guard(foreign=True):
    """One-way coexistence (upstream rondbg cannot see this engine): refuse while rondbg's restore marker names a
    running game, since that engine owns the game's settings, and, unless `foreign` is False (attach), while a
    riseofnations.exe runs that this engine did not start. Runs before any backup or restore. (A game an earlier
    engine of this program left is ended when the engine starts: daemon.Daemon._recover_settings.)"""
    if rondbg_owner(winproc.game_running, exclude=TMP):     # its marker names its game: a reused pid is no game
        raise RuntimeError(RONDBG_OWNS)
    if foreign:
        running = game_pids()
        _SPAWNED.intersection_update(running)
        for pid in running:
            if pid not in _SPAWNED:
                raise RuntimeError(FOREIGN_GAME % pid)


def current_variant():
    digest = sha256_file(EXE)
    return digest, ('stock' if digest == STOCK_SHA256 else exe_variant(EXE.read_bytes()))


class Game:
    def __init__(self, sym, types_fn):
        self.sym = sym
        self._types_fn = types_fn
        self.dev = frida.get_local_device()
        self.pid = None
        self.session = None
        self.script = None
        self.rpc = None
        self.base = None
        self.size = None
        self.run = None
        self.backup = None
        self.before = None
        self.info = {}
        self.owned = False
        self.altered = []
        self.events = collections.deque(maxlen=50000)
        self.cond = threading.Condition()
        self.lock = threading.RLock()
        self._finalized = False
        self._starting = False
        self._stopping = None             # why we are closing the game (stop, finalize): its exit is no crash
        self._events_file = None
        self.mute_host = False
        self.audio_hooks = False
        self.player = 'agent'            # who plays (start's player); 'you': the person (docs/you-play.md)
        self.recording = False
        self.on_you = None               # the daemon's: the game's messages for the session's Recorder (_tell_you)
        self.on_end = None               # the daemon's: called once with finalize's why
        self.on_crash = None             # the daemon's: a crash before the game dies (crash-filter); returns at once
        self.on_link = None              # the daemon's: the link found dead (the report, with its dump), None: it answers
        self.link = None                 # rpclink.Watch while the agent script is loaded: does the game answer?
        self._init_messages()

    def _init_messages(self):
        """Frida's message thread only queues (_on_message); one worker handles the messages in order."""
        self._msgq = queue.SimpleQueue()
        self._msg_cond = threading.Condition()
        self._msg_in = 0                 # messages queued
        self._msg_done = 0               # messages handled
        self._msg_worker = None

    @property
    def types(self):
        return self._types_fn()

    # -- agent plumbing ---------------------------------------------------------------------------
    def agent_cfg(self):
        va = {k: self.sym.addr(v) for k, v in AGENT_SYMBOLS.items()}
        t = self.types
        sem = t.member('TurnControl', 'semaphore')               # BitMask<8>; its byte array holds bit 0
        off = {'frame': t.member('Game', 'frame').offset, 'playing': t.member('Game', 'playing').offset,
               'pause': sem.offset + t.member('BitMask<8>', 'ptr').offset,
               'speed': t.member('TurnControl', 'speed').offset,           # 0 Very Slow .. 3 Fast (4 replays)
               # the setup's option bytes, GameInfo::data in Game::info (gamekind.py)
               'options': t.member('Game', 'info').offset + t.member('GameInfo', 'data').offset}
        cons = {k: t.member(c, m).offset for k, (c, m) in CONSOLE_LIST_FIELDS.items()}
        cfg = {'va': va, 'off': off, 'cons': cons, 'mp': list(MP_FLAG), 'automation': AUTOMATION_FLAG_VA,
               'budgetMs': 2, 'd3dgl': d3dgl_cfg(), 'capDll': cap_dll(),
               'muteHost': self.mute_host, 'audioHooks': self.audio_hooks, 'autoPlay': auto_play(),
               'revivedWinmm': revived_winmm()}
        if getattr(self, 'owned', False):     # every start is a debug session (docs/debug-sessions.md); not an attach
            cfg['you'] = self.you_cfg()
        return cfg

    def you_cfg(self):
        """What the You play hooks cover (hooks/you-play.js; docs/you-play.md): the forced recording (recordForce: the
        person wants Recording; the profile's Record games bit is set in memory only, around Game::run's test, and put
        back at the first Game::loop; PlayerProfile::save never writes it), the command, error-report and message-box
        hooks, focus, draw gaps, pause, speed, the match and a multiplayer turn waiting for another player
        (waitFlag). Every start has them (docs/debug-sessions.md): player
        says who plays; headless: the message boxes' one replacement (hooks/headless.js boxHooks) is already on,
        answering every box; in a visible game youInstall puts it on: boxes during a match answered, at the menus
        shown."""
        from events import OBJECTS_REF
        return {'player': getattr(self, 'player', 'agent'),
                'headless': bool((getattr(self, 'headless', None) or {}).get('on')),
                'recordForce': bool(getattr(self, 'recording', False)), 'recordTest': YOU_RECORD_TEST,
                'prefs': YOU_PREFS, 'recordBit': YOU_RECORD_BIT, 'profileSave': YOU_PROFILE_SAVE,
                'process': YOU_PROCESS, 'report': YOU_REPORT,
                'consoleRef': YOU_CONSOLE_REF, 'consolePlay': YOU_CONSOLE_PLAY, 'objectsRef': OBJECTS_REF,
                'gapMs': YOU_GAP_MS, 'recordGame': YOU_RECORD_GAME, 'recordClose': YOU_RECORD_CLOSE,
                'waitFlag': YOU_WAIT_FLAG}

    # -- the agent's messages: queued on Frida's thread, handled by one worker ------------------------------------
    def _on_message(self, msg, data):
        """Frida's message thread: the message is queued, never handled here. That thread also delivers every RPC
        reply, so a handler that waited here (for a lock another thread held across a call to the game) hung every
        call to the game while the game ran on (run 2026-12-10-010: the Recorder's tick held its lock across the
        status line's calls, a notice's handler waited for that lock)."""
        self._queue_message(('message', msg, data))

    def _queue_message(self, item):
        with self._msg_cond:
            self._msg_in += 1
            if self._msg_worker is None:
                self._msg_worker = threading.Thread(target=self._message_loop, name='game messages', daemon=True)
                self._msg_worker.start()
            self._msgq.put(item)

    def _message_loop(self):
        while True:
            item = self._msgq.get()
            if item is None:                       # finalize's: the worker ends unless more came after it
                with self._msg_cond:
                    if self._msgq.empty():
                        self._msg_worker = None
                        return
                continue
            try:
                if item[0] == 'detached':
                    self._handle_detached(item[1], *item[2])
                else:
                    self._handle_message(item[1], item[2])
            except Exception as e:                 # one message's failure never stops the rest
                print('game messages: %s: %s' % (type(e).__name__, e), file=sys.stderr, flush=True)
            finally:
                with self._msg_cond:
                    self._msg_done += 1
                    self._msg_cond.notify_all()

    def drain(self, timeout=2.0):
        """Wait until every message queued so far is handled (a reader of events the game has just sent); False
        when the time ran out first. Never from the worker itself."""
        end = time.time() + timeout
        with self._msg_cond:
            target = self._msg_in
            while self._msg_done < target:
                left = end - time.time()
                if left <= 0:
                    return False
                self._msg_cond.wait(left)
        return True

    def _handle_message(self, msg, _data):
        if msg.get('type') == 'send':
            ev = msg['payload']
        else:
            ev = {'type': 'agent-error', 'text': msg.get('description', ''), 'stack': msg.get('stack', '')[:2000]}
        ev['t'] = round(time.time(), 3)
        if ev.get('type') == 'gametext':
            # the game's text for the player and other players' chat (gametext.py): the daemon keeps and records them
            cb = getattr(self, 'on_gametext', None)
            if cb:
                try:
                    cb(ev)
                except Exception:
                    pass
            return
        if ev.get('type') == 'crash-filter':
            # hooks/probes.js crashCatch: the faulting thread waits in UnhandledExceptionFilter for crash-dumped. This
            # is the message worker, which every later message waits for: on_crash hands the dump to a thread of its own
            # and returns. Nobody to dump it: the game goes on at once.
            self._write_event(ev)
            cb = getattr(self, 'on_crash', None)
            try:
                if cb is None:
                    raise LookupError('no crash handler')
                cb(ev)
            except Exception:
                self.post(crash_reply(ev.get('id')))
            return
        if ev.get('type') == 'you':
            # You play (hooks/you-play.js): the Recorder's (on_you), and events.jsonl; never the agent's ring
            self._tell_you(ev)
            self._write_event(ev)
            return
        hub = getattr(self, 'hub', None)
        if ev.get('type') == 'play':
            # the agent pressed RON Revived's PLAY: a line of the game's log, and an entry in the action feed
            ev = {'type': 'log', 'src': 'H', 'frame': ev.get('frame'), 'text': PLAY_LINE, 'play': True, 't': ev['t']}
            if hub:
                hub.publish({'type': 'action', 't': ev['t'], 'frame': ev['frame'], 'source': 'engine', 'op': 'play',
                             'args': {}, 'result': {'lines': [PLAY_LINE]}, 'ms': 0})
        if hub and ev.get('type') in ('log', 'popup', 'console', 'agent-error', 'detached'):
            hub.publish(ev)
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()
        self._write_event(ev)
        if ev.get('type') in ('log', 'popup'):
            self._tell_you(ev)

    def _tell_you(self, ev):
        """on_you (the daemon's, for the session's Recorder: every start, whoever plays) gets every 'you' message and
        the 'log', 'popup' and 'detached' events; a failing callback never stops the message flow."""
        cb = getattr(self, 'on_you', None)
        if cb:
            try:
                cb(ev)
            except Exception:
                pass

    def _write_event(self, ev):
        if self._events_file:
            try:
                with open(self._events_file, 'a', encoding='utf-8', newline='\r\n') as f:
                    f.write(json.dumps(ev, default=str) + '\n')
            except OSError:
                pass

    def _on_detached(self, pid, *args):
        """Frida's thread: queued behind the messages before it, like them (_on_message)."""
        self._queue_message(('detached', pid, args))

    def _handle_detached(self, pid, *args):
        # frida's Python binding passed a Session object where the reason text was expected (17.x):
        # take the reason text wherever it is, and the crash report as text. A detach event that
        # could not be written killed the daemon, and the daemon's exit took the game down (2026-11-25).
        reason = next((a for a in args if isinstance(a, str)), str(args[0]) if args else '?')
        crash = next((a for a in args if a is not None and 'crash' in type(a).__name__.lower()), None)
        ev = {'type': 'detached', 'pid': pid, 'reason': reason, 'crash': str(crash) if crash else None,
              't': time.time()}
        if pid == self.pid and self._stopping:
            ev['stopping'] = str(self._stopping)      # we closed it (End, Restart, a new start): not a crash
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()
        self._write_event(ev)
        if pid == self.pid:
            self._tell_you(ev)
        if pid == self.pid and not self._starting and reason in ('process-terminated', 'process-replaced'):
            threading.Thread(target=self.finalize, args=('game exited: ' + reason,), daemon=True).start()

    def _load_agent(self, pid):
        self.session = self.dev.attach(pid)
        self.session.on('detached', lambda *args, pid=pid: self._on_detached(pid, *args))
        self.script = self.session.create_script(AGENT_SRC)
        self.script.on('message', self._on_message)
        self.script.load()
        self.link = rpclink.Watch(on_dead=self._link_dead, on_alive=self._link_alive)
        self.rpc = rpclink.Calls(self.script.exports_sync, self.link)
        threading.Thread(target=self._link_watch, args=(self.link, self.rpc), name='game link watch',
                         daemon=True).start()

    # -- does the game answer? (rpclink.py) ---------------------------------------------------------------------
    def link_dead(self):
        return bool(self.link and self.link.dead())

    def link_state(self):
        """None while the game answers the engine, else {'dead': True, 'silent_s': seconds without a reply}."""
        return self.link.state() if self.link else None

    def _link_watch(self, link, calls):
        while self.link is link and not self._finalized:
            time.sleep(rpclink.CHECK_S)
            if self.link is not link:
                return
            link.check()
            if link.probe_due():
                threading.Thread(target=self._link_probe, args=(calls,), name='game link probe', daemon=True).start()

    @staticmethod
    def _link_probe(calls):
        try:
            calls.probe()
        except Exception:
            pass

    def _link_dead(self, rep):
        """The link was found dead: every thread's stack in hang-<time>.txt (the run folder), a line for the host's
        log, an event, and the daemon told (the action feed, the window)."""
        lines = rpclink.dump_lines(rep)
        path = None
        try:
            path = Path(self.run or TMP) / ('hang-%s.txt' % time.strftime('%H%M%S'))
            path.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\r\n')
        except OSError:
            path = None
        rep = dict(rep, dump=str(path) if path else None)
        self.info['link_dead'] = {'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'silent_s': rep['silent_s'],
                                  'dump': rep['dump']}
        print('hang: %s; thread dump: %s' % (rpclink.dead_text(rep['silent_s']), rep['dump'] or 'not written'),
              file=sys.stderr, flush=True)
        self._write_event({'type': 'link-dead', 'silent_s': rep['silent_s'], 'late': rep['late'],
                           'dump': rep['dump'], 't': round(time.time(), 3)})
        cb = self.on_link
        if cb:
            cb(rep)

    def _link_alive(self):
        print('hang over: the game answers the engine again', file=sys.stderr, flush=True)
        self._write_event({'type': 'link-alive', 't': round(time.time(), 3)})
        cb = self.on_link
        if cb:
            cb(None)

    @staticmethod
    def _bounded(fn, timeout_s):
        """fn() on a thread of its own, waited for at most timeout_s: (True, its result) or (False, None). A call to a
        game that stopped answering never returns, and the stop path must go on without it."""
        box = {}

        def run():
            try:
                box['r'] = fn()
            except Exception as e:
                box['e'] = e
        t = threading.Thread(target=run, name='bounded call', daemon=True)
        t.start()
        t.join(timeout_s)
        if t.is_alive():
            return False, None
        if 'e' in box:
            raise box['e']
        return True, box.get('r')

    def post(self, msg):
        """A message to the agent script (its recv); False when there is no script or the post failed."""
        sc = self.script
        if sc is None:
            return False
        try:
            sc.post(msg)
            return True
        except Exception:
            return False

    # -- lifecycle --------------------------------------------------------------------------------
    def alive(self):
        return winproc.alive(self.pid)

    def needs_stop(self):
        """True while stop() still has work: a started game not yet finalized (even if its process has
        just exited), or an attached game we are still attached to."""
        if self.owned:
            return not self._finalized
        return self.rpc is not None and self.alive()

    def start(self, autostart_on=False, overrides=None, switches=None, steam=False, loud=False, logs=False,
              reveal=False, deadline=30, early_hooks=None, loads=False, headless=True, draw=True,
              activation='pointer', size=DEFAULT_SIZE, next_game=None, teams=None, player='agent', recording=True):
        """player 'you' (docs/you-play.md): the person plays in the game's own window, with their own rise2.ini display
        and sound settings and their own mouse and keyboard; the game's logs are on (rise.ini AllowLogs), and with
        recording the game records into the run's recording\\ folder (rise.ini RecordGameDirectory; hooks/you-play.js
        forces the profile's Record games option in memory only).
        Every start is a debug session (docs/debug-sessions.md): whoever plays, the logs are on and recording applies
        (the agent's games too); rise.ini gets back only the start's two keys, as for You."""
        if player not in PLAYERS:
            raise ValueError('player must be one of %s' % ', '.join(PLAYERS))
        self.player = player
        self.recording = bool(recording)
        you = player == 'you'
        logs = True                         # every start (the logs argument stays for old callers)
        self._early_hooks = early_hooks or []
        self._teams = dict(teams or {})     # {slot: team byte}: written as the match starts (hooks/battle-teams.js)
        self._next_game = next_game          # a game type for the menu loop to start at once (rpc early's nextGame)
        self.size_wh = parse_size(size)
        if activation not in ('pointer', 'patch'):
            raise ValueError('activation must be pointer or patch')
        # a loud run and the person's own game have their own window and focus: never headless
        self.headless = {'on': bool(headless and not loud and not you), 'draw': bool(draw), 'activation': activation}
        with self.lock:
            coexistence_guard()
            # an earlier run's leftovers; raises if that run's game is still running
            recovered = Backup.recover(MARKER, is_running=winproc.game_running)
            digest, variant = current_variant()
            self.exe_variant = variant
            if variant is None:
                raise RuntimeError('refusing %s: SHA-256 %s is neither the stock exe nor the stock exe with '
                                   'the 4 GB flag' % (EXE, digest))
            self.run = new_run_dir(runs_root())
            self._events_file = self.run / 'events.jsonl'
            self.owned = True
            self._finalized = False
            self._stopping = None
            self.before = listing(USER_DIR)
            # what the game itself writes during the run (options into rise2.ini and rise.ini) stays; only what the
            # start wrote is put back: rise2.ini when it writes any (always for the agent, for You only with
            # reveal), and in rise.ini only its two keys (every start turns the logs on)
            names = (['rise2.ini'] if reveal or not you else []) + ['autostart.ini']
            keys = {'rise.ini': (RISE2_SECTION, ['AllowLogs', RECORD_DIR_KEY])}
            self.backup = Backup(USER_DIR, MARKER, BACKUP_DIR)
            self.backup.save(names, run=str(self.run), keys=keys)
            self._starting = True
            try:
                return self._start_after_backup(names, digest, recovered, autostart_on, overrides, switches,
                                                steam, loud, logs, reveal, deadline, loads)
            except Exception as e:
                self._starting = False
                self.finalize('start error: %s' % e)
                raise
            finally:
                self._starting = False

    def _start_after_backup(self, names, digest, recovered, autostart_on, overrides, switches, steam, loud,
                            logs, reveal, deadline, loads=False):
        with self.lock:
            for n in names:
                if (BACKUP_DIR / n).exists() and (USER_DIR / n).exists():
                    shutil.copy2(BACKUP_DIR / n, self.run / ('original-' + n))
            dll = cap_dll()
            draw = self.headless['draw']
            you = self.player == 'you'
            # the person's own game: their speakers, their settings; no sound for the viewer (the You card shows no
            # picture or sound)
            self.mute_host = not (loud or you)
            self.audio_hooks = bool((draw or loud) and dll and not you)
            keys = {} if (loud or you) else dict(QUIET_RISE2)
            if not (loud or you):
                keys['Windowed Width'], keys['Windowed Height'] = (str(v) for v in self.size_wh)
                # Enable in-game sound when the capture DLL can intercept and silence WASAPI on the host PC;
                # --no-draw speed benchmarks and runs without the DLL keep Sound Enabled=0.
                keys['Sound Enabled'] = '1' if (draw and dll) else '0'
            if not you:                         # the person's intro movies stay as they have them
                keys['SkipIntroMovies'] = '1'
            if reveal:
                keys['StartReveal'] = '1'
            if keys:                            # a You start without reveal leaves rise2.ini as it is
                r2 = (USER_DIR / 'rise2.ini').read_bytes()
                for k, v in keys.items():
                    r2 = set_ini(r2, RISE2_SECTION, k, v)
                self.backup.write('rise2.ini', r2)
            ap = USER_DIR / 'autostart.ini'
            if autostart_on:
                base = ap.read_bytes() if ap.exists() else b'[CONTROL]\r\nUSESECTION=DEFAULT\r\n[DEFAULT]\r\n'
                self.backup.write('autostart.ini', autostart(base, overrides or {}))
            elif ap.exists() and get_ini(ap.read_bytes(), 'CONTROL', 'USEAUTOSTART') not in (None, '0'):
                self.backup.write('autostart.ini', set_ini(ap.read_bytes(), 'CONTROL', 'USEAUTOSTART', '0'))
            record_dir, record_note = None, None
            if logs:
                ri = USER_DIR / 'rise.ini'
                data = ri.read_bytes() if ri.exists() else b''
                data = set_ini(data, RISE2_SECTION, 'AllowLogs', '1')
                if self.recording:
                    # the game's recordings of this run go into the run folder (PlayerProfile::
                    # get_record_game_directory: the key replaces Documents\My Games\Rise of Nations\Recorded Games,
                    # no trailing backslash, made with _wmkdir)
                    record_dir = self.run / 'recording'
                    record_dir.mkdir(parents=True, exist_ok=True)
                    value = ini_path(record_dir)
                    if value is None:
                        # the system's code page has no bytes for the run folder's name: the game records into its
                        # own Recorded Games folder
                        record_note = ('the run folder cannot be named in rise.ini in the system code page: the game '
                                       'records into its own Recorded Games folder')
                        record_dir.rmdir()
                        record_dir = None
                    else:
                        data = set_ini(data, RISE2_SECTION, RECORD_DIR_KEY, value)
                self.backup.write('rise.ini', data)
            argv = [str(EXE)] + list(switches or [])
            self.info = {'run': str(self.run), 'exe_sha256': digest, 'exe_variant': self.exe_variant, 'argv': argv, 'steam': steam, 'loud': loud,
                         'logs': logs, 'autostart': autostart_on, 'overrides': overrides or {},
                         'settings_written': keys, 'recovered_before_start': recovered, 'attempts': [],
                         'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'player': self.player,
                         'recording': self.recording}
            if record_dir is not None:
                self.info['record_dir'] = str(record_dir)
            if record_note:
                self.info['record_dir_note'] = record_note
            cfg = self.agent_cfg()
            outcome = None
            for attempt in (1, 2):
                t0 = time.time()
                pid = self.dev.spawn(str(EXE), argv=argv, cwd=str(GAME))
                _SPAWNED.add(pid)
                self.pid = pid
                self.backup.set_pid(pid)          # so no later restore runs under this game
                try:
                    self._load_agent(pid)
                    hd = self.headless
                    early = self.rpc.early({'warmup': True, 'nosteam': not steam, 'quiet': not (loud or you),
                                            'you': you,
                                            'loads': bool(loads), 'headless': hd['on'], 'draw': hd['draw'],
                                            'activation': hd['activation'],
                                            'd3dgl': d3dgl_cfg(),
                                            'nextGame': self._next_game and {
                                                'type': int(self._next_game),
                                                'loadFromConfig': self.sym.addr('GameInfo::load_from_config'),
                                                'gameRef': self.sym.addr('GameAccess::game')}})
                    inst = self.rpc.install(cfg)
                    for hid, va, spec in self._early_hooks:      # in place before the game's first instruction
                        self.rpc.hook(hid, va, spec)
                    if self._teams:                              # a battle's teams (battle.py)
                        self.info['teams'] = self.rpc.teams({
                            'initRules': self.sym.addr('Game::init_rules_and_teams'),
                            'teams': [[n, b] for n, b in sorted(self._teams.items())]})
                except Exception:
                    winproc.kill(pid)
                    raise
                self.base, self.size = int(inst['base'], 16), inst['size']
                self.dev.resume(pid)
                outcome, waited = self._watch_start(pid, t0, deadline)
                self.info['attempts'].append({'pid': pid, 'outcome': outcome, 'seconds': round(waited, 1),
                                              'early': early})
                if outcome == 'ok':
                    break
                winproc.kill(pid)
                winproc.wait_exit(pid, 10)
            if outcome == 'ok' and self.headless['on'] and self.headless['draw']:
                self.info['drawing'] = self._check_drawing()
            self.info['headless'] = self.headless
            # what SteamAPI_Init returned (rpc early): None with Steam kept out, or while it has not run yet
            # (status() fills it in once known)
            self.info['steam_signed_in'] = None
            if steam and outcome == 'ok':
                try:
                    self._steam_seen(self.rpc.status())
                except Exception:
                    pass
            self._save_info()
            if outcome != 'ok':
                raise RuntimeError('start failed: %s (both attempts; run folder %s)' % (outcome, self.run.name))
            self._starting = False
            return self.summary()

    def _flips_rise(self, seconds):
        t0 = time.time()
        first = None
        while time.time() - t0 < seconds:
            try:
                n = self.rpc.status().get('flips', 0)
            except Exception:
                return False
            if first is None:
                first = n
            elif n > first + 5:
                return True
            time.sleep(0.5)
        return False

    def _check_drawing(self, seconds=15):
        """Headless runs must draw: if holding the flag by pointer gives no frames, patch its readers
        (user decision 2026-11-29: the patch is the fallback)."""
        mode = self.headless['activation']
        if self._flips_rise(seconds):
            return {'activation': mode, 'ok': True}
        if mode == 'pointer':
            try:
                self.rpc.setactivation('patch')
            except Exception as e:
                return {'activation': 'pointer', 'ok': False, 'fallback_error': str(e)}
            self.headless['activation'] = 'patch'
            ok = self._flips_rise(seconds)
            return {'activation': 'patch', 'ok': ok, 'fell_back': True}
        return {'activation': mode, 'ok': False}

    def _watch_start(self, pid, t0, deadline):
        samples = collections.deque()
        while True:
            el = time.time() - t0
            if not winproc.alive(pid):
                return 'exited', el
            win = winproc.main_window(pid)
            c = winproc.cpu_ms(pid)
            samples.append((el, c))
            while samples and el - samples[0][0] > 5:
                samples.popleft()
            recent = (c - samples[0][1]) if (c is not None and samples[0][1] is not None and el > 5) else None
            r = classify_start(el, bool(win), recent, deadline)
            if r != 'waiting':
                return r, el
            time.sleep(0.5)

    def attach(self, pid=None):
        with self.lock:
            coexistence_guard(foreign=False)          # attaching is how a game started elsewhere is used
            if pid is None:
                procs = [p for p in self.dev.enumerate_processes() if p.name.lower() == 'riseofnations.exe']
                if not procs:
                    raise RuntimeError('no riseofnations.exe is running')
                pid = procs[0].pid
            self.pid = int(pid)
            self.exe_variant = current_variant()[1]
            self.run = new_run_dir(runs_root())
            self._events_file = self.run / 'events.jsonl'
            self.owned = False
            self._finalized = False
            self._stopping = None
            self.backup = None
            self.info = {'run': str(self.run), 'attached': self.pid, 'started': time.strftime('%Y-%m-%d %H:%M:%S')}
            self._load_agent(self.pid)
            inst = self.rpc.install(self.agent_cfg())
            self.base, self.size = int(inst['base'], 16), inst['size']
            self._save_info()
            return self.summary()

    def _you_close_recording(self):
        """A You game, or any recorded game (the Recording switch applies to every start), ending by our hand (End,
        Restart, a new start): the game finishes its recording first, as at every match end. The window's close does
        not end a match, so the process is killed and the recording stayed plain and possibly incomplete (live check
        2026-12-07). Only while a match plays; never in multiplayer."""
        if not (self.player == 'you' or self.recording) or not self.owned or not self.rpc or not self.alive():
            return None
        try:
            # bounded: a game that stopped answering never replies, and End must still end it (run 2026-12-10-010)
            done, r = self._bounded(lambda: self.job('you_record_close', {}, 5000), RECORD_CLOSE_WAIT_S)
            if not done:
                r = {'closed': False, 'why': 'no answer from the game within %d s' % RECORD_CLOSE_WAIT_S}
        except Exception as e:
            r = {'closed': False, 'why': '%s: %s' % (type(e).__name__, e)}
        self.info['recording_closed'] = r
        return r

    def stop(self, why='stop'):
        # set before the window's close: the game's exit (the detached message, on Frida's thread) can reach the
        # Recorder before finalize does, and must not read as a crash (run 2026-12-10-003: End made a crash incident)
        self._stopping = why
        self._you_close_recording()
        with self.lock:
            pid = self.pid
            if pid and winproc.alive(pid):
                if self.owned and self.link_dead():
                    # no working connection to the game: end-task it at once (the person, 2026-12-10: "if it has no
                    # working connection to it, it detects that and just end-tasks the game"); finalize restores
                    winproc.kill(pid)
                    winproc.wait_exit(pid, 10)
                elif self.owned:
                    w = winproc.main_window(pid)
                    if w:
                        winproc.post_close(w[0])
                    if not winproc.wait_exit(pid, 8):
                        winproc.kill(pid)
                        winproc.wait_exit(pid, 10)
                else:
                    self._detach()
            return self.finalize(why)

    def _detach(self):
        def unload():
            try:
                if self.script:
                    self.script.unload()
            except Exception:
                pass
            try:
                if self.session:
                    self.session.detach()
            except Exception:
                pass
        self._bounded(unload, DETACH_WAIT_S)       # a game that stopped answering may never let go

    def finalize(self, why):
        with self.lock:
            if self._finalized:
                return {'already': True, 'run': self.run.name if self.run else None}
            out = {'why': why, 'run': self.run.name if self.run else None}
            if self.owned and self.pid and winproc.alive(self.pid):
                self._stopping = self._stopping or why
                winproc.kill(self.pid)
                winproc.wait_exit(self.pid, 10)
            if self.backup:
                # raises (and leaves _finalized False, so stop can retry) if the game still runs
                out['restored'] = self.backup.restore(is_running=winproc.game_running)
            self._finalized = True
            if self.before is not None:
                added, changed, removed = diff(self.before, listing(USER_DIR))
                strip = lambda xs: [x for x in xs if x not in OUR_FILES]   # noqa: E731
                out['user_folder'] = {'added': strip(added), 'changed': strip(changed), 'removed': strip(removed)}
                copied, total = [], 0
                for rel in strip(added) + strip(changed):
                    if rel.lower().startswith('logs\\'):
                        src = USER_DIR / rel
                        try:
                            sz = src.stat().st_size
                        except OSError:
                            continue
                        if total + sz <= 20 << 20:
                            dst = self.run / 'game-logs' / Path(rel).name
                            try:
                                dst.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copy2(src, dst)
                            except OSError:
                                continue
                            copied.append(rel)
                            total += sz
                out['copied_logs'] = copied
            try:                                  # the agent's throwaway picture (rondbg look)
                (TMP / 'look.jpg').unlink()
            except OSError:
                pass
            self.info['end'] = out
            self.info['ended'] = time.strftime('%Y-%m-%d %H:%M:%S')
            self.info['altered'] = self.altered
            self._save_info()
            self.rpc = None
            self.link = None                      # the link watch ends
        cb = getattr(self, 'on_end', None)        # the daemon's: a You game's Recorder finishes (outside the lock)
        if cb:
            try:
                cb(why)
            except Exception:
                pass
        self._msgq.put(None)                      # the message worker ends once the messages before it are handled
        return out

    def _save_info(self):
        if self.run:
            (self.run / 'run.json').write_text(json.dumps(self.info, indent=1), encoding='utf-8')

    # -- access -----------------------------------------------------------------------------------
    def need(self):
        if not self.rpc or not self.alive():
            raise RuntimeError('no game: run "start" or "attach" first')

    def read(self, addr, n):
        self.need()
        try:
            return bytes.fromhex(self.rpc.readabs(addr, n))
        except frida.core.RPCException as e:
            raise MemoryError(str(e))

    def ctx(self):
        self.need()
        return Ctx(self.sym, self.types, self.read, self.base, self.size)

    def job(self, kind, args, deadline_ms):
        self.need()
        try:
            return self.rpc.job(kind, args, deadline_ms)
        except frida.core.RPCException as e:
            raise RuntimeError(str(e))

    def status(self):
        if not self.rpc or not self.alive():
            return None
        s = self.rpc.status()
        self._steam_seen(s)
        s.update({'pid': self.pid, 'run': self.run.name if self.run else None, 'owned': self.owned,
                  'exe_variant': getattr(self, 'exe_variant', None)})
        w = winproc.main_window(self.pid)
        if w:
            r = winproc.window_rect(w[0])
            ex = winproc.ex_style(w[0])
            s['window'] = {'title': w[1], 'minimised': w[4], 'foreground': winproc.foreground_is(self.pid),
                           'rect': r, 'onscreen': bool(r and winproc.is_onscreen(r, winproc.virtual_screen())),
                           'toolwindow': bool(ex & winproc.WS_EX_TOOLWINDOW),
                           'cloaked': winproc.is_cloaked(w[0]), 'hit': winproc.hit_at_centre(w[0])}
        else:
            s['window'] = None
        return s

    def _steam_seen(self, s):
        """run.json steam_signed_in: what SteamAPI_Init returned (status steamInit), once it is known."""
        got = (s or {}).get('steamInit')
        if got is None or not self.info.get('steam') or self.info.get('steam_signed_in') is not None:
            return
        self.info['steam_signed_in'] = bool(got)
        self._save_info()

    def mod_paths(self):
        """The full paths of the DLLs loaded in the game process (mods.py), asked again at most every 10 s."""
        now = time.time()
        c = getattr(self, '_mods_cache', None)
        if c and now - c[0] < MODS_EVERY_S:
            return c[1]
        paths = list(self.rpc.modpaths()) if self.rpc and self.alive() else []
        self._mods_cache = (now, paths)
        return paths

    def summary(self):
        s = self.status() or {}
        s.update({k: self.info.get(k) for k in ('run', 'attempts', 'steam', 'loud') if k in self.info})
        return s

    def events_since(self, idx, types=None):
        with self.cond:
            evs = list(self.events)
        return [e for e in evs[idx:] if types is None or e.get('type') in types], len(evs)

    def wait_event(self, pred, timeout):
        end = time.time() + timeout
        with self.cond:
            while True:
                for e in reversed(self.events):
                    if pred(e):
                        return e
                left = end - time.time()
                if left <= 0:
                    return None
                self.cond.wait(min(left, 0.5))
