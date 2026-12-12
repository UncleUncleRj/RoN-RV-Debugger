"""The Recorder of a debug session: whoever plays (the person, You play, or the agent), the debugger writes what
happened (docs/you-play.md; docs/debug-sessions.md: every start is a session).

One Recorder per run, made by the daemon after the start. It gets everything injected (a clock, the capture
as a ShotSource, a way to tell the agent one line, the command decoder, type names, the plugins' log paths, the
crash folder, the status line), so it runs without the game in tests. Thread-safe: on_event comes from the daemon's
feed thread (recorderops.py _you_feed_loop), its 1 s tick and the events op, tick from that tick thread, mark from
an op; screenshots are taken on a worker thread of its own and the ring is sampled every 250 ms by another (both
only with background=True).

This file holds the Recorder's state, its start, tick, mark and end (summary.txt, run.json). The class is built from
four parts, one job each: recordertimeline.py (timeline.txt), recordershots.py (frames, triggers, screenshots),
recorderincidents.py (severe problems, incidents, crash files) and recorderinput.py (the game's messages, matches,
plugin logs, the after-battle report). gamelines.py makes the lines the engine posts in the game's message log.

Other modules and the tests read some names as youplay.<name>: the daemon reads youplay.LineGate, the tests read
LINE_MAX, line_text (gamelines.py), REVIVED_JOIN_S (recorderincidents.py), AFTER_DELAY_S (recorderinput.py) and
reader_shots (recordershots.py). This file imports them, so youplay.<name> is the object its part defines; nothing
patches or rebinds them here.

The run folder (docs/you-play.md "The run folder"):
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

Triggers and their limits: recordershots.py. Errors on screen (the lines offered to the game's message log):
gamelines.py.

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
import shutil
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Callable

import aftermatch
import incident
from recorderincidents import RecorderIncidents
from recorderinput import RecorderInput
from recordershots import FrameRing, PNG_TIMEOUT_S, RING_QUALITY, RING_RATE, RecorderShots, ShotSource
from recordertimeline import FOLD_S, RecorderTimeline, TRIGGER_KINDS, game_time, one_line

# Names other modules and the tests read as youplay.<name>; they live in the files named.
from gamelines import LINE_MAX, LineGate, line_text
from recorderincidents import REVIVED_JOIN_S
from recorderinput import AFTER_DELAY_S
from recordershots import reader_shots

STATUS_FRAMES = 900                 # a status line every 60 s of game time ...
STATUS_WALL_S = 60.0                # ... and never more than once per 60 s of wall time
FREEZE_S = 5.0                      # no new frame for this long while a match plays: a freeze incident

MAX_SHOTS = 200                     # screenshots per run (marks and incidents count)
MAX_BYTES = 500 * 1024 * 1024       # bytes of screenshots per run

RECENT_PROBLEMS = 5                 # the window's debug card lists this many of the latest problem lines


# -- what the daemon passes to the Recorder: the plugin logs, the crash folder, the function namer ---------------------
def default_plugin_logs(game_dir) -> dict:
    """The plugin logs a session tails: {name in the run's plugins\\: path in the game folder}."""
    g = Path(game_dir)
    return {'ron_camera.log': g / 'plugins' / 'RON Revived' / 'ron_camera.log',
            'loader.log': g / 'plugins' / 'loader.log'}


def crash_dir(game_dir) -> Path:
    """RON Revived's crash folder, where it writes its crash reports."""
    return Path(game_dir) / 'plugins' / 'RON Revived' / 'crash'


def func_namer(sym):
    """Symbols -> func_name for the Recorder: caller VA -> 'Class::method' (rise_z.map) or None."""
    def f(va):
        hit = sym.func_at(int(va)) if sym is not None and va is not None else None
        return hit[1].split('(')[0] if hit else None
    return f


def _free_bytes(path):
    """Free bytes on the disk that holds path: the Book's default free_bytes."""
    return shutil.disk_usage(path).free


# -- the Recorder -------------------------------------------------------------------------------------------------------
class Recorder(RecorderInput, RecorderIncidents, RecorderShots, RecorderTimeline):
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
        # severe problems: the daemon's dump and agent message, the game's message log line, the incident's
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
        """Open timeline.txt and debug.txt, note where each plugin log, the crash folder and gamelog.txt stand, write
        the first two note lines (who plays, and the setup when there is one), ask the capture for the ring's
        frames, and start the screenshot worker and the ring sampler. Once."""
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

    # -- marks ----------------------------------------------------------------------------------------------------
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

    # -- the second's tick ----------------------------------------------------------------------------------------
    def tick(self):
        """Once a second (the daemon's tick thread): a frame sample, the status line, the plugin logs, folded repeats
        written out, the freeze check, RON Revived's crash folder, the agent's guesses, after_tick, and a due
        after-battle report."""
        if not self._live():
            return
        self._sample()
        # outside the lock: the status line calls the game, and the game's notices take this lock on their way in
        # (after_notice); held across those calls, a notice waiting for it hangs every call to the game. _write takes
        # it itself.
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

    def _status(self, now):
        """A `status` line (status_line(): the daemon reads the game) every STATUS_FRAMES of game time while a match
        plays, at most once per STATUS_WALL_S."""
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

    def _frame_seen(self, f):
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

    # -- the end --------------------------------------------------------------------------------------------------
    def finish(self, how: str) -> Path:
        """End the run: close the match, write a pending after-battle report, check the crash folder once more, stop
        the worker, copy the plugin logs' and crash folder's new content, then summary.txt and run.json; the agent
        is told when the person played. Returns summary.txt's path; a second call, or one before start, only
        returns it."""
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
        """The keys this Recorder adds to run.json (the daemon merges them into Game.info too)."""
        return {'player': self.player, 'recording': self.recording, 'how_ended': self.ended,
                'incidents': [{'n': i.n, 'kind': i.kind, 'folder': i.folder} for i in self.book.incidents]}

    def card(self) -> dict:
        """The window's debug card: recording on or off, lines written, problems, shots, the last trigger."""
        with self.lock:
            return {'recording': self.recording, 'lines': self.lines,
                    'warnings': sum(self.counts[k] for k in TRIGGER_KINDS), 'shots': self.n_shots,
                    'last': self.last_trigger, 'ended': self.ended, 'run': str(self.run)}

    def _write_run_json(self, how):
        """Merge run_info() into run.json (game.py writes the rest), through a .part file."""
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
        """summary.txt's Recording lines: each replay in recording\\, its size, and whether the game closed it (a
        closed replay is gzip, its first bytes 1F 8B)."""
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
        """summary.txt, what the agent reads first: the setup, the matches, the replay, line counts, screenshots,
        incidents, plugin logs and new crash files."""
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
