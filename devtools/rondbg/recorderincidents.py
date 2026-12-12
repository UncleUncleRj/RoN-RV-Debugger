"""The Recorder's severe problems: one part of youplay.py's Recorder (not the Daemon's recorderops.py).

RecorderIncidents opens an incident for each new severe problem in the session's Book (incident.py) and fills its
folder on the worker thread: the line for the game's message log, match.txt, installed.txt, match-log.txt,
incident.txt, then on_severe (the daemon's dump and agent message). It also watches RON Revived's crash folder
(a new crash report is an incident, or joins a crash incident opened just before) and copies the folder's new
files into the run at the end.
"""
import os
import shutil
import threading
from pathlib import Path

import incident
from gamelines import severe_line
from recordertimeline import game_time, one_line

LOG_CAP = 2 << 20                   # bytes of one log in an incident's match-log.txt (its end kept)

REVIVED_TEXT = 'RON Revived crash report'           # a revived-crash incident's identity: one per session
REVIVED_JOIN_S = 60.0               # RON Revived's crash files this soon after a crash incident go into its folder


def flushed_size(fh):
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


class RecorderIncidents:
    """The Recorder's incidents and crash files."""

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

    # -- RON Revived's crash folder -------------------------------------------------------------------------------
    def _crash_listing(self):
        """{path relative to the crash folder: (size, mtime_ns)} of every file in it."""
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
        """Copy RON Revived's crash files rels into the incident's revived-crash\\ and note them in its incident.txt.
        -> files copied."""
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
        """At the run's end: the crash folder's files that are new or changed since the start, copied into the run's
        plugins\\crash\\. -> their relative paths."""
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

    # -- a severe problem's incident and its files ----------------------------------------------------------------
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
        """Write read()'s text to path (CRLF); -> its state for incident.txt."""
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
            flushed_size(self._tl), flushed_size(self._debug)   # flushed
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
