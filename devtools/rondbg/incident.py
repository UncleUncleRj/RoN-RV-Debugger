"""Incidents of a debug session: the severe problems (docs/debug-sessions.md "Severe problems", "The incident folder").

A Book per run folder decides what is a new incident and what a repeat, keeps the session's caps, and writes each
incident's folder `incidents\\NN-mm.ss-kind` with its `incident.txt` (written at once and rewritten as the other files
come, so a folder whose dump never came still says what is missing). The Recorder (youplay.py, recorderincidents.py)
fills the folder; the daemon adds the dump and tells the agent (its on_severe).

Identity: kind, the text with digits stripped, and the calling function (key()). A repeat counts (`seen`, `last`) and
rewrites incident.txt; it makes no new folder. Marks are always new. Caps per session: max_incidents incidents and
max_dump_bytes of dumps, and nothing more when the run folder's drive would drop below min_free; an incident opened
past a cap (`capped`: may_dump()'s reason) gets a folder with incident.txt only, saying why, and every other file
"skipped". A cap reached after the incident opened skips only its dump (may_dump() again at the dump). Thread-safe
(one lock per Book).
"""
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

KINDS = ('crash', 'freeze', 'fatal', 'error', 'revived-crash', 'mark')
MAX_INCIDENTS = 20
MAX_DUMP_BYTES = 500 * 2 ** 20
MIN_FREE = 2 * 2 ** 30
DUMP_ROOM = 64 * 2 ** 20            # room kept for the dump itself: "would drop below" min_free
LEVELS = {'fatal': '3 (FATAL)', 'error': '2 (ERROR)'}
MODES = {'single': 'single player', 'multiplayer': 'multiplayer debug'}
PLAYERS = {'you': 'the person', 'agent': 'the agent'}
# incident.txt's file list, in this order; a state is what happened to the file
FILES = ('shot.png', 'before\\', 'match.txt', 'installed.txt', 'match-log.txt', 'dump.txt', 'game.dmp')
NOT_YET = 'not made yet'


def key(kind: str, text: str, where: str | None) -> str:
    """A problem's identity: its kind, its text with numbers stripped, and the calling function."""
    return '%s|%s|%s' % (kind, re.sub(r'\d+', '', str(text or '')), where or '')


