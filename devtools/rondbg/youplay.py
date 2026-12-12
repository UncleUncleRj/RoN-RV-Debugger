"""The Recorder of a debug session: whoever plays (the person, You play, or the agent), the debugger writes what
happened (docs/you-play.md; docs/debug-sessions.md: every start is a session).

One Recorder per run, made by the daemon after the start. It gets everything injected (a clock, the capture
as a ShotSource, a way to tell the agent one line, the command decoder, type names, the plugins' log paths, the
crash folder, the status line), so it runs without the game in tests. Thread-safe: on_event comes from Frida's
message thread, tick from the daemon's 1 s tick thread, mark from an op; screenshots are taken on a worker thread
of its own and the ring is sampled every 250 ms by another (both only with background=True).

The run folder (spec "The run folder"):
- timeline.txt  `mm:ss  frame  kind  text` (game time at 15 frames/s; `--:--  -` when no frame is known yet);
  kinds match cmd event status error warning msgbox script plugin focus pause speed hitch mark shot note. A line
  identical (kind and text) to the one before, within 1 s of it, is not written; the next different line (or
  the tick a second later, or the end) first writes it once more with `(xN)`, N the lines folded.
- debug.txt     every debug-output line (`log` messages): frame, source, text.
- shots\\       per trigger `<frame>-<kind>.png` (`.jpg` when the PNG failed, e.g. a 4K frame over the capture's
  8 MiB slot) and `<frame>-<kind>-before\\NN.jpg`, the ring's frames, oldest first. The trigger's timeline line
  ends with ` -> shots\\<frame>-<kind>`; the `shot` line after it names the file written.
- plugins\\     what each plugin log gained during the run (from its size at start), and `crash\\` with the
  crash folder's new or changed files.
- summary.txt   at the end, for the agent to read first.
- run.json      `player`, `recording`, `how_ended` merged in (game.py's own `ended` is the end time; run_info()
  gives the same keys for the daemon to merge into Game.info, which game.py rewrites at its finalize).

- incidents\\  one folder per severe problem (incident.py; docs/debug-sessions.md "The incident folder").

Triggers: a script error in the debug output (writer class from func_name, a script class, and the text an error);
a plugin log line matching PLUGIN_TRIGGER; mark. Not: message boxes, level 1, draw gaps.
Errors on screen (docs/debug-sessions.md): while a match plays, every problem that is not severe (a level 1 report, a
script error, a plugin log's error or warning line, a message box not shown) is offered to post_line as
`[Debugger] <kind>: <message>` (line_text), and a severe problem's new incident as `[Debugger] severe problem saved
(<kind>)`; on the worker thread. The daemon throttles them with a LineGate and hands them to the game.
Limits: the same trigger text (digits stripped) once per SAME_TEXT_S; any trigger once per ANY_S (marks exempt);
max_shots or max_bytes per run (marks and incidents count) -> `shot skipped (limit)`.

Severe problems (docs/debug-sessions.md "Severe problems"), each an incident (incident.Book: once per distinct
problem, a repeat only counts and writes `<kind> again -> incidents\\<folder>`): Error::report level 3 (`fatal`)
and 2 (`error`); the game ending while a match plays (`detached` with a crash or process-terminated: `crash`, ring
only; a crash the daemon caught before the game died, crash_filter, is the incident and the detached then only
counts); a freeze (no new frame for FREEZE_S while a match plays: past its first frame, the window active, not
paused, no game window open, not waiting for another player online: `freeze`, ring only);
a new file in RON Revived's crash folder (`revived-crash`, ring only, copied into the incident's revived-crash\\);
mark(severe=True) (`mark`, always new). Each writes a `severe` line `<text> -> incidents\\<folder>`, its shot as the
folder's shot.png and before\\, then on the worker thread (never Frida's message thread): post_line, match.txt
(match_text), installed.txt (installed_text), match-log.txt, incident.txt, and last on_severe(incident) (the
daemon: the dump, the agent).
"""
import json
import os
import queue
import re
import shutil
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Callable, Protocol

import aftermatch
import incident
import vanilla

FPS = 15                            # game frames per second of game time
STATUS_FRAMES = 900                 # a status line every 60 s of game time ...
STATUS_WALL_S = 60.0                # ... and never more than once per 60 s of wall time
FREEZE_S = 5.0
SAME_TEXT_S = 30.0
ANY_S = 2.0
MAX_SHOTS = 200
MAX_BYTES = 500 * 1024 * 1024
FOLD_S = 1.0
RING_SECONDS, RING_RATE = 5, 4
RING_QUALITY = 60
SAMPLE_S = 0.25
PNG_TIMEOUT_S = 5.0
JPEG_FALLBACK = 90
TEXT_CAP = 400
# errors on screen (docs/debug-sessions.md "Errors on screen"): `[Debugger] <kind>: <message>` in the game's message
# log, cut to LINE_MAX characters; the same text (digits apart) at most once per LINE_SAME_S, any line at most once
# per LINE_ANY_S, the rest folded into LINE_MORE
LINE_PREFIX = '[Debugger]'
LINE_MAX = 120
LINE_SAME_S = 30.0
LINE_ANY_S = 2.0
LINE_MORE = ' (+%d more, see the timeline)'
PLUGIN_READ_CAP = 1 << 20           # bytes read from one plugin log per tick
LOG_CAP = 2 << 20                   # bytes of one log in an incident's match-log.txt (its end kept)

LEVELS = {1: 'WARNING', 2: 'ERROR', 3: 'FATAL'}
PLUGIN_TRIGGER = re.compile(r'(?i)\b(error|warning|fail(ed)?)\b')
# the script compiler and runtime: the classes whose functions write the scripts' debug output (rise_z.map; the
# compiler's Compiler::comp_error writes "ERROR"/"Warning" lines, the lexer yyFlexLexer/Lexer, the runtime
# ScriptGameInterface*; every class named Script* counts too)
SCRIPT_CLASSES = {'Compiler', 'yyFlexLexer', 'Lexer', 'LexerFileEntry', 'OpCode', 'VarType', 'TriggerType',
                  'StructType', 'ConstType', 'LocalScriptType'}
SCRIPT_ERROR = re.compile(r'(?i)script error|compile error|\berror\b')
TRIGGER_KINDS = ('severe', 'warning', 'script', 'plugin')       # the card's "warnings"
AFTER_DELAY_S = 1.5                 # the after-battle report waits this long after a match ends: the game's last
                                    # notices ("... defeated.") come on another thread and may trail the end
RECENT_PROBLEMS = 5                 # the window's debug card lists this many of the latest problem lines
REVIVED_TEXT = 'RON Revived crash report'           # a revived-crash incident's identity: one per session
REVIVED_JOIN_S = 60.0               # RON Revived's crash files this soon after a crash incident go into its folder


class ShotSource(Protocol):
    def want(self, on: bool, rate: int, quality: int) -> None: ...
    def latest(self, after: int | None) -> object | None: ...                 # framebuf.Frame
    def png(self, timeout_s: float, jpeg: int = 0) -> object: ...             # framebuf.Frame


# -- adapters for the daemon ------------------------------------------------------------------------------------------
class _ReaderShots:
    """ShotSource over framebuf.FrameReader: a reader, or a callable giving the current one (or None; e.g.
    `lambda: d.frames(need=False)` with d the Daemon), so a reader made later for the same game is picked up,
    its want renewed."""

    def __init__(self, reader):
        self._get = reader if callable(reader) and not hasattr(reader, 'request_png') else (lambda: reader)
        self._wanted = None
        self._applied = None

    def _reader(self):
        r = self._get()
        if r is not None and self._wanted and r is not self._applied:
            r.want(*self._wanted)
            self._applied = r
        return r

    def want(self, on, rate, quality):
        self._wanted = (on, rate, quality)
        self._applied = None
        self._reader()

    def latest(self, after=None):
        r = self._reader()
        return r.latest(timeout_s=0, after=after) if r is not None else None

    def png(self, timeout_s, jpeg=0):
        r = self._reader()
        if r is None:
            raise TimeoutError('no screenshot: the capture is not running')
        return r.request_png(timeout_s, jpeg=jpeg)


