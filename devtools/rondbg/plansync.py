"""The sync desk: published reports held in memory, the runner's stamp, the wait and the out-of-sync test.

The runner publishes a finished report at each sync time (game seconds) and stamps every second of wall time,
on pause too. The sync times are `every` apart and count from the agent's word; a report that goes out early puts the
next one off, so that none follows another by less than `every`. The agent's call sleeps in `collect`. A report that
is not there in time means the two are out of sync: the stamp is old, or the game is past the sync time with nothing
published. The clock gives wall seconds.

The quiet sync: an on-time report that the agent answers with nothing for the plan puts the next one off, further each
time in a row (QUIET_MAX), for every report costs the agent a reply and what is urgent goes out early anyway. An early
report or a call that brings something for the plan ends it.

A batch handed over is kept with the number of the call that took it, until settle() is told which answer came
through last: one that was lost on its way waits again, in front of the newer ones. Only the last call takes reports,
and only once: an older one can still be at work, and what it took would be lost with its answer.
"""
import collections
import threading
import time

from board import gametime

EVERY = 60.0            # game seconds between reports until the agent says otherwise
EVERY_MIN, EVERY_MAX = 10, 300
QUIET_MAX = 2           # quiet answers in a row that count: the next report comes up to 1 + this many `every` later
KEEP = 20               # reports kept until they are handed over
STALE_S = 5.0           # wall seconds of silence, or of unbroken trouble, that mean out of sync
LATE_S = 3.0            # game seconds past the sync time a report may take
STOPPED = 'the runner stopped'
TICK_S = 0.1            # a sleeping collect looks again this often: a stopped runner wakes nobody


