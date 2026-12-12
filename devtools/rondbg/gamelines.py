"""The `[Debugger] <kind>: <message>` lines the engine posts in the game's message log, and LineGate, their throttle.

Errors on screen (docs/debug-sessions.md "Errors on screen"): while a match plays, the Recorder (youplay.py; its
recorderinput.py and recorderincidents.py parts) offers every problem that is not severe (a level 1 report, a
script error, a plugin log's error or warning line, a message box not shown) to post_line as
`[Debugger] <kind>: <message>` (line_text), and a severe problem's new incident as `[Debugger] severe problem saved
(<kind>)` (severe_line); on its worker thread. The daemon (recorderops.py) throttles them with a LineGate and hands
them to the game. No class: plain functions and LineGate, used by the Recorder and the daemon.
"""
import re
import threading

from recordertimeline import one_line

# errors on screen (docs/debug-sessions.md "Errors on screen"): `[Debugger] <kind>: <message>` in the game's message
# log, cut to LINE_MAX characters; the same text (digits apart) at most once per LINE_SAME_S, any line at most once
# per LINE_ANY_S, the rest folded into LINE_MORE
LINE_PREFIX = '[Debugger]'
LINE_MAX = 120
LINE_SAME_S = 30.0
LINE_ANY_S = 2.0
LINE_MORE = ' (+%d more, see the timeline)'


def _cut(text, cap):
    """text cut to cap characters, its end replaced by '...' when cut."""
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
        """The line to post now (with the count held back before it), or None when the gate holds it."""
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
        """What is still held, once any_s has passed since the last line: a held line, the bare count, or None."""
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
        """Record text as posted now and return it, with `(+N more ...)` for the more lines held before it."""
        self._held, self._pending = 0, None
        self._last_any = now
        self._last_by_key[re.sub(r'\d+', '', text)] = now
        if len(self._last_by_key) > 500:
            self._last_by_key = {k: t for k, t in self._last_by_key.items() if now - t < self.same_s}
        if not more:
            return _cut(text, LINE_MAX)
        tail = LINE_MORE % more
        return _cut(text, LINE_MAX - len(tail)) + tail
