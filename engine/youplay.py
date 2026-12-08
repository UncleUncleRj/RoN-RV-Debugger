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

Triggers: Error::report level 2 or 3; a script error in the debug output (writer class from func_name, a script
class, and the text an error); a plugin log line matching PLUGIN_TRIGGER; the game ending while a match plays
(`detached` with a crash or process-terminated: ring only); a freeze (no new frame for FREEZE_S while a match plays,
the window active, not paused: ring only); mark. Not: message boxes, level 1, draw gaps.
Limits: the same trigger text (digits stripped) once per SAME_TEXT_S; any trigger once per ANY_S (marks exempt);
max_shots or max_bytes per run (marks count) -> `shot skipped (limit)`.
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
PLUGIN_READ_CAP = 1 << 20           # bytes read from one plugin log per tick

LEVELS = {1: 'WARNING', 2: 'ERROR', 3: 'FATAL'}
PLUGIN_TRIGGER = re.compile(r'(?i)\b(error|warning|fail(ed)?)\b')
# the script compiler and runtime: the classes whose functions write the scripts' debug output (rise_z.map; the
# compiler's Compiler::comp_error writes "ERROR"/"Warning" lines, the lexer yyFlexLexer/Lexer, the runtime
# ScriptGameInterface*; every class named Script* counts too)
SCRIPT_CLASSES = {'Compiler', 'yyFlexLexer', 'Lexer', 'LexerFileEntry', 'OpCode', 'VarType', 'TriggerType',
                  'StructType', 'ConstType', 'LocalScriptType'}
SCRIPT_ERROR = re.compile(r'(?i)script error|compile error|\berror\b')
TRIGGER_KINDS = ('error', 'warning', 'script', 'plugin')        # the card's "warnings"


class ShotSource(Protocol):
    def want(self, on: bool, rate: int, quality: int) -> None: ...
    def latest(self, after: int | None) -> object | None: ...                 # framebuf.Frame
    def png(self, timeout_s: float, jpeg: int = 0) -> object: ...             # framebuf.Frame


# -- adapters for the daemon ------------------------------------------------------------------------------------------
class _ReaderShots:
    """ShotSource over framebuf.FrameReader: a reader, or a callable giving the current one (or None; e.g.
    `lambda: play.frames(need=False)`), so a reader made later for the same game is picked up, its want renewed."""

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


