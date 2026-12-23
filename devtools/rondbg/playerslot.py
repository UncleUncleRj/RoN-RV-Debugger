"""One stand-alone player at a time: <state>/player/run.json names the runner that lives and its player.

{pid, child, session, n, started}: the runner's and the player's process ids, the player's Claude Code session, the
run's number and when the runner took the slot (Unix seconds). A runner that was killed leaves the file, and maybe its
player: the next one takes the file over and ends that player. Windows gives process ids out again, so a pid counts as
the runner only when that process is older than `started`, and as its player only when the runner is its parent.
"""
import json
import os
import time
from pathlib import Path

import winproc
from routines import _write_atomic

EXIT_S = 5.0        # how long a killed runner may take to go
WRITE_TRIES = 20


class Slot:
    def __init__(self, path, clock=time.time, procs=winproc):
        self.path, self.clock, self.procs = Path(path), clock, procs
        self.mine = None            # this runner's own record while it holds the slot

    def _read(self):
        try:
            info = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return info if isinstance(info, dict) and isinstance(info.get('pid'), int) else None

    def _remove(self):
        """Delete the file. One that cannot be deleted names a runner that is gone: the next claim takes it over."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def _lives(self, info):
        """Whether the runner the record names still runs."""
        born = self.procs.started_at(info['pid']) if self.procs.alive(info['pid']) else None
        return born is not None and born <= float(info.get('started') or 0) + 1

    def _end_child(self, info):
        """End the player the record names when it still runs. -> whether there was one."""
        child = info.get('child')
        if not child or not self.procs.alive(child) or self.procs.parent(child) != info['pid']:
            return False
        self.procs.kill_tree(child)
        return True

    def claim(self):
        """Take the slot for this process. -> None once taken, else the pid of the runner that has it."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        record = {'pid': os.getpid(), 'child': None, 'session': None, 'n': 0, 'started': round(self.clock(), 3)}
        for _ in range(WRITE_TRIES):
            info = self._read()
            if info and self._lives(info):
                return info['pid']
            if info:
                self._end_child(info)
            self._remove()
            try:
                with open(self.path, 'x', encoding='utf-8') as f:
                    json.dump(record, f)
            except OSError:             # another runner started in the same moment, or the file is still read
                time.sleep(0.05)
                continue
            self.mine = record
            return None
        return (self._read() or {}).get('pid', 0)

    def update(self, child, session, n):
        """The player that runs now."""
        self.mine = dict(self.mine, child=child, session=session, n=n)
        for _ in range(WRITE_TRIES):
            try:
                _write_atomic(self.path, json.dumps(self.mine))
                return
            except OSError:             # Windows replaces no file that someone (a virus scanner too) reads this moment
                time.sleep(0.05)

    def release(self):
        """Give the slot back (only this runner's own)."""
        info = self._read()
        if self.mine and (info is None or info['pid'] == self.mine['pid']):
            self._remove()
        self.mine = None

    def stop(self):
        """End the runner the file names, its player with it. -> True when something was ended, False when nothing
        ran, None when the runner could not be ended."""
        info = self._read()
        if info is None:
            return False
        ran = self._lives(info)
        if ran:
            self.procs.kill_tree(info['pid'])       # the runner first: it would start its next player
            if not self.procs.wait_exit(info['pid'], EXIT_S):
                return None
        ran = self._end_child(info) or ran
        self._remove()
        return ran
