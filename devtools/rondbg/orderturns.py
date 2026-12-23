"""orderturns.py: one order leaves at a time, a direct one before the plan's next.

An order is several steps (its checks, the command, the wait for the turn, the read of what came of it), so two at
once would mix up each other's reads. The agent's direct orders and the plan's runner (planrun.py) take turns here;
while a direct order waits the runner does not start another.
"""
import contextlib
import functools
import threading

LOOK_S = 0.5            # a waiting runner asks this often whether it should stop


class Turns:
    def __init__(self):
        self._cond = threading.Condition()
        self._owner = None              # the thread whose turn it is
        self._depth = 0                 # an order made of others (army) takes the turn once
        self._waiting = 0               # direct orders waiting

    @contextlib.contextmanager
    def direct(self):
        """A direct order's turn; at once within a turn of the same thread."""
        me = threading.get_ident()
        with self._cond:
            if self._owner != me:
                self._waiting += 1
                try:
                    self._cond.wait_for(lambda: self._owner is None)
                finally:
                    self._waiting -= 1
                self._owner = me
            self._depth += 1
        try:
            yield
        finally:
            self._leave()

    @contextlib.contextmanager
    def runner(self, stop):
        """The runner's turn, after every direct order that waits: True, or False when stop() became true first."""
        with self._cond:
            while (self._owner is not None or self._waiting) and not stop():
                self._cond.wait(LOOK_S)
            got = self._owner is None and not self._waiting
            if got:
                self._owner, self._depth = threading.get_ident(), 1
        try:
            yield got
        finally:
            if got:
                self._leave()

    def _leave(self):
        with self._cond:
            self._depth -= 1
            if not self._depth:
                self._owner = None
                self._cond.notify_all()


def in_turn(op):
    """An order op that runs in its turn."""
    @functools.wraps(op)
    def run(self, *args, **kwargs):
        with self._order_turns.direct():
            return op(self, *args, **kwargs)
    return run
