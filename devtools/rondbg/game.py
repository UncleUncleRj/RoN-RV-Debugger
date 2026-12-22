"""One game process under Frida: start (with test settings) or attach, events, stop and restore.

Game is built from this file (start, attach, the Frida script's settings, stop, finalize) and two parts:
gamemessages.py (the Frida script's messages, handled in order by one worker, and the event ring) and gamecalls.py
(calls into the running game and the watch of the link to it). The Frida script itself is the files of hooks/,
joined here (AGENT_PARTS, agent_source, AGENT_SRC).

Other modules and the tests read crash_reply as game.crash_reply (the daemon's crash filter, test_crash); it lives
in gamemessages.py beside the message handler that sends it, and this file imports it, so game.crash_reply is that
same function; nothing patches or rebinds it here.
"""
import collections
import json
import os
import shutil
import threading
import time
from pathlib import Path

import frida

import gamefind
import nationlist
import rpclink
import winproc
from addrs import COMMAND_PROCESS, CONSOLE_REF
from common import (AGENT_SYMBOLS, AUTOMATION_FLAG_VA, BACKUP_DIR, CONSOLE_LIST_FIELDS, D3DGL_IMAGE, D3DGL_MAP,
                    D3DGL_ORIGINAL, D3DGL_SYMBOLS, EXE, GAME, HERE, MARKER, MP_FLAG, STOCK_SHA256, TMP, USER_DIR,
                    exe_variant, runs_root, sha256_file)
from gamecalls import GameCalls
from gamemessages import GameMessages
from rules import classify_start
from settings import (DEFAULT_SIZE, QUIET_RISE2, RECORD_DIR_KEY, RISE2_SECTION, RONDBG_OWNS, Backup, parse_size,
                      autostart, diff, get_ini, ini_value, listing, new_run_dir, rondbg_owner, set_ini)
from symbols import Symbols

# Names other modules and the tests read as game.<name>; they live in the files named.
from gamemessages import crash_reply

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
_D3DGL = {}                             # d3dgl_offsets' cache
FOREIGN_GAME = ('Rise of Nations is already running (pid %d) and this program did not start it. Close it first '
                '(in Task Manager if you cannot see its window).')

RECORD_CLOSE_WAIT_S = 8   # stop: the recording's close (a 5 s job) waited for at most this, answered or not
DETACH_WAIT_S = 5         # stop of an attached game: unloading the script waited for at most this
PLAYERS = ('agent', 'you')       # who plays a started game (docs/you-play.md)
# You play: what hooks/you-play.js hooks in the person's game (docs/you-play.md)
YOU_RECORD_TEST = 0x0058473A     # Game::run+0x1AA: test dword ptr [0xECD064], 0x1000000 (Record games), before the
                                 # recording check; LoadGame::load_game's own test runs inside the same window
YOU_PREFS = 0x00ECD064           # player_profile+0x34: PlayerProfile::prefs (PlayerPrefs::prefs, int)
YOU_RECORD_BIT = 0x1000000       # the profile option "Record games"
YOU_REPORT = 0x00A2E550          # Error::report(int, String const &msg, int, String const &, uchar *, int level)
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


def coexistence_guard(foreign=True, own=None):
    """One-way coexistence (upstream rondbg cannot see this engine): refuse while rondbg's restore marker names a
    running game, since that engine owns the game's settings, and, unless `foreign` is False (attach), while a
    riseofnations.exe runs that this engine did not start. own: the pid of the game this engine runs now (an
    attached one is not in _SPAWNED), which a new start is about to replace. Runs before any backup or restore, and
    before a new start stops the running game (startops._stop_before_start). (A game an earlier engine of this
    program left is ended when the engine starts: daemon.Daemon._recover_settings.)"""
    if rondbg_owner(winproc.game_running, exclude=TMP):     # its marker names its game: a reused pid is no game
        raise RuntimeError(RONDBG_OWNS)
    if foreign:
        running = game_pids()
        _SPAWNED.intersection_update(running)
        for pid in running:
            if pid not in _SPAWNED and pid != own:
                raise RuntimeError(FOREIGN_GAME % pid)


def current_variant():
    digest = sha256_file(EXE)
    return digest, ('stock' if digest == STOCK_SHA256 else exe_variant(EXE.read_bytes()))


