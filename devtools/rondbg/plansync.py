"""The sync desk: published reports held in memory, the runner's stamp, the wait and the out-of-sync test.

The runner publishes a finished report at each sync time (game seconds) and stamps every second of wall time,
on pause too. The agent's call sleeps in `collect`. A report that is not there in time means the two are out of
sync: the stamp is old, or the game is past the sync time with nothing published. The clock gives wall seconds.
"""
import collections
import threading
import time

from board import gametime

EVERY = 60.0            # game seconds between reports until the agent says otherwise
EVERY_MIN, EVERY_MAX = 10, 300
KEEP = 20               # reports kept until they are handed over
STALE_S = 5.0           # wall seconds after which a stamp says the runner or the game has stopped
LATE_S = 3.0            # game seconds past the sync time a report may take
TICK_S = 0.1            # a sleeping collect looks again this often: a stopped runner wakes nobody


class Desk:
    """Thread safe: every method holds the one condition."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._cond = threading.Condition()
        self._reset_line = None
        self._start()

    def _start(self):
        """The state of a new match."""
        self._every = EVERY
        self._scheduled = False             # the sync times count from the agent's word or the first stamp
        self.next_due = EVERY
        self.number = 0                     # the last report published
        self._last_t = None
        self._waiting = collections.deque(maxlen=KEEP)      # (number, text) not handed over
        self._stamp = None                  # (wall, t, trouble)
        self._since = self._clock()

    def _schedule(self, t):
        self.next_due = (t // self._every + 1) * self._every
        self._scheduled = True

    def set_every(self, seconds, t):
        if not EVERY_MIN <= seconds <= EVERY_MAX:
            raise ValueError('sync every %d to %d game seconds, not %s' % (EVERY_MIN, EVERY_MAX, seconds))
        with self._cond:
            self._every = seconds
            self._schedule(t)
            self._cond.notify_all()

    def due(self, t):
        with self._cond:
            return t >= self.next_due

    def publish(self, text, t, early):
        """Keep a finished report and wake the sleeper; an early one leaves the sync times where they are."""
        with self._cond:
            self.number += 1
            self._last_t = t
            self._waiting.append((self.number, text))
            if not early:
                self._schedule(t)
            self._cond.notify_all()
            return self.number

    def stamp(self, t, paused, trouble=None):
        """The runner is alive at game time t. A pause needs no rule of its own: t stands still."""
        with self._cond:
            if not self._scheduled:
                self._schedule(t)
            self._stamp = (self._clock(), t, trouble)
            self._cond.notify_all()

    def reset(self, reason):
        """A new match: nothing of the old one is handed over, and the next collect says why."""
        with self._cond:
            self._start()
            self._reset_line = reason
            self._cond.notify_all()

    def now(self, text, t):
        """The report as it stands: published early and handed over with any that wait."""
        with self._cond:
            self.publish(text, t, True)
            return self.collect(0, lambda: False)

    def collect(self, wait_s, stop):
        """Sleep until there is something to tell, for at most wait_s. Only a report is marked as handed over."""
        with self._cond:
            end = self._clock() + wait_s
            while not stop():
                if self._reset_line is not None:
                    line, self._reset_line = self._reset_line, None
                    return {'kind': 'reset', 'line': line}
                if self._waiting:
                    numbers, texts = map(list, zip(*self._waiting))
                    self._waiting.clear()
                    return {'kind': 'report', 'numbers': numbers, 'texts': texts}
                line = self._late()
                if line:
                    return {'kind': 'late', 'line': line}
                left = end - self._clock()
                if left <= 0:
                    break
                self._cond.wait(min(TICK_S, left))
            return {'kind': 'pending'}

    def _late(self):
        """The OUT OF SYNC line when the report is missing, else None."""
        wall, t, trouble = self._stamp or (self._since, None, None)
        if self._clock() - wall > STALE_S:
            trouble = trouble or 'the runner stopped'
        elif t is None or t <= self.next_due + LATE_S:
            return None
        line = 'OUT OF SYNC: report %d was due at %s; ' % (self.number + 1, gametime(self.next_due))
        line += 'the last is %d, from %s' % (self.number, gametime(self._last_t)) if self.number else 'none yet'
        return line + (' (%s)' % trouble if trouble else '')