def reader_shots(reader) -> ShotSource:
    return _ReaderShots(reader)


def default_plugin_logs(game_dir) -> dict:
    g = Path(game_dir)
    return {'ron_camera.log': g / 'plugins' / 'RON Revived' / 'ron_camera.log',
            'loader.log': g / 'plugins' / 'loader.log'}


def crash_dir(game_dir) -> Path:
    return Path(game_dir) / 'plugins' / 'RON Revived' / 'crash'


def func_namer(sym):
    """Symbols -> func_name for the Recorder: caller VA -> 'Class::method' (rise_z.map) or None."""
    def f(va):
        hit = sym.func_at(int(va)) if sym is not None and va is not None else None
        return hit[1].split('(')[0] if hit else None
    return f


# -- the ring of frames before ------------------------------------------------------------------------------------------
class FrameRing:
    """The last `seconds` of JPEG frames at about `rate` a second (by the time each was sampled), newest last."""

    def __init__(self, seconds=RING_SECONDS, rate=RING_RATE):
        self.seconds, self.rate = seconds, rate
        self.items = deque(maxlen=seconds * rate * 2)
        self.lock = threading.Lock()

    def add(self, t, frame):
        with self.lock:
            if self.items and self.items[-1][1].seq == frame.seq:
                return False
            if self.items and t - self.items[-1][0] < 0.5 / self.rate:
                self.items.pop()                         # sampled too close: keep the newer
            self.items.append((t, frame))
            while self.items and self.items[0][0] < t - self.seconds:
                self.items.popleft()
            return True

    def snapshot(self):
        with self.lock:
            return [f for _t, f in self.items]


# -- helpers -----------------------------------------------------------------------------------------------------------
def one_line(text, cap=TEXT_CAP):
    s = re.sub(r'\s+', ' ', str(text or '')).strip()
    return s if len(s) <= cap else s[:cap - 3] + '...'


