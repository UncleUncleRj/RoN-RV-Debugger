"""The two helpers every Daemon part shares: the daemon.log line and the one-at-a-time decorator of the lifecycle ops."""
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