def _mmss(frame):
    """Game time mm:ss of a frame (15 frames a game second), or None without one."""
    if frame is None:
        return None
    s = max(0, int(frame)) // 15
    return '%02d:%02d' % (s // 60, s % 60)


class Incident:
    """One incident: its identity, its folder under the run folder and the state of each of its files."""

    def __init__(self, book, n, kind, text, where, frame, game_time, mode, key_, wall):
        self._book = book
        self.n, self.kind, self.text, self.where = n, kind, text, where
        self.frame, self.game_time, self.mode, self.key = frame, game_time, mode, key_
        self.wall = wall
        self.seen, self.last = 1, game_time
        name = '%02d-%s-%s' % (n, (game_time or 'xx:xx').replace(':', '.').replace('-', 'x'), kind)
        self.folder = 'incidents\\' + name                  # relative to the run folder, as the timeline names it
        self.path = Path(book.run) / 'incidents' / name
        self.files = {f: NOT_YET for f in FILES}            # file -> state
        # a severe Error::report's own stack, taken by hooks/you-play.js at the report (before its box is answered and
        # the thread moves on): {thread_id, level, text, frames, regs}; the dump's first section (dumptext.compose)
        self.report_stack = None
        # why the agent is not asked for a guess ('limit': past the session's cap, IncidentOps._tell_severe), or None
        self.guess_note = None
        self.guess_seen = False             # guess.md was there when incident.txt was last written
        # why this folder holds incident.txt only ('limit' or 'less than 2 GB free': Book.open past a cap), or None
        self.capped = None
        self.early = False                  # opened by the daemon before the session's Recorder existed (a crash
                                            # while loading): the Recorder names it in its timeline when it starts

    @property
    def book(self):
        """The session's Book (its lock, may_dump, add_dump_bytes)."""
        return self._book

    def guess_written(self) -> bool:
        """Whether the agent's guess.md is in the folder."""
        return (self.path / 'guess.md').exists()

    def text_lines(self):
        """incident.txt's lines."""
        level = LEVELS.get(self.kind)
        L = ['Incident %02d: %s' % (self.n, self.kind), '',
             'Kind: %s' % self.kind,
             'Text: %s' % self.text]
        if level:
            L.append('Level: %s' % level)
        L += ['Where: %s' % (self.where or 'not known'),
              'Game time: %s, frame %s' % (self.game_time or '--:--', '-' if self.frame is None else self.frame),
              'Wall clock: %s' % self.wall,
              'Mode: %s' % MODES.get(self.mode, self.mode),
              'Who played: %s' % PLAYERS.get(self._book.player, self._book.player or 'not known'),
              'This problem: %s' % ('seen once' if self.seen == 1 else
                                    'seen %d times, last at %s' % (self.seen, self.last or '--:--')),
              'Guess: %s' % self._guess_state()]
        if self.capped:
            L.append('Limit: %s: this folder holds incident.txt only (no shot, match details, logs or dump)'
                     % self._cap_text())
        L += ['', 'Files (read this file first, then dump.txt and match-log.txt):']
        width = max(len(f) for f in self.files)
        L += ['  %-*s  %s' % (width, f, s) for f, s in self.files.items()]
        return L

    def _cap_text(self):
        """Why the folder is capped, in words."""
        if self.capped == 'limit':
            book = self._book
            return "past the session's limit (%d incidents or %d MB of dumps)" % (
                book.max_incidents, book.max_dump_bytes // 2 ** 20)
        return "%s on the run folder's drive" % self.capped

    def _guess_state(self):
        """The Guess line's state (and guess_seen updated)."""
        self.guess_seen = self.guess_written()
        if self.guess_seen:
            return 'written (guess.md)'
        if self.guess_note:
            return 'no agent guess (%s)' % self.guess_note
        return 'no agent guess yet (the agent writes guess.md here)'

    def write_incident_txt(self):
        """incident.txt, written whole each time (a part file, then replaced)."""
        with self._book.lock:
            self.path.mkdir(parents=True, exist_ok=True)
            p = self.path / 'incident.txt'
            tmp = self.path / 'incident.txt.part'
            tmp.write_text('\r\n'.join(self.text_lines()) + '\r\n', encoding='utf-8', newline='')
            os.replace(tmp, p)


class Book:
    """One run folder's incidents: new or repeat, the session's caps, and the lock every folder write takes."""

    def __init__(self, run: Path, *, clock: Callable[[], float], free_bytes: Callable[[Path], int],
                 max_incidents=MAX_INCIDENTS, max_dump_bytes=MAX_DUMP_BYTES, min_free=MIN_FREE,
                 player: str | None = None):
        self.run = Path(run)
        self.clock, self.free_bytes = clock, free_bytes
        self.max_incidents, self.max_dump_bytes, self.min_free = max_incidents, max_dump_bytes, min_free
        self.player = player                # 'you' or 'agent', for incident.txt
        self.lock = threading.RLock()
        self.incidents = []                 # in order; incidents[i].n == i + 1
        self.dump_bytes = 0
        self._by_key = {}

    def open(self, kind, text, *, frame, game_time, where=None, mode='single') -> Incident | None:
        """A new incident (its folder and incident.txt written), or None for a repeat (its count and last time go
        up and its incident.txt is rewritten). Past a cap (may_dump) the new incident is capped: incident.txt only."""
        if kind not in KINDS:
            raise ValueError('not an incident kind: %r' % (kind,))
        when = game_time if game_time is not None else _mmss(frame)
        problem_key = key(kind, text, where)
        with self.lock:
            old = self._by_key.get(problem_key) if kind != 'mark' else None
            if old is not None:
                old.seen += 1
                old.last = when
                try:
                    old.write_incident_txt()
                except OSError:
                    pass
                return None
            wall = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.clock()))
            incident = Incident(self, len(self.incidents) + 1, kind, text, where, frame, when, mode, problem_key, wall)
            self.incidents.append(incident)
            if kind != 'mark':
                self._by_key[problem_key] = incident
            why = self.may_dump(incident)
            if why:
                incident.capped = why
                incident.files = {f: 'skipped (%s)' % why for f in FILES}
            incident.write_incident_txt()
            return incident

    def find(self, kind, text, where=None) -> Incident | None:
        """The incident a repeat counted into (None for marks, which never repeat)."""
        with self.lock:
            return self._by_key.get(key(kind, text, where))

    def may_dump(self, inc) -> str | None:
        """None: the dump may be made; else why not ('limit' or 'less than 2 GB free')."""
        with self.lock:
            if inc.n > self.max_incidents or self.dump_bytes >= self.max_dump_bytes:
                return 'limit'
        try:
            free = self.free_bytes(self.run)
        except OSError:
            return None                     # not known: the dump is small, make it
        if free - DUMP_ROOM < self.min_free:
            return 'less than %d GB free' % (self.min_free // 2 ** 30)
        return None

    def add_dump_bytes(self, n):
        """Count a dump's n bytes against max_dump_bytes."""
        with self.lock:
            self.dump_bytes += max(0, int(n))
