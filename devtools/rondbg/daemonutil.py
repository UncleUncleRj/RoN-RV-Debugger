"""The helpers every Daemon part shares: the daemon.log line, the one-at-a-time decorator of the lifecycle ops and
the decorator of the starts that end a running seed sweep."""
import sys


def _log(line):
    """A line for daemon.log (the daemon's stderr)."""
    print(line, file=sys.stderr, flush=True)


def _lifecycle(fn):
    """The lifecycle ops run one at a time under self.life (requests arrive on several threads): start, attach,
    stop, restart, restore and shutdown (startops.py) and the named starts ctw, battle, quick_match and menu
    (newgameops.py)."""
    def wrapper(self, *a, **k):
        with self.life:
            return fn(self, *a, **k)
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper

def _ends_sweep(fn):
    """A start (start, battle, quick_match, ctw, menu, restart) from any source but the seed sweep itself ends a
    running sweep first and waits until its run has stopped (SweepOps._sweep_yield). It goes outside _lifecycle:
    the sweep's last stop takes self.life. Only the outermost start of a request does it, so a start made inside
    another (restart -> battle -> start) never waits while it holds self.life."""
    def wrapper(self, *a, **k):
        depth = getattr(self._tl, 'starts', 0)
        if not depth:
            self._sweep_yield()
        self._tl.starts = depth + 1
        try:
            return fn(self, *a, **k)
        finally:
            self._tl.starts = depth
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper
