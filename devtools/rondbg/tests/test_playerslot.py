"""playerslot.py: one stand-alone player at a time, and none left behind."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _test_state  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import playerslot  # noqa: E402
import winproc  # noqa: E402

RUNNER, CHILD, NOW = 100, 200, 5000.0


class FakeProcs:
    """Processes by pid: (parent, when it started)."""
    def __init__(self, **procs):
        self.procs = {int(k[1:]): v for k, v in procs.items()}
        self.killed, self.stubborn = [], False

    def alive(self, pid):
        return pid in self.procs

    def started_at(self, pid):
        return self.procs[pid][1]

    def parent(self, pid):
        return self.procs[pid][0]

    def kill_tree(self, pid):
        self.killed.append(pid)
        if not self.stubborn:
            for p in [p for p, (parent, _t) in self.procs.items() if pid in (p, parent)]:
                del self.procs[p]

    def wait_exit(self, pid, _seconds):
        return pid not in self.procs


class SlotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='playerslot-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = self.tmp / 'player' / 'run.json'

    def slot(self, record=None, **procs):
        if record is not None:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(json.dumps(record), encoding='utf-8')
        self.procs = FakeProcs(**procs)
        return playerslot.Slot(self.path, clock=lambda: NOW, procs=self.procs)

    def read(self):
        return json.loads(self.path.read_text(encoding='utf-8'))

    RECORD = {'pid': RUNNER, 'child': CHILD, 'session': 's', 'n': 3, 'started': NOW}

    def test_claim_update_release(self):
        slot = self.slot()
        self.assertIsNone(slot.claim())
        mine = {'pid': os.getpid(), 'child': None, 'session': None, 'n': 0, 'started': NOW}
        self.assertEqual(self.read(), mine)
        slot.update(CHILD, 's2', 2)
        self.assertEqual(self.read(), dict(mine, child=CHILD, session='s2', n=2))
        slot.release()
        self.assertFalse(self.path.exists())

    def test_a_live_runner_keeps_the_slot(self):
        slot = self.slot(self.RECORD, p100=(1, NOW - 1), p200=(RUNNER, NOW))
        self.assertEqual(slot.claim(), RUNNER)
        slot.release()                                      # not this one's to give back
        self.assertEqual((self.read(), self.procs.killed), (self.RECORD, []))

    def test_a_dead_runners_file_is_taken_over_and_its_player_ended(self):
        self.assertIsNone(self.slot(self.RECORD, p200=(RUNNER, NOW)).claim())
        self.assertEqual((self.read()['pid'], self.procs.killed), (os.getpid(), [CHILD]))

    def test_pids_given_to_other_programs_are_left_alone(self):
        others = {'p100': (1, NOW + 60), 'p200': (7, NOW + 60)}
        self.assertIsNone(self.slot(self.RECORD, **others).claim())
        self.assertEqual(self.procs.killed, [])
        self.assertIs(self.slot(self.RECORD, **others).stop(), False)
        self.assertEqual(self.procs.killed, [])
        self.assertFalse(self.path.exists())

    def test_a_damaged_file_is_taken_over(self):
        self.assertIsNone(self.slot([1]).claim())
        self.assertEqual(self.read()['pid'], os.getpid())

    def test_stop(self):
        slot = self.slot(self.RECORD, p100=(1, NOW - 1), p200=(RUNNER, NOW))
        self.assertIs(slot.stop(), True)
        self.assertEqual((self.procs.procs, self.path.exists()), ({}, False))
        self.assertIs(slot.stop(), False)                   # nothing runs any more

    def test_stop_ends_a_player_whose_runner_is_gone(self):
        self.assertIs(self.slot(self.RECORD, p200=(RUNNER, NOW)).stop(), True)
        self.assertEqual(self.procs.killed, [CHILD])

    def test_a_runner_that_cannot_be_ended_keeps_its_file(self):
        slot = self.slot(self.RECORD, p100=(1, NOW - 1))
        self.procs.stubborn = True
        self.assertIsNone(slot.stop())
        self.assertTrue(self.path.exists())

    def test_real_processes(self):
        """A runner with a player below it: found alive, ended together."""
        child = "import time; time.sleep(60)"
        code = ("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', %r]); "
                "print(p.pid, flush=True); time.sleep(60)" % child)
        runner = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(runner.stdout.close)
        self.addCleanup(runner.wait)
        self.addCleanup(runner.kill)
        player = int(runner.stdout.readline())
        self.assertEqual(winproc.parent(player), runner.pid)
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({'pid': runner.pid, 'child': player,
                                         'started': winproc.started_at(player)}), encoding='utf-8')
        slot = playerslot.Slot(self.path)
        self.assertEqual(slot.claim(), runner.pid)
        self.assertIs(slot.stop(), True)
        self.assertTrue(winproc.wait_exit(player, 5))


if __name__ == '__main__':
    unittest.main()
