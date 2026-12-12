"""One-way coexistence with upstream rondbg and with a game this engine did not start."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import daemon  # noqa: E402
import game  # noqa: E402
import settings  # noqa: E402
import winproc  # noqa: E402
from _game_fixtures import FakeSym, FakeTypes, no_frida  # noqa: E402


# The contracts' exact refusal texts.
RONDBG_OWNS = "Another rondbg engine owns the game's settings (its marker names a running game). Stop it first."


FOREIGN_GAME = ('Rise of Nations is already running (pid %d) and this program did not start it. Close it first '
                '(in Task Manager if you cannot see its window).')


class PastGuard(Exception):
    """Raised by the first step after the coexistence guard: the start got past it."""


def dead_pid():
    """The pid of a process that has ended."""
    ended = subprocess.Popen([sys.executable, '-P', '-E', '-c', 'pass'])
    ended.wait()
    return ended.pid


class CoexistenceBase(unittest.TestCase):
    """One-way coexistence: no start while upstream rondbg's restore marker names a live process, or while a
    riseofnations.exe this engine did not start runs; attach skips the second check. The user's own
    %TEMP%\\rondbg and the registry are never read: TEMP, TMP and LOCALAPPDATA point into a temporary folder."""

    def setUp(self):
        no_frida(self)
        tmp = tempfile.TemporaryDirectory()
        self.base = Path(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.user_temp = self.base / 'Temp'
        (self.user_temp / 'rondbg').mkdir(parents=True)
        self.games = []                                  # what the process lister finds
        for p in (mock.patch.dict(os.environ, {'TEMP': str(self.user_temp), 'TMP': str(self.user_temp),
                                               'LOCALAPPDATA': str(self.base / 'Local')}),
                  mock.patch.object(settings, '_registry_temp_dirs', lambda: []),
                  mock.patch.object(game, 'game_pids', lambda: list(self.games)),
                  mock.patch.object(game.Backup, 'recover', side_effect=PastGuard),
                  mock.patch.object(game, 'current_variant', side_effect=PastGuard)):
            p.start()
            self.addCleanup(p.stop)

    def rondbg_marker(self, pid, folder=None):
        (folder or self.user_temp / 'rondbg').mkdir(parents=True, exist_ok=True)
        (folder or self.user_temp / 'rondbg').joinpath('restore.json').write_text(json.dumps(
            {'folder': 'x', 'files': {}, 'run': 'C:\\runs\\2026-12-01-001', 'pid': pid}), encoding='utf-8')

    def new_game(self):
        return game.Game(None, lambda: None)

    def as_game(self, pid):
        """pid counts as a running riseofnations.exe (rondbg's marker names its game's pid)."""
        p = mock.patch.object(winproc, 'game_running', lambda q: q == pid and winproc.alive(q))
        p.start()
        self.addCleanup(p.stop)


class CoexistenceTest(CoexistenceBase):
    """Game.start and attach."""

    def test_refuses_when_rondbg_marker_live(self):
        self.rondbg_marker(os.getpid())
        self.as_game(os.getpid())
        for start in (lambda g: g.start(), lambda g: g.start(autostart_on=True), lambda g: g.attach(4242)):
            with self.assertRaises(RuntimeError) as cm:
                start(self.new_game())
            self.assertEqual(str(cm.exception), RONDBG_OWNS)
        game.Backup.recover.assert_not_called()          # refused before any backup or restore

    def test_refuses_when_marker_in_default_user_temp(self):
        # the engine's own TEMP points into its state folder: rondbg's TEMP is then Windows' default one
        state_tmp = Path(game.TMP) / 'tmp'
        local_marker = self.base / 'Local' / 'Temp' / 'rondbg'
        self.rondbg_marker(os.getpid(), local_marker)
        self.as_game(os.getpid())
        with mock.patch.dict(os.environ, {'TEMP': str(state_tmp), 'TMP': str(state_tmp)}):
            with self.assertRaises(RuntimeError) as cm:
                self.new_game().start()
        self.assertEqual(str(cm.exception), RONDBG_OWNS)

    def test_ignores_rondbg_marker_dead(self):
        self.rondbg_marker(dead_pid())
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_ignores_rondbg_marker_of_a_reused_pid(self):
        # its pid is alive but belongs to another program now (this test's own process), not to a game
        self.rondbg_marker(os.getpid())
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_foreign_refusal_names_no_attach(self):
        # strangers have no Attach: the text says how to close a game they cannot see
        self.assertNotIn('Attach', game.FOREIGN_GAME)
        self.assertIn('Task Manager', game.FOREIGN_GAME)

    def test_ignores_marker_without_live_pid(self):
        for pid in (None, 'not a pid', True, 0):
            self.rondbg_marker(pid)
            with self.assertRaises(PastGuard):
                self.new_game().start()
        (self.user_temp / 'rondbg' / 'restore.json').write_text('{broken', encoding='utf-8')
        with self.assertRaises(PastGuard):
            self.new_game().start()

    def test_refuses_foreign_game_process(self):
        self.games = [4242]
        with self.assertRaises(RuntimeError) as cm:
            self.new_game().start()
        self.assertEqual(str(cm.exception), FOREIGN_GAME % 4242)
        game.Backup.recover.assert_not_called()

    def test_own_game_process_is_not_foreign(self):
        self.games = [4242]
        with mock.patch.object(game, '_SPAWNED', {4242}):
            with self.assertRaises(PastGuard):
                self.new_game().start()

    def test_attach_skips_foreign_check(self):
        self.games = [4242]
        with self.assertRaises(PastGuard):
            self.new_game().attach(4242)

    def test_daemon_ops_report_the_refusal(self):
        # start, battle and ctw all reach Game.start; restart replays one of them
        self.games = [4242]
        d = daemon.Daemon(sym=FakeSym(), types=FakeTypes(), game_factory=lambda dd: self.new_game())
        rep = d.handle({'op': 'start', 'args': {'autostart': True}})
        self.assertFalse(rep['ok'])
        self.assertIn(FOREIGN_GAME % 4242, rep['error'])


class StopBeforeStartTest(CoexistenceBase):
    """Restart, New Battle, Quick Match, Conquer the World and Main Menu stop the running game through
    _stop_before_start: the coexistence check runs before that stop, so a refusal leaves the match running."""

    def daemon_with_game(self, pid, owned):
        d = daemon.Daemon(sym=FakeSym(), types=FakeTypes(), game_factory=lambda dd: self.new_game())
        g = mock.Mock(pid=pid, owned=owned)
        g.needs_stop.return_value = True
        d.game = g
        d.op_stop = mock.Mock(return_value={'lines': ['stopped']})
        return d

    def test_foreign_game_refuses_before_the_stop(self):
        self.games = [100, 4242]                         # the engine's own game and a stranger's
        d = self.daemon_with_game(100, owned=True)
        with mock.patch.object(game, '_SPAWNED', {100}):
            with self.assertRaises(RuntimeError) as cm:
                d._stop_before_start()
        self.assertEqual(str(cm.exception), FOREIGN_GAME % 4242)
        d.op_stop.assert_not_called()

    def test_rondbg_marker_refuses_before_the_stop(self):
        self.rondbg_marker(os.getpid())
        self.as_game(os.getpid())
        d = self.daemon_with_game(100, owned=True)
        with self.assertRaises(RuntimeError) as cm:
            d._stop_before_start()
        self.assertEqual(str(cm.exception), RONDBG_OWNS)
        d.op_stop.assert_not_called()

    def test_attached_game_can_be_replaced(self):
        self.games = [4242]                              # attached: running, but not in _SPAWNED
        d = self.daemon_with_game(4242, owned=False)
        self.assertEqual(d._stop_before_start(), ['stopped'])
        d.op_stop.assert_called_once()

    def test_restart_reports_the_refusal_and_keeps_the_game(self):
        self.games = [100, 4242]
        d = self.daemon_with_game(100, owned=True)
        d.last_start = {'autostart': False}
        with mock.patch.object(game, '_SPAWNED', {100}):
            rep = d.handle({'op': 'restart', 'args': {}})
        self.assertFalse(rep['ok'])
        self.assertIn(FOREIGN_GAME % 4242, rep['error'])
        d.op_stop.assert_not_called()


if __name__ == '__main__':
    unittest.main()
