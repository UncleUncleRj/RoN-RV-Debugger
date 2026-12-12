"""The Recorder's freezes and crashes: when it calls one and when not, the frames it keeps behind one, and the
inputs it reads them from (the frame reader, the wait flag, the game's plugin folders)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import youplay  # noqa: E402
from _recorder_fixtures import RecorderCase  # noqa: E402


class RecorderFreezeTest(RecorderCase):
    """When the Recorder calls a freeze or a crash, and the frames it keeps behind one."""
    # -- freezes, crashes and the ring of frames behind them --------------------------------------------------------
    def test_no_freeze_while_inactive_or_paused(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('active', 15, on=False)
        for _ in range(120):                         # two minutes away: no frames drawn
            self.clock.t += 1
            self.rec.tick()
        self.you('draw-gap', 15, ms=90000)
        self.you('active', 1800, on=True)
        self.frames_tick(1815)
        self.you('pause', 1815, on=True)
        for _ in range(60):
            self.clock.t += 1
            self.rec.tick()
        self.you('pause', 1815, on=False)
        self.frames_tick(1830)
        self.assertEqual(self.shot_files(), [])
        self.assertFalse((self.run_dir / 'shots').exists() and any((self.run_dir / 'shots').iterdir()))
        self.assertEqual(self.kinds('error'), [])
        self.assertEqual(self.kinds('hitch'), [])
        self.assertEqual(len(self.kinds('focus')), 2)

    def test_no_freeze_while_a_game_window_is_open(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('window', 15, on=True)
        for _ in range(30):                          # the in-game menu: drawing goes on, the match waits
            self.clock.t += 1
            self.frames_tick(15)
        self.you('window', 15, on=False)
        self.frames_tick(30)
        self.assertEqual(self.kinds('error'), [])
        wins = self.kinds('window')
        self.assertEqual(len(wins), 2)
        self.assertTrue(wins[0].endswith('a game window is open (the match may wait)'), wins[0])
        self.assertTrue(wins[1].endswith('the game window closed'), wins[1])

    def test_freeze_triggers_ring_only(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30, 45, 60):
            self.frames_tick(f, 0.25)
        for _ in range(4):                           # no new frame for 4 s: not yet
            self.clock.t += 1
            self.rec.tick()
        self.assertEqual(self.kinds('severe'), [])
        for _ in range(3):
            self.clock.t += 1
            self.rec.tick()
        errs = self.kinds('severe')
        self.assertEqual(len(errs), 1)
        self.assertIn('freeze', errs[0])
        self.assertEqual(self.shots.png_calls, [])
        before = self.run_dir / 'incidents' / '01-00.04-freeze' / 'before'
        self.assertTrue(before.is_dir())
        self.assertGreaterEqual(len(list(before.iterdir())), 1)
        for _ in range(10):                          # one freeze, one trigger
            self.clock.t += 1
            self.rec.tick()
        self.assertEqual(len(self.kinds('severe')), 1)

    def test_crash_saves_ring(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30):
            self.frames_tick(f, 0.25)
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': 'access violation',
                           't': self.clock.t})
        self.assertEqual(self.shots.png_calls, [])
        before = self.run_dir / 'incidents' / '01-00.02-crash' / 'before'
        self.assertEqual(sorted(p.name for p in before.iterdir()), ['01.jpg', '02.jpg'])
        self.assertTrue(any('crash' in ln for ln in self.kinds('severe')))
        self.assertRegex((before.parent / 'incident.txt').read_text(encoding='utf-8'),
                         r'shot\.png +not taken \(the game crashed, froze or died: the frames before only\)')
        self.assertTrue(any('ended' in ln for ln in self.kinds('match')))

    def test_end_pressed_exit_is_no_crash(self):
        # End closes the game, and its detached message can reach the Recorder before finish(): with 'stopping'
        # (game.py's stop) the exit is the person's End, not a crash, in either order
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                           'stopping': 'stop', 't': self.clock.t})
        self.clock.t += 10                                      # no freeze while we close it
        self.rec.tick()
        self.assertEqual(self.kinds('severe'), [])
        self.assertEqual(self.incident_dirs(), [])
        text = self.rec.finish('End pressed').read_text(encoding='utf-8')
        self.assertTrue(any('match ended: End pressed' in ln for ln in self.kinds('match')))
        self.assertIn('Incidents: 0', text)

    def test_crash_while_stopping_is_still_a_crash(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': 'access violation',
                           'stopping': 'stop', 't': self.clock.t})
        self.assertEqual(len(self.kinds('severe')), 1)

    def test_shot_falls_back_to_jpeg(self):
        self.shots.png_error = RuntimeError('screenshot failed: the frame did not fit its 8 MiB slot (0x00000000)')
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.rec.mark()
        self.assertEqual(self.shots.png_calls, [(5.0, 0), (5.0, 90)])
        self.assertEqual(self.shot_files(), ['15-mark.jpg'])
        self.assertIn('15-mark.jpg', self.kinds('shot')[0])

    def test_background_worker_and_sampler(self):
        self.make(background=True)
        self.you('match', 0, on=True)
        self.shots.push(15)
        import time as _t
        end = _t.time() + 2
        while not self.rec.ring.snapshot() and _t.time() < end:
            _t.sleep(0.05)
        self.assertTrue(self.rec.ring.snapshot())            # the 250 ms sampler filled the ring
        self.rec.mark()
        self.rec.finish('End pressed')                       # waits for the shot worker
        self.assertIn('15-mark.png', self.shot_files())
        self.assertTrue((self.run_dir / 'shots' / '15-mark-before' / '01.jpg').exists())
        self.assertFalse(self.rec._worker.is_alive())

    # -- the freeze rule (docs/debug-sessions.md) --------------------------------------------------------------------
    def idle(self, seconds):
        """Wall time passes with no new frame; the second's tick runs each second."""
        for _ in range(seconds):
            self.clock.t += 1
            self.rec.tick()

    def test_no_freeze_while_waiting_or_window(self):
        self.make()
        self.you('match', 0, on=True)
        self.idle(40)                                # a long load: the match flag is up, no frame yet
        self.assertEqual(self.kinds('severe'), [])
        self.frames_tick(15)
        self.frames_tick(30)
        self.you('mp', 30, on=True)
        self.you('waiting', 30, on=True)             # another player is behind: the turn waits for his package
        self.idle(25)
        self.assertEqual(self.kinds('severe'), [])
        self.you('waiting', 30, on=False)
        self.frames_tick(45)
        self.you('window', 45, on=True)              # the drop vote, the in-game menu
        self.idle(25)
        self.you('window', 45, on=False)
        self.frames_tick(60)
        self.assertEqual(self.kinds('severe'), [])
        self.assertEqual(self.incident_dirs(), [])
        waits = [ln for ln in self.kinds('note') if 'another player' in ln]
        self.assertEqual(len(waits), 2, self.lines())
        self.assertTrue(waits[0].endswith('waiting for another player (the game holds the turn)'), waits[0])
        self.assertTrue(waits[1].endswith('no longer waiting for another player'), waits[1])

    def test_freeze_after_5s_is_severe(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30, 45):
            self.frames_tick(f, 0.25)
        self.idle(4)
        self.assertEqual(self.incident_dirs(), [])
        self.idle(1)                                 # 5 s with no new frame, active, not paused, no window
        self.assertEqual(self.incident_dirs(), ['01-00.03-freeze'])
        self.assertEqual([i.kind for i in self.severe], ['freeze'])
        self.assertEqual(self.posted, ['[Debugger] severe problem saved (freeze)'])
        self.idle(30)                                # the same freeze: one incident
        self.assertEqual(len(self.severe), 1)
        self.frames_tick(60)                         # the game goes on, then freezes again: counted, no new folder
        self.idle(6)
        self.assertEqual(self.incident_dirs(), ['01-00.03-freeze'])
        self.assertTrue(self.kinds('severe')[-1].endswith('freeze again -> incidents\\01-00.03-freeze'))


