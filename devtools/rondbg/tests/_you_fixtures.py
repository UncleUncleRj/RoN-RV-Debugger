"""Shared by the You play start tests (test_you_game_start.py, test_you_start.py, test_recorder_wiring.py): the
game's symbols and types, loaded once, and a game that starts at once."""
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from symbols import Symbols  # noqa: E402


S = Symbols.load(MAP)


P = PdbTypes.load(PDB)


class StartGame:
    """A game that starts at once and records what it was given: what the daemon's start ops get in place of a
    real Game."""
    def __init__(self, root, playing=False):
        self.kw = None
        self.pid = 7
        self.run = None
        self.root = root
        self.info = {}
        self.altered = []
        self.owned = True
        self.stopped = False
        self.on_end = None
        self.rpc = types.SimpleNamespace(status=lambda: {'playing': playing, 'mp': False, 'frame': 0},
                                         events_on=lambda on, cfg=None: {}, events_drain=lambda: {})

    def start(self, **kw):
        self.kw = kw
        self.run = Path(tempfile.mkdtemp(dir=self.root))
        return {'pid': 7, 'attempts': [], 'run': str(self.run)}

    def needs_stop(self):
        return not self.stopped

    def alive(self):
        return not self.stopped

    def stop(self, why='stop', quick=False):
        self.stopped = True
        self.quick = quick
        if self.on_end:
            self.on_end(why)
        return {'run': self.run.name if self.run else None}
