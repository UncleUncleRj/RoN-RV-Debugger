"""The Recorder's timeline: one part of youplay.py's Recorder (not the Daemon's recorderops.py).

RecorderTimeline writes timeline.txt (`mm:ss  frame  kind  text`), folds a line repeated within FOLD_S into one
`(xN)` line, counts the lines per kind and keeps the latest problem lines for the window's debug card. It also
holds the small helpers every part uses: one_line, game_time, and the caller-address names (func_name).
"""
import re

FPS = 15                            # game frames per second of game time

FOLD_S = 1.0                        # a line repeated within this many seconds is folded into (xN)

TEXT_CAP = 400                      # characters of one timeline text

REPORT_CAP = 8000                   # and of a report the agent was handed

TRIGGER_KINDS = ('severe', 'warning', 'script', 'plugin')       # the card's "warnings"


def one_line(text, cap=TEXT_CAP):
    """text on one line (whitespace runs made one space), cut to cap characters with '...'."""
    s = re.sub(r'\s+', ' ', str(text or '')).strip()
    return s if len(s) <= cap else s[:cap - 3] + '...'


def game_time(frame):
    """mm:ss of game time at frame (FPS frames a second); '--:--' when no frame is known."""
    if frame is None:
        return '--:--'
    s = max(0, int(frame)) // FPS
    return '%02d:%02d' % (s // 60, s % 60)


class RecorderTimeline:
    """The Recorder's timeline.txt writing."""

    def _live(self):
        """True between start and finish: the only time the Recorder takes anything in."""
        return self.started and self.ended is None

    def _function_at(self, va):
        """'Class::method' of a caller address (func_name, rise_z.map), or None."""
        if va is None or self.func_name is None:
            return None
        try:
            return self.func_name(int(va, 16) if isinstance(va, str) else int(va))
        except Exception:
            return None

    def _class_at(self, va):
        """The class of a caller address's function, or None."""
        name = self._function_at(va)
        if not name:
            return None
        return name.rsplit('::', 1)[0] if '::' in name else name

    def _format(self, kind, text, frame):
        """A timeline line: `mm:ss  frame  kind  text`."""
        return '%s  %6s  %-7s  %s' % (game_time(frame), '-' if frame is None else frame, kind, text)

    def _emit(self, kind, text, frame, count=True):
        """Write one line to timeline.txt as it is, and count it."""
        line = self._format(kind, text, frame)
        if self._tl:
            self._tl.write(line + '\n')
            self._tl.flush()
        self.lines += 1
        if count:
            self.counts[kind] += 1
        return line

    def _flush_fold(self):
        """Write the folded repeats, if any, as one `(xN)` line."""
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

    def handed_over(self, text):
        """A text the plan gave the agent, whole, as one line at the time it was given."""
        with self.lock:
            if self._live():
                self._write('report', one_line(str(text).replace('\n', ' / '), REPORT_CAP))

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