class AdapterTest(unittest.TestCase):
    """youplay's inputs from the game: the plugin log and crash folders, the wait flag's address, and the shots over
    the capture's frame reader. They sit with the freeze tests because the frames, the wait flag and the crash
    folder are what the freeze and crash checks read."""
    def test_default_paths(self):
        g = Path('C:/Game')
        logs = youplay.default_plugin_logs(g)
        self.assertEqual(logs, {'ron_camera.log': g / 'plugins' / 'RON Revived' / 'ron_camera.log',
                                'loader.log': g / 'plugins' / 'loader.log'})
        self.assertEqual(youplay.crash_dir(g), g / 'plugins' / 'RON Revived' / 'crash')

    def test_wait_flag_is_command_manager_message_set(self):
        # the waiting state hooks/you-play.js reads: CommandManager::message_set of the global command_manager
        # (rise.pdb, rise_z.map), an int
        from common import MAP, PDB
        from game import YOU_WAIT_FLAG
        from pdbtypes import PdbTypes
        from symbols import Symbols
        cm = Symbols.load(MAP).addr('?command_manager@@3VCommandManager@@A')
        m = PdbTypes.load(PDB).member('CommandManager', 'message_set')
        self.assertEqual((cm, m.offset), (0x00E8FF60, 0x151E8))
        self.assertEqual(YOU_WAIT_FLAG, cm + m.offset)

    def test_reader_shots_over_a_frame_reader(self):
        import uuid
        from framebuf import FrameReader, FrameWriter
        name = 'Local\\rondbg-test-' + uuid.uuid4().hex
        w = FrameWriter(name)
        r = FrameReader(name=name)
        try:
            s = youplay.reader_shots(r)
            s.want(True, 4, 60)
            self.assertEqual((r.get('wanted'), r.get('rate'), r.get('quality')), (1, 4, 60))
            self.assertIsNone(s.latest(None))
            w.write_jpeg(b'abc', 10, 10, 77)
            f = s.latest(None)
            self.assertEqual((f.game_frame, f.data), (77, b'abc'))
            self.assertIsNone(s.latest(f.seq))
            none = youplay.reader_shots(lambda: None)
            self.assertIsNone(none.latest(None))
            with self.assertRaises(TimeoutError):
                none.png(0.1)
        finally:
            r.close()
            w.close()


if __name__ == '__main__':
    unittest.main()