def game_time(frame):
    if frame is None:
        return '--:--'
    s = max(0, int(frame)) // FPS
    return '%02d:%02d' % (s // 60, s % 60)


def _key(stem_kind, text):
    return stem_kind + ':' + re.sub(r'\d+', '', text)


def _cut(text, cap):
    return text if len(text) <= cap else text[:max(0, cap - 3)] + '...'


def line_text(kind, message):
    """A line for the game's message log: `[Debugger] <kind>: <message>`, one line, cut to LINE_MAX characters
    (kinds: warning, error, fatal, script, plugin, box)."""
    return _cut('%s %s: %s' % (LINE_PREFIX, kind, one_line(message, 10 * LINE_MAX)), LINE_MAX)


def severe_line(kind):
    """The line of a severe problem's new incident."""
    return '%s severe problem saved (%s)' % (LINE_PREFIX, kind)


class LineGate:
    """The message log's throttle: offer(text) gives the line to post now, or None when it is held back (the same
    text, digits apart, within same_s of its last showing; any line within any_s of the last one). A posted line
    names how many were held back since the last one (LINE_MORE), cut so the whole stays LINE_MAX. flush() (each
    second) shows what is still held once any_s has passed: the newest line held only by the any_s gap, or after
    same_s the bare count. Thread-safe."""

    def __init__(self, clock, same_s=LINE_SAME_S, any_s=LINE_ANY_S):
        self.clock, self.same_s, self.any_s = clock, float(same_s), float(any_s)
        self.lock = threading.Lock()
        self._last_any = None
        self._last_by_key = {}
        self._held = 0                      # lines not posted since the last one
        self._pending = None                # the newest of them that only the any_s gap held back

    def offer(self, text):
        with self.lock:
            now = self.clock()
            key = re.sub(r'\d+', '', text)
            last = self._last_by_key.get(key)
            same = last is not None and now - last < self.same_s
            gap = self._last_any is not None and now - self._last_any < self.any_s
            if same or gap:
                self._held += 1
                if not same:
                    self._pending = text
                return None
            return self._post(text, now, self._held)

    def flush(self):
        with self.lock:
            if not self._held:
                return None
            now = self.clock()
            if self._last_any is not None and now - self._last_any < self.any_s:
                return None
            if self._pending is not None:
                return self._post(self._pending, now, self._held - 1)
            if self._last_any is None or now - self._last_any >= self.same_s:
                n = self._held
                self._held = 0
                self._last_any = now
                return LINE_PREFIX + LINE_MORE % n
            return None

    def _post(self, text, now, more):
        self._held, self._pending = 0, None
        self._last_any = now
        self._last_by_key[re.sub(r'\d+', '', text)] = now
        if len(self._last_by_key) > 500:
            self._last_by_key = {k: t for k, t in self._last_by_key.items() if now - t < self.same_s}
        if not more:
            return _cut(text, LINE_MAX)
        tail = LINE_MORE % more
        return _cut(text, LINE_MAX - len(tail)) + tail


def _free_bytes(path):
    return shutil.disk_usage(path).free


def _size(fh):
    """The size of a file the Recorder writes (flushed first); 0 when it is not open."""
    if fh is None:
        return 0
    try:
        fh.flush()
        return os.fstat(fh.fileno()).st_size
    except (OSError, ValueError):
        return 0


def _read_from(path, off, cap=LOG_CAP):
    """(text, note) of what a file holds from byte off on (all of it when it shrank: started anew), its last cap
    bytes; note says what was left out, or why nothing was read."""
    try:
        size = Path(path).stat().st_size
    except OSError:
        return '', 'not found'
    if size < off:
        off = 0
    start = max(off, size - cap)
    try:
        with open(path, 'rb') as fh:
            fh.seek(start)
            data = fh.read(size - start)
    except OSError as e:
        return '', 'not read: %s' % one_line(e, 120)
    note = '(the first %d bytes left out: the whole file is %s)' % (start - off, path) if start > off else None
    return data.decode('utf-8', 'replace').replace('\r\n', '\n').rstrip('\n'), note


# -- the Recorder -------------------------------------------------------------------------------------------------------
class Recorder:
    def __init__(self, run: Path, *, clock: Callable[[], float], shots: ShotSource, say: Callable[[str], None],
                 decoder, type_name: Callable[[int], str], plugin_logs: dict, crash_dir: Path | None,
                 status_line: Callable[[], str | None], func_name: Callable[[int], str | None] | None = None,
                 recording: bool = True, background: bool = True, player: str = 'you',
                 on_severe: Callable[[incident.Incident], None] | None = None,
                 post_line: Callable[[str], None] | None = None, match_text: Callable[[], str] | None = None,
                 installed_text: Callable[[], str] | None = None, game_log: Path | None = None,
                 free_bytes: Callable[[Path], int] | None = None, book: incident.Book | None = None,
                 plugin_line: Callable[[str, str, int | None], None] | None = None, rules: dict | None = None,
                 automation: bool = False, wonder: Callable[[str], bool] | None = None,
                 on_after: Callable[[dict], None] | None = None, after_tick: Callable[[], None] | None = None):
        if player not in ('agent', 'you'):
            raise ValueError("player must be 'agent' or 'you'")
        self.player = player                # who plays the session's game
        # once a second, after the plugin logs were read, outside the lock: the daemon may read the game there
        # (RON Revived's new ally requests go out with their facts, the mod's request panel is watched)
        self.after_tick = after_tick
        self.run = Path(run)
        self.clock, self.shots, self.say = clock, shots, say
        self.decoder, self.type_name = decoder, type_name
        self.plugin_logs = dict(plugin_logs or {})
        self.crash = Path(crash_dir) if crash_dir else None
        self.status_line, self.func_name = status_line, func_name
        self.recording, self.background = recording, background
        self.max_shots, self.max_bytes = MAX_SHOTS, MAX_BYTES
        # severe problems: the daemon's dump and agent message, the game's message log line (Task 9), the incident's
        # match.txt and installed.txt (the daemon's readers), the game's gamelog.txt (AllowLogs is on for every start)
        self.on_severe, self.post_line = on_severe, post_line
        # every whole line a plugin log gains: (log name, line, frame); the daemon reads RON Revived's ally requests
        # from it (allyask.py). Called under the lock, on the tick's thread: no game calls, nothing slow.
        self.plugin_line = plugin_line
        self.match_text, self.installed_text = match_text, installed_text
        self.game_log = Path(game_log) if game_log else None
        # the session's Book: the daemon's when it opened one before this Recorder (a crash while loading: adopt_early)
        self.book = book if book is not None else \
            incident.Book(self.run, clock=clock, free_bytes=free_bytes or _free_bytes, player=player)
        self.lock = threading.RLock()
        # the after-battle report (aftermatch.py, docs/aftermatch.md): the setup's options, whether the game ran with
        # -automation (it then quits at a match's end and shows no end screen: the window shows ours), the report's
        # receiver (the daemon: the window's event), and the match's collector
        self.rules, self.automation, self.on_after = dict(rules or {}), bool(automation), on_after
        self.after = aftermatch.Collector(wonder, me='You' if player == 'you' else 'The agent')
        self._after_pending = None
        self.reports = []
        self.ring = FrameRing()
        self.started = False
        self.ended = None
        self.summary_path = self.run / 'summary.txt'
        # game state as the hooks report it
        self.frame = None
        self.match = False
        self.active = True
        self.paused = False
        self.window = False         # a game window open in the match (the match may wait without being paused)
        self.waiting = False        # a multiplayer turn waits for another player's commands (CommandManager::
                                    # message_set: the game's "Waiting on <player>" line is up)
        self.mp = False             # the multiplayer debug mode (docs/debug-sessions.md): on while a multiplayer
                                    # match plays
        # bookkeeping
        self.setup = ''
        self.t0 = None
        self.date0 = None
        self.counts = Counter()
        self.known_n = 0                    # the stock game's own messages left out (vanilla.py), for the summary
        self._compiling = None              # the script the compiler is on ("Compiling <file>..."), for its problems
        self.recent = deque(maxlen=RECENT_PROBLEMS)  # the latest problem lines (TRIGGER_KINDS), for the debug card
        self.lines = 0
        self.last_trigger = None
        self.matches = []                   # {'start': frame, 'end': frame or None, 'how': text}
        self.shot_list = []                 # {'stem', 'line', 'file', 'before', 'note'}
        self.n_shots = 0
        self.skipped = 0
        self.bytes = 0
        self._stems = set()
        self._last_any = None
        self._last_by_key = {}
        self._prev = None                   # (kind, text) of the last line written
        self._prev_t = None
        self._fold = None                   # [kind, text, count, frame, t] of lines not written
        self._advance_t = None
        self._froze = False
        self._drawn = False                 # the current match has advanced past its first frame (a long load: no)
        self._status_frame = 0
        self._status_t = None
        self._last_seq = None
        self._tails = {}
        self._crash_before = {}
        self._crash_seen = {}               # the crash folder as last looked at (a new file: revived-crash)
        self._revived = {}                  # crash report name without extension -> its Incident
        self._crash_inc = None              # the crash filter's incident (crash_filter): the later detached counts in
        self._crash_t = None                # when the crash incident was opened (RON Revived's files join it)
        self._closing = False               # we are closing the game (a detached message with 'stopping'): no freeze
        self._adopted = set()               # the early incidents adopt_early has named
        self._game_log_off = 0              # gamelog.txt's size at the start
        self._match_off = None              # (timeline.txt, debug.txt) sizes at the current match's start
        self._tl = None
        self._debug = None
        self._jobs = None
        self._worker = None
        self._sampler = None
        self._stop = threading.Event()

    # -- start ----------------------------------------------------------------------------------------------------
    def start(self, setup_text: str):
        with self.lock:
            if self.started:
                return
            self.started = True
            self.setup = setup_text or ''
            self.t0 = self.clock()
            self.date0 = time.strftime('%Y-%m-%d %H:%M:%S')
            self.run.mkdir(parents=True, exist_ok=True)
            self._tl = open(self.run / 'timeline.txt', 'a', encoding='utf-8', newline='\r\n')
            self._debug = open(self.run / 'debug.txt', 'a', encoding='utf-8', newline='\r\n')
            for name, path in self.plugin_logs.items():
                try:
                    off = Path(path).stat().st_size
                except OSError:
                    off = 0
                self._tails[name] = {'path': Path(path), 'off': off, 'partial': b''}
            self._crash_before = self._crash_listing()
            self._crash_seen = dict(self._crash_before)
            try:
                self._game_log_off = self.game_log.stat().st_size if self.game_log else 0
            except OSError:
                self._game_log_off = 0
            self._write('note', 'Debug session: the %s plays' % ('person' if self.player == 'you' else 'agent'))
            if self.setup:
                self._write('note', 'setup: ' + one_line(self.setup))
        try:
            self.shots.want(True, RING_RATE, RING_QUALITY)
        except Exception as e:
            self.note('capture not wanted: %s' % e)
        if self.background:
            self._jobs = queue.Queue()
            self._worker = threading.Thread(target=self._work, name='youplay-shots', daemon=True)
            self._worker.start()
            self._sampler = threading.Thread(target=self._sample_loop, name='youplay-ring', daemon=True)
            self._sampler.start()

    # -- input ----------------------------------------------------------------------------------------------------
    def on_event(self, ev: dict):
        """game.py messages: `you` (the You hooks), `log` (debug output), `popup`, `detached`; also `event` and
        `note` ({'text', 'frame'?}) for lines the daemon makes (the person's events, notices)."""
        if not self._live():
            return
        typ = ev.get('type')
        try:
            if typ == 'you':
                self._you(ev)
            elif typ == 'log':
                self._log(ev)
            elif typ == 'popup':
                self._popup(ev)
            elif typ == 'detached':
                self._detached(ev)
            elif typ in ('event', 'note'):
                self._see(ev.get('frame'))
                self._write(typ, one_line(ev.get('text')), ev.get('frame'))
                if typ == 'event':
                    with self.lock:
                        self.after.event(ev.get('text'), ev.get('frame'))
        except Exception as e:                    # a bad message never stops the recording
            self._write('note', 'recorder could not read a %s message: %s' % (typ, one_line(e, 120)))

    def note(self, text: str):
        if self._live():
            self._write('note', one_line(text))

    def after_players(self, rows, frame):
        """A read of every player (the Players strip's, PlayerOps.players rows) for the after-battle report."""
        if self._live() and self.match:
            with self.lock:
                self.after.players(rows, frame)

    def after_notice(self, kind, text, frame):
        """One of the game's notices (gametext; the daemon's Frida thread: no game call) for the report."""
        if self._live() and (self.match or self._after_pending):
            with self.lock:
                self.after.notice(kind, text, frame)

    def adopt_early(self):
        """The incidents the daemon opened in this Recorder's Book before it existed (a crash while loading or in a
        plugin's start-up: IncidentOps._crash_incident): a timeline line each; a crash becomes the crash incident (the
        later detached counts into it, RON Revived's files join it). Once each; the summary lists them as any other."""
        if not self._live():
            return
        with self.lock:
            for inc in list(self.book.incidents):
                if not inc.early or inc.n in self._adopted:
                    continue
                self._adopted.add(inc.n)
                self._write('severe', "%s -> %s (before the session's recording started)" % (one_line(inc.text),
                                                                                           inc.folder), inc.frame)
                if inc.kind == 'crash' and self._crash_inc is None:
                    self._crash_inc, self._crash_t = inc, self.clock()

    def mark(self, source: str = 'key', severe: bool = False):
        """An ordinary mark (a shot in shots\\), or the severe mark: an incident of its own, always new; then the
        line naming its folder is returned."""
        if not self._live():
            return None
        with self.lock:
            if self.player == 'agent':      # the agent's game: the agent's mark, or the person's from the window
                text = 'marked by the agent' if source == 'agent' else 'marked by the person (%s)' % source
            else:
                text = 'marked by you' + ('' if source == 'key' else ' (%s)' % source)
            if not severe:
                self._trigger('mark', 'mark', text, None, exempt=True)
                return None
        inc = self._severe('mark', 'severe mark: ' + text, None)
        return 'saved in %s' % inc.folder if inc is not None else None

    def _you(self, ev):
        kind = ev.get('kind')
        f = ev.get('frame')
        self._see(f)
        if kind == 'cmd':
            line = self.decoder.feed(ev, self.type_name)
            if line:
                if self.mp:                 # every player's commands, each named by its play
                    line = 'play %s%s: %s' % (ev.get('play'), ' (this machine)' if ev.get('own') else '', line)
                self._write('cmd', line, f)
        elif kind == 'error':
            level = int(ev.get('level') or 0)
            msg = one_line(ev.get('text'))
            where = self._fname(ev.get('caller'))
            text = '%s: %s%s' % (LEVELS.get(level, 'level %d' % level), msg, ' [%s]' % where if where else '')
            if level >= 2:
                report = None
                if ev.get('stack') or ev.get('regs'):    # hooks/you-play.js: the stack and registers at the report
                    report = {'thread_id': ev.get('threadId'), 'level': level, 'text': msg,
                              'frames': list(ev.get('stack') or []), 'regs': dict(ev.get('regs') or {})}
                self._severe('fatal' if level >= 3 else 'error', text, f, inc_text=msg, where=where, report=report)
            elif vanilla.known('warning', msg, where):
                self._known(text, f)        # the stock game's own (vanilla.py): debug.txt only
            else:
                self._write('warning', text, f)
                self._offer('warning', msg)
        elif kind == 'msgbox':
            self._write('msgbox', '"%s": %s' % (one_line(ev.get('caption'), 80), one_line(ev.get('text'))), f)
        elif kind == 'active':
            on = bool(ev.get('on'))
            if on != self.active:
                self.active = on
                self._advance_t = self.clock()
                self._write('focus', 'game window active again' if on else
                            'game window not active (the game draws nothing until it is)', f)
        elif kind == 'draw-gap':
            if self.active and not self.paused and self.match:
                self._write('hitch', 'no frame drawn for %d ms' % int(ev.get('ms') or 0), f)
        elif kind == 'pause':
            on = bool(ev.get('on'))
            if on != self.paused:
                self.paused = on
                self._advance_t = self.clock()
                self._write('pause', 'paused' if on else 'resumed', f)
        elif kind == 'speed':
            self._write('speed', 'game speed %s' % ev.get('value'), f)
        elif kind == 'window':
            on = bool(ev.get('on'))
            if on != self.window:
                self.window = on
                self._advance_t = self.clock()
                self._write('window', 'a game window is open (the match may wait)' if on else 'the game window closed',
                            f)
        elif kind == 'waiting':
            on = bool(ev.get('on'))
            if on != self.waiting:
                self.waiting = on
                self._advance_t = self.clock()
                self._write('note', 'waiting for another player (the game holds the turn)' if on else
                            'no longer waiting for another player', f)
        elif kind == 'match':
            self._match(bool(ev.get('on')), f)
        elif kind == 'mp':
            self._mp_mode(bool(ev.get('on', True)), f)
        elif kind == 'record':
            self._write('note', 'the game records this match' +
                        (' (forced in memory: the profile option Record games is off)' if ev.get('forced') else ''),
                        f)
        else:
            self._write('note', 'you hook %s: %s' % (kind, one_line(json.dumps(ev, default=str), 200)), f)

    def _popup(self, ev):
        """A message box (hooks/headless.js boxHooks, every start): during a match it was not shown (answered, its text
        offered to the message log); at the menus a visible game showed it (shown), a headless one answered it."""
        f = ev.get('frame')
        self._see(f)
        cap, text = one_line(ev.get('caption'), 80), one_line(ev.get('text'))
        how = 'shown' if ev.get('shown') else 'not shown: answered %s' % ev.get('answer')
        self._write('msgbox', '"%s": %s (%s)' % (cap, text, how), f)
        if not ev.get('shown'):
            self._offer('box', '%s: %s' % (cap, text) if cap else text)

    def _offer(self, kind, message):
        """Offer a problem's line to the game's message log (post_line: the daemon throttles it and hands it to the
        game). Only while a match plays (the menus have no message log); on the worker thread, never under the lock
        of Frida's message thread or this Recorder's."""
        if self.post_line is None or not self.match:
            return
        text = line_text(kind, message)
        self._job('game line', lambda: self.post_line(text))

    def _match(self, on, f):
        with self.lock:
            if on == self.match:
                return
            self.match = on
            if on:
                self.waiting = False
                self._drawn = False
                self._flush_fold()          # match-log.txt starts at the match's start line
                self._match_off = (_size(self._tl), _size(self._debug))
                self.matches.append({'start': f, 'end': None, 'how': None})
                self._status_frame = f or 0
                self._advance_t = self.clock()
                self._froze = False
                if self._after_pending:
                    self._after_report()        # the last match's report, before its collector starts over
                self.after.reset(f)
                self._write('match', 'match started (%d)' % len(self.matches), f)
            else:
                self._close_match(f, 'ended in the game (victory, defeat or quit to the menu)')

    def _close_match(self, f, how):
        if self.matches and self.matches[-1]['end'] is None:
            self.matches[-1]['end'] = f if f is not None else self.frame
            self.matches[-1]['how'] = how
        self.match = False
        self.waiting = False
        self._write('match', 'match ended: %s' % how, f)
        self._mp_mode(False, f)
        # its after-battle report once the game's last words are in (tick), or at the run's end (finish)
        self._after_pending = {'end': self.matches[-1]['end'] if self.matches else f, 'how': how,
                               'match': len(self.matches), 'due': self.clock() + AFTER_DELAY_S}

    def _mp_mode(self, on, f=None):
        """The multiplayer debug mode on or off, with its timeline line each way (once)."""
        with self.lock:
            if on == self.mp:
                return
            self.mp = on
            self._write('note', 'multiplayer debug mode %s' % ('on' if on else 'off'), f)

    def _log(self, ev):
        f = ev.get('frame')
        text = str(ev.get('text') or '').rstrip()
        with self.lock:
            if self._debug:
                self._debug.write('%6s  %s  %s\n' % ('-' if f is None else f, ev.get('src') or '-', text))
                self._debug.flush()
        if ev.get('src') in ('H', 'P', 'C', 'L'):           # our own lines: debug.txt only
            return
        cls = self._class(ev.get('caller'))
        if cls is None or not (cls in SCRIPT_CLASSES or cls.startswith('Script')):
            return
        msg = one_line(text)
        if not msg:
            return
        progress, cfile = vanilla.chatter(msg)
        if progress:                        # "Compiling <file>...", "... Compiled Successfully": no message at all
            with self.lock:
                self._compiling = cfile
            return
        if vanilla.known('script', msg):     # the stock game's own (vanilla.py): already in debug.txt
            with self.lock:
                self.known_n += 1
            return
        error = SCRIPT_ERROR.search(msg)   # on the message itself, not the file name added below
        line = '%s [compiling %s]' % (msg, self._compiling) if self._compiling else msg
        if error:
            self._trigger('script', 'script', line, f)
            self._offer('script', msg)
        else:
            self._write('script', line, f)

    def _known(self, text, frame):
        """A stock-game message (vanilla.py): counted for the summary and kept in debug.txt, no timeline line."""
        with self.lock:
            self.known_n += 1
            if self._debug:
                self._debug.write('%6s  K  known vanilla: %s\n' % ('-' if frame is None else frame, text))
                self._debug.flush()

    def crash_filter(self, text: str, where: str | None) -> incident.Incident | None:
        """The crash caught before the game dies (the daemon's _on_crash_filter, on its own thread, while the faulting
        thread waits): its incident, keyed on the exception code and module (text, where). The daemon makes the dump
        itself (with the exception record): the incident's dump_pending Event is set when it is done, and on_severe
        then only tells the agent. The later detached message counts into this incident."""
        with self.lock:
            inc = self._severe('crash', text, None, where=where, ring_only=True, own_dump=True)
            if inc is not None:
                self._crash_inc, self._crash_t = inc, self.clock()
            return inc

    def _detached(self, ev):
        crash, reason = ev.get('crash'), ev.get('reason') or '?'
        with self.lock:
            filt = self._crash_inc
            if filt is not None:
                # the crash filter's incident is this crash: counted (seen 2 times), no second folder
                self._severe('crash', filt.text, None, where=filt.where, ring_only=True)
                if self.match:
                    self._close_match(None, 'crash')
            elif ev.get('stopping') and not crash:
                # we closed the game (End, Restart, a new start; game.py's stop): finish() closes the match in the
                # person's words ("End pressed"), whichever of the two messages comes first
                self._closing = True
            elif crash or (reason == 'process-terminated' and self.match):
                text = ('the game crashed: %s' % one_line(crash, 300)) if crash else \
                    'the game process ended while a match played (%s)' % reason
                inc = self._severe('crash', text, None, ring_only=True)
                if inc is not None:             # RON Revived's crash files written now join this incident
                    self._crash_inc, self._crash_t = inc, self.clock()
                if self.match:
                    self._close_match(None, 'crash' if crash else 'game closed')
            else:
                if self.match:
                    self._close_match(None, 'game closed')
                self._write('note', 'the game process ended (%s)' % reason)

    # -- the second's tick ----------------------------------------------------------------------------------------
    def tick(self):
        if not self._live():
            return
        self._sample()
        # outside the lock: the status line calls the game, and the game's notices take this lock on their way in
        # (after_notice); held across those calls, it hung the engine (run 2026-12-10-010). _write takes it itself.
        self._status(self.clock())
        with self.lock:
            self._tail_plugins(trigger=True)
            now = self.clock()
            if self._fold and now - self._fold[4] > FOLD_S:
                self._flush_fold()
            if self.match and self._drawn and self.active and not self.paused and not self.window \
                    and not self.waiting and not self._froze and not self._closing \
                    and self._advance_t is not None and now - self._advance_t >= FREEZE_S:
                self._froze = True
                self._severe('freeze', 'freeze: no new frame for %d s while the match plays' % FREEZE_S, None,
                             ring_only=True)
        self._check_revived()
        self._check_guesses()
        if self.after_tick is not None:
            try:
                self.after_tick()
            except Exception:           # the daemon's trouble never stops the tick
                pass
        if self._after_pending and self.clock() >= self._after_pending['due']:
            self._after_report()

    def _after_report(self):
        """The ended match's after-battle report (aftermatch.py): aftermatch.json and aftermatch.txt in the run folder
        (aftermatch-N for a later match of the run), a timeline line, and the receiver told (the window's end screen).
        Never stops the recording."""
        with self.lock:
            pend, self._after_pending = self._after_pending, None
            if not pend:
                return None
            try:
                problems = {'total': sum(self.counts[k] for k in TRIGGER_KINDS), 'severe': self.counts['severe']}
                rep = self.after.report(end_frame=pend['end'], how=pend['how'], rules=self.rules, setup=self.setup,
                                        run=self.run, match=pend['match'], problems=problems,
                                        automation=self.automation, player=self.player)
                stem = 'aftermatch' if pend['match'] <= 1 else 'aftermatch-%d' % pend['match']
                (self.run / (stem + '.json')).write_text(json.dumps(rep, indent=1, default=str), encoding='utf-8')
                (self.run / (stem + '.txt')).write_bytes(aftermatch.text(rep).encode('utf-8'))
                rep['file'] = stem + '.txt'
                self.reports.append(rep)
                self._write('note', 'after-battle report: %s (%s: %s)' % (
                    rep['file'], rep['result'], one_line(rep['reason'], 160)))
            except Exception as e:
                self._write('note', 'after-battle report not written: %s' % one_line(e, 160))
                return None
        if self.on_after:
            try:
                self.on_after(rep)
            except Exception:
                pass
        return rep

    def _check_guesses(self):
        """An incident whose guess.md the agent has written since incident.txt was last written: rewrite it, so its
        guess line says written (docs/debug-sessions.md "The agent's guess")."""
        with self.book.lock:
            new = [i for i in self.book.incidents if not i.guess_seen and i.guess_written()]
            for inc in new:
                try:
                    inc.write_incident_txt()
                except OSError as e:
                    self._write('note', '%s\\incident.txt not written: %s' % (inc.folder, one_line(e, 160)))

    def _status(self, now):
        if not self.match or self.status_line is None or self.frame is None:
            return
        if self.frame - self._status_frame < STATUS_FRAMES:
            return
        if self._status_t is not None and now - self._status_t < STATUS_WALL_S:
            return
        try:
            line = self.status_line()
        except Exception as e:
            line = 'status not read: %s' % one_line(e, 120)
        if line:
            self._status_frame = self.frame
            self._status_t = now
            self._write('status', one_line(line, 1000))

    def _sample(self):
        try:
            f = self.shots.latest(self._last_seq)
        except Exception:
            return
        if f is None:
            return
        self._last_seq = f.seq
        self.ring.add(self.clock(), f)
        with self.lock:
            self._see(f.game_frame)

    def _sample_loop(self):
        while not self._stop.wait(SAMPLE_S):
            if self.ended:
                return
            self._sample()

    def _see(self, f):
        """A frame number from a message or a picture: the game advanced if it is newer (or far older: a new match)."""
        if f is None:
            return
        try:
            f = int(f)
        except (TypeError, ValueError):
            return
        with self.lock:
            if self.frame is None or f > self.frame or f < self.frame - STATUS_FRAMES:
                if self.match and self.frame is not None:
                    self._drawn = True          # a frame after the match's start: it has loaded
                self.frame = f
                self._advance_t = self.clock()
                self._froze = False

    # -- plugin logs ----------------------------------------------------------------------------------------------
    def _tail_plugins(self, trigger):
        for name, t in self._tails.items():
            try:
                size = t['path'].stat().st_size
            except OSError:
                continue
            if size < t['off']:                       # the log was started anew
                t['off'], t['partial'] = 0, b''
            if size == t['off']:
                continue
            try:
                with open(t['path'], 'rb') as fh:
                    fh.seek(t['off'])
                    data = fh.read(min(size - t['off'], PLUGIN_READ_CAP))
            except OSError:
                continue
            t['off'] += len(data)
            out = self.run / 'plugins'
            out.mkdir(exist_ok=True)
            with open(out / name, 'ab') as fh:
                fh.write(data)
            buf = t['partial'] + data
            parts = buf.split(b'\n')
            t['partial'] = parts.pop()
            for raw in parts:
                line = raw.decode('utf-8', 'replace').strip()
                if line and self.plugin_line is not None:
                    try:
                        self.plugin_line(name, line, self.frame)
                    except Exception:           # the reader's trouble never stops the tail
                        pass
                if line and PLUGIN_TRIGGER.search(line):
                    text = '%s: %s' % (name, one_line(line))
                    with self.lock:
                        if trigger:
                            self._trigger('plugin', 'plugin', text, None)
                        else:
                            self._write('plugin', text)
                        self._offer('plugin', text)

    def _crash_listing(self):
        out = {}
        if self.crash and self.crash.is_dir():
            for p in self.crash.rglob('*'):
                if p.is_file():
                    try:
                        st = p.stat()
                        out[str(p.relative_to(self.crash))] = (st.st_size, st.st_mtime_ns)
                    except OSError:
                        pass
        return out

    def _check_revived(self):
        """A new file in RON Revived's crash folder: its crash report (`crash_<date>_<time>.txt` and `.dmp`), an
        incident; a later change to a report already taken (the dump still being written) is copied again. Within
        REVIVED_JOIN_S of a crash incident the new files are that crash's: copied into its revived-crash\\, no
        incident of their own."""
        if not self.crash:
            return
        now = self._crash_listing()
        new, again = {}, []
        with self.lock:
            changed = sorted(rel for rel, sig in now.items() if self._crash_seen.get(rel) != sig)
            self._crash_seen = now
            crash = self._crash_inc if self._crash_t is not None and \
                self.clock() - self._crash_t <= REVIVED_JOIN_S else None
            for rel in changed:
                stem = str(Path(rel).with_suffix(''))
                if stem not in self._revived and crash is not None:
                    self._revived[stem] = crash
                    self._write('note', 'RON Revived wrote a crash report: %s -> %s\\revived-crash' % (
                        stem, crash.folder))
                if stem in self._revived:
                    again.append((self._revived[stem], rel))
                else:
                    new.setdefault(stem, []).append(rel)
        for inc, rel in again:
            self._job('revived-crash copy', lambda inc=inc, rel=rel: self._copy_revived(inc, [rel]))
        for stem, rels in new.items():
            text = 'RON Revived wrote a crash report: %s (%s)' % (stem, ', '.join(Path(r).suffix or r for r in rels))
            inc = self._severe('revived-crash', text, None, inc_text=REVIVED_TEXT, ring_only=True, revived=rels)
            if inc is None:                 # a second report in the session: counted, its files kept with the first
                inc = self.book.find('revived-crash', REVIVED_TEXT)
                if inc is not None:
                    self._job('revived-crash copy', lambda inc=inc, rels=rels: self._copy_revived(inc, rels))
            if inc is not None:
                with self.lock:
                    self._revived[stem] = inc

    def _copy_revived(self, inc, rels):
        if inc.capped:                      # past the session's limit: incident.txt only
            return 0
        d = inc.path / 'revived-crash'
        copied, failed = 0, []
        for rel in rels:
            try:
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.crash / rel, d / rel)
                copied += 1
            except OSError as e:
                failed.append('%s: %s' % (rel, one_line(e, 120)))
        with self.book.lock:
            n = sum(1 for p in d.rglob('*') if p.is_file()) if d.is_dir() else 0
            inc.files['revived-crash\\'] = '%d file%s copied%s' % (n, '' if n == 1 else 's', '; not copied: ' +
                                                                   '; '.join(failed) if failed else '')
            try:
                inc.write_incident_txt()
            except OSError:
                pass
        return copied

    def _copy_crashes(self):
        new = []
        for rel, sig in sorted(self._crash_listing().items()):
            if self._crash_before.get(rel) == sig:
                continue
            dst = self.run / 'plugins' / 'crash' / rel
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.crash / rel, dst)
                new.append(rel)
            except OSError as e:
                self._write('note', 'crash file %s not copied: %s' % (rel, one_line(e, 120)))
        return new

    # -- triggers and screenshots -----------------------------------------------------------------------------------
    def _trigger(self, line_kind, stem_kind, text, frame, ring_only=False, exempt=False, trigger_text=None,
                 inc=None):
        """Write the trigger's line, and take a screenshot unless a limit holds. With an incident the line names
        its folder and the shot goes there (shot.png, before\\)."""
        with self.lock:
            now = self.clock()
            f = frame if frame is not None else self.frame
            self.last_trigger = '%s  %s' % (line_kind, text)
            key = _key(stem_kind, trigger_text or text)
            if not exempt:
                last = self._last_by_key.get(key)
                if (self._last_any is not None and now - self._last_any < ANY_S) or \
                        (last is not None and now - last < SAME_TEXT_S):
                    self._write(line_kind, text, frame)
                    return None
            if self.n_shots >= self.max_shots or self.bytes >= self.max_bytes:
                self._write(line_kind, text if inc is None else '%s -> %s' % (text, inc.folder), frame)
                self.skipped += 1
                self._write('shot', 'shot skipped (limit)', frame)
                if inc is not None:
                    inc.files['shot.png'] = inc.files['before\\'] = 'skipped (limit)'
                return None
            if inc is None:
                stem = '%d-%s' % (f or 0, stem_kind)
                n = 2
                while stem in self._stems:
                    stem = '%d-%s-%d' % (f or 0, stem_kind, n)
                    n += 1
                self._stems.add(stem)
                where = 'shots\\' + stem
            else:
                stem = where = inc.folder
            if not exempt:
                self._last_any = now
                self._last_by_key[key] = now
            self.n_shots += 1
            line = self._write(line_kind, '%s -> %s' % (text, where), frame)
            entry = {'stem': stem, 'line': line, 'file': None, 'before': 0, 'note': None, 'inc': inc}
            self.shot_list.append(entry)
            before = self.ring.snapshot()
            png = not ring_only and self.active
            if not png and not ring_only:
                entry['note'] = 'game window not active: frames before only'
        self._job('screenshot', lambda: self._shoot(entry, before, png, frame))
        return stem

    def _job(self, what, fn):
        """Work for the worker thread (in order), or done at once without one (background=False)."""
        if self._jobs is not None:
            self._jobs.put((what, fn))
        else:
            fn()

    def _work(self):
        while True:
            job = self._jobs.get()
            try:
                if job is None:
                    return
                job[1]()
            except Exception as e:
                self._write('note', '%s failed: %s' % (job[0], one_line(e, 200)))
            finally:
                self._jobs.task_done()

    def _shoot(self, entry, before, png, frame):
        inc = entry.get('inc')
        if inc is None:
            d, rel, base, before_name = self.run / 'shots', 'shots\\', entry['stem'], entry['stem'] + '-before'
        else:
            d, rel, base, before_name = inc.path, inc.folder + '\\', 'shot', 'before'
        d.mkdir(parents=True, exist_ok=True)
        size, parts = 0, []
        if png:
            pic, ext, why = None, None, None
            try:
                pic, ext = self.shots.png(PNG_TIMEOUT_S), 'png'
            except TimeoutError as e:
                why = str(e)
            except Exception as e:             # the 8 MiB slot, or any other PNG failure: JPEG of the same frame
                try:
                    pic, ext = self.shots.png(PNG_TIMEOUT_S, jpeg=JPEG_FALLBACK), 'jpg'
                except Exception as e2:
                    why = '%s; JPEG too: %s' % (e, e2)
            if pic is not None:
                name = '%s.%s' % (base, ext)
                (d / name).write_bytes(pic.data)
                size += len(pic.data)
                entry['file'] = rel + name
                parts.append('%s%s %dx%d' % (rel, name, pic.width, pic.height))
                shot_state = 'written, %dx%d' % (pic.width, pic.height) if ext == 'png' else \
                    'written as shot.jpg, %dx%d (the PNG failed)' % (pic.width, pic.height)
            else:
                entry['note'] = 'no picture: ' + one_line(why, 200)
                parts.append(entry['note'])
                shot_state = entry['note']
        elif entry['note']:
            parts.append(entry['note'])
            shot_state = 'not taken: ' + entry['note']
        else:
            shot_state = 'not taken (the game crashed, froze or died: the frames before only)'
        if before:
            bd = d / before_name
            bd.mkdir(exist_ok=True)
            for i, fr in enumerate(before, 1):
                (bd / ('%02d.jpg' % i)).write_bytes(fr.data)
                size += len(fr.data)
            entry['before'] = len(before)
            parts.append('%d frames before in %s%s (frames %s..%s)'
                         % (len(before), rel, before_name, before[0].game_frame, before[-1].game_frame))
            before_state = '%d frames (frames %s..%s)' % (len(before), before[0].game_frame, before[-1].game_frame)
        else:
            before_state = 'none (no frames in the ring)'
            if not png:
                parts.append('no frames before')
        with self.lock:
            self.bytes += size
            self._write('shot', ', '.join(parts), frame)
        if inc is not None:
            with self.book.lock:
                inc.files['shot.png'], inc.files['before\\'] = shot_state, before_state
                inc.write_incident_txt()

    # -- incidents --------------------------------------------------------------------------------------------------
    def _severe(self, kind, text, frame, *, inc_text=None, where=None, ring_only=False, revived=(), own_dump=False,
                report=None):
        """A severe problem (incident.KINDS): a new incident (its line, shot, and on the worker thread its text
        files and on_severe), or a repeat counted into the first (one folded line). Returns the new Incident.
        own_dump: the caller makes the dump (crash_filter); the incident gets dump_pending, an Event it sets.
        report: a severe Error::report's stack, taken by hooks/you-play.js, kept as the incident's report_stack."""
        with self.lock:
            f = frame if frame is not None else self.frame
            self.last_trigger = 'severe  %s' % text
            try:
                inc = self.book.open(kind, inc_text or text, frame=f, game_time=None if f is None else game_time(f),
                                     where=where, mode='multiplayer' if self.mp else 'single')
            except OSError as e:
                self._write('severe', '%s (no incident folder: %s)' % (text, one_line(e, 160)), frame)
                if kind in ('error', 'fatal'):
                    self._offer(kind, inc_text or text)
                return None
            if inc is None:
                old = self.book.find(kind, inc_text or text, where)
                self._write('severe', '%s again -> %s' % (kind, old.folder if old else 'incidents'), frame)
                return None
            if own_dump:
                inc.dump_pending = threading.Event()    # set by the caller's dump; before the files job can run
            inc.report_stack = report                   # before on_severe's dump reads it (the worker thread)
            if inc.capped:              # past the session's limit: the line and incident.txt only, no shot
                self._write('severe', '%s -> %s (%s: incident.txt only)' % (text, inc.folder, inc.capped), frame)
            else:
                self._trigger('severe', kind, text, frame, ring_only=ring_only, exempt=True, inc=inc)
            offs = self._match_off or (0, 0)
        self._job('incident %02d' % inc.n, lambda: self._incident_files(inc, offs, list(revived)))
        return inc

    def _incident_files(self, inc, offs, revived):
        """On the worker thread: the game's message log line, RON Revived's report, match.txt, installed.txt,
        match-log.txt, incident.txt, then on_severe (the daemon's dump and agent message)."""
        if self.post_line is not None:
            try:
                self.post_line(severe_line(inc.kind))
            except Exception as e:
                self._write('note', 'severe line not posted: %s: %s' % (type(e).__name__, one_line(e, 160)))
        if not inc.capped:              # past the session's limit: no game reads, no log copies (incident.txt only)
            if revived:
                self._copy_revived(inc, revived)
            for name, read in (('match.txt', self.match_text), ('installed.txt', self.installed_text)):
                inc.files[name] = self._text_file(inc.path / name, read)
            try:
                self._match_log(inc, offs)
                inc.files['match-log.txt'] = 'written'
            except Exception as e:
                inc.files['match-log.txt'] = 'not written: %s: %s' % (type(e).__name__, one_line(e, 160))
            try:
                inc.write_incident_txt()
            except OSError as e:
                self._write('note', '%s\\incident.txt not written: %s' % (inc.folder, one_line(e, 160)))
        if self.on_severe is not None:
            try:
                self.on_severe(inc)
            except Exception as e:
                self._write('note', 'severe problem not handed on (%s): %s: %s'
                            % (inc.folder, type(e).__name__, one_line(e, 160)))

    @staticmethod
    def _text_file(path, read):
        if read is None:
            return 'not written (no reader)'
        try:
            text = read()
            path.write_text(str(text or '').replace('\r\n', '\n'), encoding='utf-8', newline='\r\n')
            return 'written'
        except Exception as e:
            return 'not written: %s: %s' % (type(e).__name__, one_line(e, 160))

    def _match_log(self, inc, offs):
        """match-log.txt: the timeline from the current match's start line, the debug output since then, what the
        game log and the plugins' logs gained since the session's start; each its last LOG_CAP bytes."""
        with self.lock:
            self._tail_plugins(trigger=self._live())        # the plugins' last lines (the tick's are up to 1 s old)
            _size(self._tl), _size(self._debug)             # flushed
            tails = list(self._tails)
        L = ['Match log of incident %02d (%s at %s): what the session wrote from the match\'s start up to it.'
             % (inc.n, inc.kind, inc.game_time or '--:--')]

        def section(head, path, off, empty):
            L.extend(['', '== %s ==' % head])
            if path is None:
                L.append(empty)
                return
            text, note = _read_from(path, off)
            if note:
                L.append(note if note.startswith('(') else '(%s %s)' % (Path(path).name, note))
            L.append(text if text else empty)

        section('Timeline', self.run / 'timeline.txt', offs[0], '(no lines)')
        section('Debug output', self.run / 'debug.txt', offs[1], '(no lines)')
        section('Game log (gamelog.txt)', self.game_log, self._game_log_off,
                '(nothing logged since the session started)' if self.game_log else '(no game log known)')
        L.extend(['', '== Plugin logs =='])
        if not tails:
            L.append('(no plugin logs known)')
        for name in tails:
            L.append('-- %s --' % name)
            text, _note = _read_from(self.run / 'plugins' / name, 0)
            L.append(text if text else '(nothing added since the session started)')
        (inc.path / 'match-log.txt').write_text('\n'.join(L) + '\n', encoding='utf-8', newline='\r\n')

    # -- writing --------------------------------------------------------------------------------------------------
    def _live(self):
        return self.started and self.ended is None

    def _fname(self, va):
        if va is None or self.func_name is None:
            return None
        try:
            return self.func_name(int(va, 16) if isinstance(va, str) else int(va))
        except Exception:
            return None

    def _class(self, va):
        name = self._fname(va)
        if not name:
            return None
        return name.rsplit('::', 1)[0] if '::' in name else name

    def _format(self, kind, text, frame):
        return '%s  %6s  %-7s  %s' % (game_time(frame), '-' if frame is None else frame, kind, text)

    def _emit(self, kind, text, frame, count=True):
        line = self._format(kind, text, frame)
        if self._tl:
            self._tl.write(line + '\n')
            self._tl.flush()
        self.lines += 1
        if count:
            self.counts[kind] += 1
        return line

    def _flush_fold(self):
        if self._fold:
            kind, text, n, frame, _t = self._fold
            self._fold = None
            self._emit(kind, '%s (x%d)' % (text, n), frame, count=False)   # _write counted each repeat as it came

    def _note_problem(self, kind, text, frame):
        """Keep the latest problem lines for the window's debug card; a repeat of the last one counts on it (n), as
        the timeline folds it. Under self.lock."""
        last = self.recent[-1] if self.recent else None
        if last is not None and last['kind'] == kind and last['_text'] == text:
            last['n'] += 1
            last['at'] = game_time(frame)
            return
        self.recent.append({'at': game_time(frame), 'kind': kind, 'text': one_line(text, 160), 'n': 1, '_text': text})

    def recent_problems(self) -> list:
        """The latest problem lines, oldest first: [{at: game time, kind, text, n: times in a row}] (RECENT_PROBLEMS
        at most); every one is counted in card()'s warnings, the window's problems."""
        with self.lock:
            return [{k: v for k, v in p.items() if k != '_text'} for p in self.recent]

    def _write(self, kind, text, frame=None):
        """One timeline line; returns it (None when folded into a repeat)."""
        with self.lock:
            f = frame if frame is not None else self.frame
            now = self.clock()
            if kind in TRIGGER_KINDS:
                self._note_problem(kind, text, f)
            if self._prev == (kind, text) and self._prev_t is not None and now - self._prev_t <= FOLD_S:
                self._prev_t = now
                if self._fold:
                    self._fold[2] += 1
                    self._fold[3], self._fold[4] = f, now
                else:
                    self._fold = [kind, text, 1, f, now]
                self.counts[kind] += 1
                return None
            self._flush_fold()
            self._prev, self._prev_t = (kind, text), now
            return self._emit(kind, text, f)

    # -- the end --------------------------------------------------------------------------------------------------
    def finish(self, how: str) -> Path:
        with self.lock:
            if self.ended is not None or not self.started:
                if not self.started and self.ended is None:
                    self.ended = how
                return self.summary_path
            if self.match:
                self._close_match(None, how)
            if self._after_pending:
                self._after_report()            # before the files close: the game is gone, its last words are in
            self.ended = how                     # from here on, nothing new is taken in
        try:
            self._check_revived()               # RON Revived's crash files written as the game died: before the
        except Exception as e:                  # worker stops, so their copy into the crash incident is done
            self._write('note', 'crash folder not read: %s' % one_line(e, 160))
        self._stop.set()
        if self._jobs is not None:
            self._jobs.put(None)
            self._worker.join(timeout=PNG_TIMEOUT_S * 3)
        with self.lock:
            self._tail_plugins(trigger=False)
            new_crash = self._copy_crashes()
            for rel in new_crash:
                self._write('note', 'new crash file: plugins\\crash\\%s' % rel)
            self._write('note', 'run ended: %s' % how)
            self._flush_fold()
            for fh in (self._tl, self._debug):
                try:
                    fh.close()
                except Exception:
                    pass
            self._tl = self._debug = None
            self._write_summary(how, new_crash)
            self._write_run_json(how)
        if self.player == 'you':            # the agent's own game: it is not told as if it were the person's
            try:
                self.say("The person's game ended (%s); logs in %s; read summary.txt first; review only when the "
                         "person asks." % (how, self.run))
            except Exception:
                pass
        return self.summary_path

    def run_info(self) -> dict:
        return {'player': self.player, 'recording': self.recording, 'how_ended': self.ended,
                'incidents': [{'n': i.n, 'kind': i.kind, 'folder': i.folder} for i in self.book.incidents]}

    def card(self) -> dict:
        with self.lock:
            return {'recording': self.recording, 'lines': self.lines,
                    'warnings': sum(self.counts[k] for k in TRIGGER_KINDS), 'shots': self.n_shots,
                    'last': self.last_trigger, 'ended': self.ended, 'run': str(self.run)}

    def _write_run_json(self, how):
        p = self.run / 'run.json'
        try:
            info = json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
            if not isinstance(info, dict):
                info = {}
        except (OSError, ValueError):
            info = {}
        info.update(self.run_info())
        tmp = p.with_suffix('.json.part')
        tmp.write_text(json.dumps(info, indent=1), encoding='utf-8')
        os.replace(tmp, p)

    def _recording_lines(self):
        d = self.run / 'recording'
        files = sorted(d.glob('*.rcx')) if d.is_dir() else []
        if not files:
            return ['no recording in recording\\' + ('' if self.recording else ' (Recording was off)')]
        out = []
        for p in files:
            try:
                with open(p, 'rb') as fh:
                    head = fh.read(2)
                size = p.stat().st_size
            except OSError:
                continue
            state = 'complete (compressed when the game closed it)' if head == b'\x1f\x8b' else \
                'not compressed: the game did not close it, it may be incomplete'
            out.append('recording\\%s, %d bytes, %s' % (p.name, size, state))
        return out

    def _write_summary(self, how, new_crash):
        dur = int(max(0, self.clock() - (self.t0 or 0)))
        L = [('Debug session %s: the person played; the agent did not act.' if self.player == 'you' else
              'Debug session %s: the agent played.') % self.run.name, '',
             'Setup:']
        L += ['  ' + ln for ln in (self.setup.splitlines() or ['(none given)'])]
        L += ['', 'Started %s, ran %d:%02d (wall time). How it ended: %s.' % (self.date0, dur // 60, dur % 60, how)]
        L += ['', 'Matches: %d' % len(self.matches)]
        if not self.matches:
            L.append('  no match played')
        for i, m in enumerate(self.matches, 1):
            a, b = m['start'], m['end']
            length = '' if a is None or b is None else ', %s of game time' % game_time(b - a)
            L.append('  %d. frames %s..%s%s, %s' % (i, '-' if a is None else a, '-' if b is None else b, length,
                                                    m['how'] or how))
        L += ['', 'Recording:'] + ['  ' + ln for ln in self._recording_lines()]
        L += ['', 'Timeline lines per kind (repeats folded into (xN) counted each):']
        L += ['  %-8s %d' % (k, n) for k, n in sorted(self.counts.items())] or ['  (none)']
        if self.known_n:
            L += ['', "Known vanilla messages left out: %d (the stock game's own warnings and script lines, listed "
                      "with their evidence in vanilla.py; each is in debug.txt)" % self.known_n]
        L += ['', 'Screenshots: %d taken, %d skipped by the limit%s' % (
            self.n_shots, self.skipped, '' if self.shot_list else ' (none)')]
        for s in self.shot_list:
            what = s['file'] or s['note'] or 'frames before only'
            if s['before']:
                what += ' + %d frames before' % s['before']
            L.append('  %s' % what)
            L.append('    %s' % (s['line'] or s['stem']))
        L += ['', 'Incidents: %d%s' % (len(self.book.incidents), ' (severe problems; in each folder read '
                                                                 'incident.txt first)' if self.book.incidents else '')]
        if not self.book.incidents:
            L.append('  none')
        for i in self.book.incidents:
            L.append('  %02d  %-13s  %s  %s  %s, guess %s' % (
                i.n, i.kind, i.game_time or '--:--', i.folder,
                'seen once' if i.seen == 1 else 'seen %d times' % i.seen,
                'written' if i.guess_written() else 'not written'))
        L += ['', 'Plugins:']
        for name, t in self._tails.items():
            p = self.run / 'plugins' / name
            grew = p.stat().st_size if p.exists() else 0
            L.append('  %s: %s' % (name, ('%d bytes added, in plugins\\%s' % (grew, name)) if grew else 'nothing added'))
        L.append('  crash files: ' + (', '.join('plugins\\crash\\' + r for r in new_crash) if new_crash else 'none new'))
        L += ['', 'Next: timeline.txt (mm:ss  frame  kind  text), the lines around each screenshot; debug.txt for the '
              'game\'s debug output; open a picture only when the text does not answer.', '']
        self.summary_path.write_text('\r\n'.join(L), encoding='utf-8', newline='')