# -- the Recorder -------------------------------------------------------------------------------------------------------
class Recorder:
    def __init__(self, run: Path, *, clock: Callable[[], float], shots: ShotSource, say: Callable[[str], None],
                 decoder, type_name: Callable[[int], str], plugin_logs: dict, crash_dir: Path | None,
                 status_line: Callable[[], str | None], func_name: Callable[[int], str | None] | None = None,
                 recording: bool = True, background: bool = True, player: str = 'you'):
        if player not in ('agent', 'you'):
            raise ValueError("player must be 'agent' or 'you'")
        self.player = player                # who plays the session's game
        self.run = Path(run)
        self.clock, self.shots, self.say = clock, shots, say
        self.decoder, self.type_name = decoder, type_name
        self.plugin_logs = dict(plugin_logs or {})
        self.crash = Path(crash_dir) if crash_dir else None
        self.status_line, self.func_name = status_line, func_name
        self.recording, self.background = recording, background
        self.max_shots, self.max_bytes = MAX_SHOTS, MAX_BYTES
        self.lock = threading.RLock()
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
        self.mp = False
        # bookkeeping
        self.setup = ''
        self.t0 = None
        self.date0 = None
        self.counts = Counter()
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
        self._status_frame = 0
        self._status_t = None
        self._last_seq = None
        self._tails = {}
        self._crash_before = {}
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
                self._see(ev.get('frame'))
                self._write('msgbox', '"%s": %s' % (one_line(ev.get('caption'), 80), one_line(ev.get('text'))))
            elif typ == 'detached':
                self._detached(ev)
            elif typ in ('event', 'note'):
                self._see(ev.get('frame'))
                self._write(typ, one_line(ev.get('text')), ev.get('frame'))
        except Exception as e:                    # a bad message never stops the recording
            self._write('note', 'recorder could not read a %s message: %s' % (typ, one_line(e, 120)))

    def note(self, text: str):
        if self._live():
            self._write('note', one_line(text))

    def mark(self, source: str = 'key'):
        if not self._live():
            return
        with self.lock:
            if self.player == 'agent':      # the agent's game: the agent's mark, or the person's from the window
                text = 'marked by the agent' if source == 'agent' else 'marked by the person (%s)' % source
            else:
                text = 'marked by you' + ('' if source == 'key' else ' (%s)' % source)
            self._trigger('mark', 'mark', text, None, exempt=True)

    def _you(self, ev):
        kind = ev.get('kind')
        f = ev.get('frame')
        self._see(f)
        if kind == 'cmd':
            if self.mp:
                return
            line = self.decoder.feed(ev, self.type_name)
            if line:
                self._write('cmd', line, f)
        elif kind == 'error':
            level = int(ev.get('level') or 0)
            msg = one_line(ev.get('text'))
            where = self._fname(ev.get('caller'))
            text = '%s: %s%s' % (LEVELS.get(level, 'level %d' % level), msg, ' [%s]' % where if where else '')
            if level >= 2:
                self._trigger('error', 'error', text, f, trigger_text=msg)
            else:
                self._write('warning', text, f)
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
        elif kind == 'match':
            self._match(bool(ev.get('on')), f)
        elif kind == 'mp':
            self.mp = bool(ev.get('on', True))
            if self.mp:
                self._write('note', 'multiplayer match: commands not logged', f)
        elif kind == 'record':
            self._write('note', 'the game records this match' +
                        (' (forced in memory: the profile option Record games is off)' if ev.get('forced') else ''),
                        f)
        else:
            self._write('note', 'you hook %s: %s' % (kind, one_line(json.dumps(ev, default=str), 200)), f)

    def _match(self, on, f):
        with self.lock:
            if on == self.match:
                return
            self.match = on
            if on:
                self.mp = False
                self.matches.append({'start': f, 'end': None, 'how': None})
                self._status_frame = f or 0
                self._advance_t = self.clock()
                self._froze = False
                self._write('match', 'match started (%d)' % len(self.matches), f)
            else:
                self._close_match(f, 'ended in the game (victory, defeat or quit to the menu)')

    def _close_match(self, f, how):
        if self.matches and self.matches[-1]['end'] is None:
            self.matches[-1]['end'] = f if f is not None else self.frame
            self.matches[-1]['how'] = how
        self.match = False
        self._write('match', 'match ended: %s' % how, f)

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
        if SCRIPT_ERROR.search(msg):
            self._trigger('script', 'script', msg, f)
        else:
            self._write('script', msg, f)

    def _detached(self, ev):
        crash, reason = ev.get('crash'), ev.get('reason') or '?'
        with self.lock:
            if crash or (reason == 'process-terminated' and self.match):
                text = ('the game crashed: %s' % one_line(crash, 300)) if crash else \
                    'the game process ended while a match played (%s)' % reason
                self._trigger('error', 'crash', text, None, ring_only=True)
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
        with self.lock:
            self._tail_plugins(trigger=True)
            now = self.clock()
            if self._fold and now - self._fold[4] > FOLD_S:
                self._flush_fold()
            self._status(now)
            if self.match and self.active and not self.paused and not self.window and not self._froze \
                    and self._advance_t is not None and now - self._advance_t >= FREEZE_S:
                self._froze = True
                self._trigger('error', 'freeze', 'freeze: no new frame for %d s while the match plays' % FREEZE_S,
                              None, ring_only=True)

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
                if line and PLUGIN_TRIGGER.search(line):
                    text = '%s: %s' % (name, one_line(line))
                    with self.lock:
                        if trigger:
                            self._trigger('plugin', 'plugin', text, None)
                        else:
                            self._write('plugin', text)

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
    def _trigger(self, line_kind, stem_kind, text, frame, ring_only=False, exempt=False, trigger_text=None):
        """Write the trigger's line, and take a screenshot unless a limit holds."""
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
                self._write(line_kind, text, frame)
                self.skipped += 1
                self._write('shot', 'shot skipped (limit)', frame)
                return None
            stem = '%d-%s' % (f or 0, stem_kind)
            n = 2
            while stem in self._stems:
                stem = '%d-%s-%d' % (f or 0, stem_kind, n)
                n += 1
            self._stems.add(stem)
            if not exempt:
                self._last_any = now
                self._last_by_key[key] = now
            self.n_shots += 1
            line = self._write(line_kind, '%s -> shots\\%s' % (text, stem), frame)
            entry = {'stem': stem, 'line': line, 'file': None, 'before': 0, 'note': None}
            self.shot_list.append(entry)
            before = self.ring.snapshot()
            png = not ring_only and self.active
            if not png and not ring_only:
                entry['note'] = 'game window not active: frames before only'
        job = (entry, before, png, frame)
        if self._jobs is not None:
            self._jobs.put(job)
        else:
            self._shoot(*job)
        return stem

    def _work(self):
        while True:
            job = self._jobs.get()
            try:
                if job is None:
                    return
                self._shoot(*job)
            except Exception as e:
                self.note('screenshot failed: %s' % e)
            finally:
                self._jobs.task_done()

    def _shoot(self, entry, before, png, frame):
        d = self.run / 'shots'
        d.mkdir(exist_ok=True)
        stem, size, parts = entry['stem'], 0, []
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
                name = '%s.%s' % (stem, ext)
                (d / name).write_bytes(pic.data)
                size += len(pic.data)
                entry['file'] = 'shots\\' + name
                parts.append('shots\\%s %dx%d' % (name, pic.width, pic.height))
            else:
                entry['note'] = 'no picture: ' + one_line(why, 200)
                parts.append(entry['note'])
        elif entry['note']:
            parts.append(entry['note'])
        if before:
            bd = d / (stem + '-before')
            bd.mkdir(exist_ok=True)
            for i, fr in enumerate(before, 1):
                (bd / ('%02d.jpg' % i)).write_bytes(fr.data)
                size += len(fr.data)
            entry['before'] = len(before)
            parts.append('%d frames before in shots\\%s-before (frames %s..%s)'
                         % (len(before), stem, before[0].game_frame, before[-1].game_frame))
        elif not png:
            parts.append('no frames before')
        with self.lock:
            self.bytes += size
            self._write('shot', ', '.join(parts), frame)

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

    def _emit(self, kind, text, frame):
        line = self._format(kind, text, frame)
        if self._tl:
            self._tl.write(line + '\n')
            self._tl.flush()
        self.lines += 1
        self.counts[kind] += 1
        return line

    def _flush_fold(self):
        if self._fold:
            kind, text, n, frame, _t = self._fold
            self._fold = None
            self._emit(kind, '%s (x%d)' % (text, n), frame)

    def _write(self, kind, text, frame=None):
        """One timeline line; returns it (None when folded into a repeat)."""
        with self.lock:
            f = frame if frame is not None else self.frame
            now = self.clock()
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
            self.ended = how                     # from here on, nothing new is taken in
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
        return {'player': self.player, 'recording': self.recording, 'how_ended': self.ended}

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
        L += ['', 'Screenshots: %d taken, %d skipped by the limit%s' % (
            self.n_shots, self.skipped, '' if self.shot_list else ' (none)')]
        for s in self.shot_list:
            what = s['file'] or s['note'] or 'frames before only'
            if s['before']:
                what += ' + %d frames before' % s['before']
            L.append('  %s' % what)
            L.append('    %s' % (s['line'] or s['stem']))
        L += ['', 'Plugins:']
        for name, t in self._tails.items():
            p = self.run / 'plugins' / name
            grew = p.stat().st_size if p.exists() else 0
            L.append('  %s: %s' % (name, ('%d bytes added, in plugins\\%s' % (grew, name)) if grew else 'nothing added'))
        L.append('  crash files: ' + (', '.join('plugins\\crash\\' + r for r in new_crash) if new_crash else 'none new'))
        L += ['', 'Next: timeline.txt (mm:ss  frame  kind  text), the lines around each screenshot; debug.txt for the '
              'game\'s debug output; open a picture only when the text does not answer.', '']
        self.summary_path.write_text('\r\n'.join(L), encoding='utf-8', newline='')