class Game(GameMessages, GameCalls):
    """One game process under Frida, started by this engine (owned) or attached to; one per start or attach.
    sym: the exe's Symbols; types_fn gives rise.pdb's class layouts (Daemon.types)."""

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

    # -- the Frida script's settings --------------------------------------------------------------
    def agent_cfg(self):
        """rpc install's cfg: addresses, member offsets, the renderer's flag, the capture DLL, the start's sound and
        PLAY options, and for a started game the You hooks' settings (you_cfg)."""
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
                'process': COMMAND_PROCESS, 'report': YOU_REPORT,
                'consoleRef': CONSOLE_REF, 'consolePlay': YOU_CONSOLE_PLAY, 'objectsRef': OBJECTS_REF,
                'gapMs': YOU_GAP_MS, 'recordGame': YOU_RECORD_GAME, 'recordClose': YOU_RECORD_CLOSE,
                'waitFlag': YOU_WAIT_FLAG}

    def _load_agent(self, pid):
        """Attach to pid, load the Frida script (its messages and the detach go to gamemessages.py's queue), and
        start the link watch (gamecalls.py) over the script's rpc exports."""
        self.session = self.dev.attach(pid)
        self.session.on('detached', lambda *args, pid=pid: self._on_detached(pid, *args))
        self.script = self.session.create_script(AGENT_SRC)
        self.script.on('message', self._on_message)
        self.script.load()
        self.link = rpclink.Watch(on_dead=self._link_dead, on_alive=self._link_alive)
        self.rpc = rpclink.Calls(self.script.exports_sync, self.link)
        threading.Thread(target=self._link_watch, args=(self.link, self.rpc), name='game link watch',
                         daemon=True).start()

    # -- lifecycle --------------------------------------------------------------------------------
    def alive(self):
        """True while the game process runs."""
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
        logs = True                         # every start turns the logs on; callers may still pass logs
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
        """True when the game's count of presented frames (status flips) rises by more than 5 within seconds."""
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
        """Headless runs must draw: if holding the flag by pointer gives no frames, patch its readers (the patch is
        only the fallback)."""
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
        """Watch a resumed game until rules.classify_start says how its start went (its window, its CPU time over the
        last 5 s, the deadline): -> (outcome, seconds waited)."""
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
        """Attach to a running game (the first riseofnations.exe without pid): no settings are written or restored."""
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
        not end a match, so without this the process is killed and the recording stays plain (not compressed) and
        possibly incomplete. Only while a match plays; never in multiplayer."""
        if not (self.player == 'you' or self.recording) or not self.owned or not self.rpc or not self.alive():
            return None
        try:
            # bounded: a game that stopped answering never replies, and End must still end it
            done, r = self._bounded(lambda: self.job('you_record_close', {}, 5000), RECORD_CLOSE_WAIT_S)
            if not done:
                r = {'closed': False, 'why': 'no answer from the game within %d s' % RECORD_CLOSE_WAIT_S}
        except Exception as e:
            r = {'closed': False, 'why': '%s: %s' % (type(e).__name__, e)}
        self.info['recording_closed'] = r
        return r

    def stop(self, why='stop', quick=False):
        """End the game: a started game is closed (its recording first), end-tasked when it does not close within 8 s
        or the link to it is dead; an attached game is detached from. Then finalize. quick (the session ends): a started
        game is end-tasked at once, without its recording close."""
        # set before the window's close: the game's exit (the detached message, on Frida's thread) can reach the
        # Recorder before finalize does, and must not read as a crash (else End makes a crash incident)
        self._stopping = why
        if not quick:
            self._you_close_recording()
        with self.lock:
            pid = self.pid
            if pid and winproc.alive(pid):
                if self.owned and (quick or self.link_dead()):
                    # no working connection to the game: end-task it at once instead of asking it to close;
                    # finalize restores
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
        """Unload the script and detach from an attached game, waited for at most DETACH_WAIT_S."""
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

    def _keep_nations(self):
        """Keep the nation list the game wrote into autostart.ini this run (nationlist), before the restore puts
        the file back: only when the game rewrote the file, so a run that never got that far keeps nothing."""
        try:
            ap = USER_DIR / 'autostart.ini'
            data = ap.read_bytes() if ap.exists() else None
            if data and data != self.backup.ours('autostart.ini'):
                nationlist.record(GAME, data)
        except Exception:                       # the list is a convenience: never fail the stop over it
            pass

    def finalize(self, why):
        """Once per game: kill a started game still running, restore the settings, note what changed in USER_DIR
        (the game's settings folder) and copy the game's new logs (up to 20 MiB) into game-logs\\, write run.json,
        call on_end, and end the message worker after the messages before it."""
        with self.lock:
            if self._finalized:
                return {'already': True, 'run': self.run.name if self.run else None}
            out = {'why': why, 'run': self.run.name if self.run else None}
            if self.owned and self.pid and winproc.alive(self.pid):
                self._stopping = self._stopping or why
                winproc.kill(self.pid)
                winproc.wait_exit(self.pid, 10)
            if self.backup:
                self._keep_nations()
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
        """Write Game.info to the run's run.json."""
        if self.run:
            (self.run / 'run.json').write_text(json.dumps(self.info, indent=1), encoding='utf-8')
