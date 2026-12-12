"""The Recorder's frames and screenshots: one part of youplay.py's Recorder (not the Daemon's recorderops.py).

RecorderShots samples the capture into a FrameRing (the last RING_SECONDS of small JPEGs, RING_RATE a second), and
for each trigger writes its timeline line and, on the worker thread, the full-size picture of the next frame (PNG,
JPEG when the PNG fails) with the ring's frames before it, in shots\\ or in an incident's folder. The ShotSource
protocol and reader_shots adapt the capture reader (framebuf.py) for it.

Triggers: a script error in the debug output (writer class from func_name, a script class, and the text an error);
a plugin log line matching PLUGIN_TRIGGER; mark; a severe problem's incident. Not: message boxes, level 1, draw
gaps.
Limits: the same trigger text (digits stripped) once per SAME_TEXT_S; any trigger once per ANY_S (marks and
incidents exempt); max_shots or max_bytes per run (marks and incidents count) -> `shot skipped (limit)`.
"""
import re
import threading
from collections import deque
from typing import Protocol

from recordertimeline import one_line

SAME_TEXT_S = 30.0                  # the same trigger text (digits stripped) takes a shot at most this often
ANY_S = 2.0                         # any trigger takes a shot at most this often

RING_SECONDS, RING_RATE = 5, 4      # the ring keeps the last 5 s of frames, 4 a second
RING_QUALITY = 60                   # JPEG quality of the ring's frames
SAMPLE_S = 0.25                     # the sampler's period
PNG_TIMEOUT_S = 5.0                 # a full-size picture waited for at most this long
JPEG_FALLBACK = 90                  # JPEG quality when the PNG fails (e.g. a 4K frame over the 8 MiB slot)


class ShotSource(Protocol):
    """What the Recorder needs of the capture: ask for the ring's frames, the latest frame, a full-size picture."""

    def want(self, on: bool, rate: int, quality: int) -> None: ...
    def latest(self, after: int | None) -> object | None: ...                 # framebuf.Frame
    def png(self, timeout_s: float, jpeg: int = 0) -> object: ...             # framebuf.Frame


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
    """A ShotSource over a framebuf.FrameReader, or over a callable that gives the current one."""
    return _ReaderShots(reader)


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


def _trigger_key(stem_kind, text):
    """A trigger's key for the SAME_TEXT_S limit: its kind and its text without digits."""
    return stem_kind + ':' + re.sub(r'\d+', '', text)


class RecorderShots:
    """The Recorder's frames, triggers and screenshots."""

    def _sample(self):
        """The capture's newest frame into the ring; its game frame counts as seen."""
        try:
            f = self.shots.latest(self._last_seq)
        except Exception:
            return
        if f is None:
            return
        self._last_seq = f.seq
        self.ring.add(self.clock(), f)
        with self.lock:
            self._frame_seen(f.game_frame)

    def _sample_loop(self):
        """The ring sampler's thread: a sample every SAMPLE_S until the run ends."""
        while not self._stop.wait(SAMPLE_S):
            if self.ended:
                return
            self._sample()

    # -- triggers and screenshots -----------------------------------------------------------------------------------
    def _trigger(self, line_kind, stem_kind, text, frame, ring_only=False, exempt=False, trigger_text=None,
                 inc=None):
        """Write the trigger's line, and take a screenshot unless a limit holds. With an incident the line names
        its folder and the shot goes there (shot.png, before\\)."""
        with self.lock:
            now = self.clock()
            f = frame if frame is not None else self.frame
            self.last_trigger = '%s  %s' % (line_kind, text)
            key = _trigger_key(stem_kind, trigger_text or text)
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
        """The worker thread: runs the jobs in order until None; a failed job is a note line."""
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
        """On the worker thread: the trigger's picture and the ring's frames before it, written to shots\\ or to the
        incident's folder, then the `shot` line naming them (and the incident's incident.txt)."""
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