def check_every(seconds):
    """seconds when they can be sync times, else ValueError."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not EVERY_MIN <= seconds <= EVERY_MAX:
        raise ValueError('sync every %d to %d game seconds, not %s' % (EVERY_MIN, EVERY_MAX, seconds))
    return seconds


class Desk:
    """Thread safe: every method holds the one condition."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._cond = threading.Condition()
        self._reset_line = None
        self._out = None                    # (call, [entry of _waiting]): handed over, not known to have arrived
        self._last = 0                      # the last call that came
        self._start()

    def _start(self):
        """The state of a new match."""
        self._every = EVERY
        self._scheduled = False             # whether the agent's word or a stamp has set next_due
        self.next_due = EVERY
        self.number = 0                     # the last report published
        self._last_t = None
        self._waiting = collections.deque(maxlen=KEEP)      # (number, text, t; None for an early one) not handed over
        self._streak = 0                    # on-time reports in a row that were answered with nothing for the plan
        self._stretched = False             # whether next_due was put off for that
        self._unanswered = None             # t of the on-time report handed over last, until an answer or an early one
        self._stamp = None                  # (wall, t, trouble)
        self._waited = None                 # wall time of the first collect: a new runner has from then to stamp
        self._troubled = None               # wall time the unbroken trouble began

    def _count_from(self, t):
        self.next_due = t + self._every
        self._scheduled = True

    def _end_quiet(self):
        """The next sync time is `every` after the last report again; at once when that is past, not in arrears."""
        self._streak, self._unanswered = 0, None
        if self._stretched:
            self._stretched = False
            t = self._stamp[1] if self._stamp else 0
            self.next_due = min(self.next_due, max(self._last_t + self._every, t))

    def _stay_quiet(self):
        """The on-time report handed over last was answered with nothing for the plan."""
        t, self._unanswered = self._unanswered, None
        if t is None or self._last_t is None:       # or the report of a match that is over
            return
        self._streak = min(self._streak + 1, QUIET_MAX)
        due = t + min(self._every * (1 + self._streak), EVERY_MAX)
        if due > max(self.next_due, self._last_t + self._every):
            self.next_due, self._stretched = due, True

    def acted(self):
        """The agent gave an order outside `plan` (a program's, a tool's): that is not a quiet answer."""
        with self._cond:
            self._end_quiet()
            self._cond.notify_all()

    @property
    def quiet(self):
        """Game seconds from the last report to the next one when that was put off for quiet answers, else 0."""
        with self._cond:
            return round(self.next_due - self._last_t) if self._stretched else 0

    def set_every(self, seconds, t):
        check_every(seconds)
        with self._cond:
            self._end_quiet()
            self._every = seconds
            self._count_from(t)
            self._cond.notify_all()

    @property
    def every(self):
        with self._cond:
            return self._every

    @property
    def unhanded(self):
        """How many reports wait to be handed over."""
        with self._cond:
            return len(self._waiting)

    def due(self, t):
        with self._cond:
            return t >= self.next_due

    def put_off(self, t):
        """An early report goes out at t: the next sync time is `every` after it, or later when it was already."""
        with self._cond:
            self._end_quiet()
            self._count_from(max(t, self.next_due - self._every))

    def publish(self, text, t, early):
        """Keep a finished report and wake the sleeper; an early one puts the next sync time off."""
        with self._cond:
            self.number += 1
            self._last_t = t
            self._waiting.append((self.number, text, None if early else t))
            if early:
                self.put_off(t)
            elif self._stretched:           # the streak goes on; only an answer puts the next one off
                self._stretched = False
                self.next_due = min(self.next_due, t + self._every)
            while self.next_due <= t:
                self.next_due += self._every
            self._cond.notify_all()
            return self.number

    def stamp(self, t, paused, trouble=None):
        """The runner is alive at game time t. A pause needs no rule of its own: t stands still."""
        with self._cond:
            if not self._scheduled:
                self._count_from(t)
            wall = self._clock()
            if not trouble:
                self._troubled = None
            elif self._troubled is None:
                self._troubled = wall
            self._stamp = (wall, t, trouble)
            self._cond.notify_all()

    def reset(self, reason):
        """A new match: nothing of the old one is handed over, and the next collect says why."""
        with self._cond:
            self._start()                   # a batch that may be lost stays: it had been handed over
            self._reset_line = reason
            self._cond.notify_all()

    def now(self, text, t, call=None, discard=False):
        """The report as it stands: published early and handed over with any that wait, or instead of them (discard).
        For a call that is not the last any more they all stay: 'pending'."""
        with self._cond:
            if discard and self._may_take(call):
                self._waiting.clear()
            self.publish(text, t, True)
            return self.collect(0, lambda: False, call)

    def settle(self, got, call, quiet=False):
        """The agent's next call came; got: the last one whose answer it has. A batch that went out with another one
        waits again. quiet: the call brings nothing for the plan."""
        with self._cond:
            if call < self._last:
                return
            self._last = call
            if self._out and self._out[0] != got:
                self._waiting = collections.deque([*self._out[1], *self._waiting], maxlen=KEEP)
                self._unanswered = None
                self._cond.notify_all()
            self._out = None
            if quiet:
                self._stay_quiet()
            else:
                self._end_quiet()

    def drain(self, call=None):
        """The texts of the reports that wait, handed over with `call`; without one they are the caller's to tell."""
        with self._cond:
            return self._hand_over(call)[1]

    def _may_take(self, call):
        return call is None or call >= self._last and (self._out is None or self._out[0] != call)

    def _hand_over(self, call):
        if not self._may_take(call):
            return [], []
        batch = list(self._waiting)
        self._waiting.clear()
        if batch and call is not None:
            self._out = call, batch
            self._unanswered = batch[-1][2]
        return [n for n, _text, _t in batch], [text for _n, text, _t in batch]

    def collect(self, wait_s, stop, call=None):
        """Sleep until there is something to tell, for at most wait_s. Only a report is marked as handed over, with
        the number of the call that takes it. `stop` is called with the lock held, so it must be cheap and take no
        locks.
        """
        with self._cond:
            start = self._clock()
            if self._waited is None:
                self._waited = start
            end = start + wait_s
            while not stop():
                if self._reset_line is not None:
                    line, self._reset_line = self._reset_line, None
                    return {'kind': 'reset', 'line': line}
                if self._waiting and self._may_take(call):
                    numbers, texts = self._hand_over(call)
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
        now = self._clock()
        if self._waited is None:            # a reset while this collect slept: its wait starts over
            self._waited = now
        wall, t, trouble = self._stamp or (self._waited, None, None)
        if now - wall > STALE_S:
            trouble = trouble or STOPPED
        elif ((self._troubled is None or now - self._troubled <= STALE_S)
              and (t is None or t <= self.next_due + LATE_S)):
            return None
        line = 'OUT OF SYNC: report %d was due at %s; ' % (self.number + 1, gametime(self.next_due))
        line += 'the last is %d, from %s' % (self.number, gametime(self._last_t)) if self.number else 'none yet'
        return line + (' (%s)' % trouble if trouble else '')
