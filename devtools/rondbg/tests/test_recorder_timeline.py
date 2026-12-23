"""The Recorder's timeline.txt: the line format, commands, script errors, the stock game's own messages, message
boxes, the throttle and the cap, plugin logs, the status line, the multiplayer lines, and the lines it offers
to the game's message log."""
import re
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import youplay  # noqa: E402
from _recorder_fixtures import LINE, RecorderCase  # noqa: E402


class RecorderTimelineTest(RecorderCase):
    """What the Recorder writes to timeline.txt, and the lines it offers to the game's message log."""
    # -- the timeline ------------------------------------------------------------------------------------------------
    def test_timeline_format(self):
        self.make()
        self.you('match', 0, on=True)
        self.you('pause', 150, on=True)
        self.you('pause', 9000, on=False)
        raw = (self.run_dir / 'timeline.txt').read_bytes()
        self.assertIn(b'\r\n', raw)
        rows = [LINE.match(ln) for ln in self.lines()]
        self.assertTrue(all(rows), self.lines())
        by_kind = {r.group(3): r for r in rows}
        self.assertEqual(by_kind['match'].group(1, 2), ('00:00', '0'))
        pauses = [r for r in rows if r.group(3) == 'pause']
        self.assertEqual(pauses[0].group(1, 2), ('00:10', '150'))
        self.assertEqual(pauses[1].group(1, 2), ('10:00', '9000'))
        self.assertEqual(self.lines()[2].split(None, 3)[2], 'match')

    def test_cmd_lines_from_decoder(self):
        self.make()
        self.you('match', 0, on=True)
        g = bytes([0, 2, 0]) + struct.pack('<hh', 5, 6)
        self.you('cmd', 30, play=0, len=len(g), hex=g.hex(), group={'who': 0, 'ids': [5, 6], 'types': [0x32, 0x32]})
        m = struct.pack('<Biiii', 7, 41 * 192 + 96, 77 * 192 + 96, 0, 0) + struct.pack('<bbbbb', 1, 2, -1, -1, 0)
        self.you('cmd', 31, play=0, len=len(m), hex=m.hex())
        cmds = self.kinds('cmd')
        self.assertEqual(len(cmds), 1)
        self.assertTrue(cmds[0].endswith('move 2 Citizen to tile 41,77'), cmds[0])

    def test_a_report_handed_over_is_one_line(self):
        self.make()
        self.you('match', 0, on=True)
        self.rec.handed_over('REPORT 1, 0:00 to 1:00\n' + 'x' * 1000 + '\nend')
        line, = self.kinds('report')
        self.assertIn('REPORT 1, 0:00 to 1:00 / xxx', line)
        self.assertTrue(line.endswith('x / end'), line[-40:])

    # -- triggers ----------------------------------------------------------------------------------------------------
    def script(self, frame, text):
        """A script error in the debug output (written by a script compiler function): an ordinary trigger."""
        self.rec.on_event({'type': 'log', 'frame': frame, 'src': 'G', 'text': text, 'caller': 0x401000})

    def make_scripts(self, **kw):
        """A Recorder that names every caller Compiler::comp_error, so each log line is a script's."""
        return self.make(func_name=lambda va: 'Compiler::comp_error', **kw)

    def test_script_error_triggers(self):
        self.make_scripts()
        self.you('match', 0, on=True)
        for f in (10, 20, 30):
            self.frames_tick(f, 0.25)
        self.script(40, 'compiling the scenario script')
        self.assertEqual(self.shot_files(), [])
        self.assertEqual(len(self.kinds('script')), 1)
        self.script(41, 'ERROR: Line 12: unknown name')
        self.assertEqual(self.shot_files(), ['41-script.png'])
        before = sorted((self.run_dir / 'shots' / '41-script-before').iterdir())
        self.assertEqual([p.name for p in before], ['01.jpg', '02.jpg', '03.jpg'])
        self.assertIn('shots\\41-script', self.kinds('script')[1])
        self.assertEqual(len(self.kinds('shot')), 1)
        self.assertEqual(self.incident_dirs(), [])                  # not severe

    # -- the stock game's own messages (vanilla.py) -------------------------------------------------------------------
    # caller VA -> the function name the Recorder's func_name gives
    FUNCS = {0x401000: 'Compiler::comp_error', 0x402000: 'CircleRender::init', 0x403000: 'OptionInfo::init',
             0x404000: 'Filemap::open_read', 0x405000: 'SomeMod::init'}

    def test_vanilla_messages_left_out(self):
        # the 18 problems one real match reported were all the stock game's own: none of them is a problem
        self.make(func_name=self.FUNCS.get)
        self.you('error', 0, level=1, text='Wrong number of selection circles', caller=0x402000)
        self.you('error', 0, level=1, text="options.xml entries don't equal NUM_OPTIONS!", caller=0x403000)
        self.you('error', 0, level=1, caller=0x404000,
                 text='File art\\armsuplytruck_attackwalk.bha not found!')
        self.you('match', 0, on=True)
        for name in ('economic', 'defensive'):
            self.script(0, '================= Compiling ai\\scripts\\%s.bhs...' % name)
            for _ in range(3):
                self.script(0, 'Script expects a return value, default return added')
            self.script(0, '9 Script(s) Compiled Successfully')
        self.script(0, '================= Compiling ai\\scripts\\defensive.bhs...')
        self.script(0, '[Skipping, Already Compiled]')
        self.script(0, 'Script "new_world_rules" forward declared, but not implemented')
        self.script(0, 'Run Time Error: Can\'t find script "links"')
        self.assertEqual(self.kinds('warning'), [])
        self.assertEqual(self.kinds('script'), [])
        self.assertEqual(self.rec.card()['warnings'], 0)
        self.assertEqual(self.rec.recent_problems(), [])
        self.assertEqual(self.posted, [])                           # no [Debugger] line in the game
        self.assertEqual(self.shot_files(), [])
        text = self.rec.finish('End pressed').read_text(encoding='utf-8')
        self.assertIn('Known vanilla messages left out: 11', text)
        debug = (self.run_dir / 'debug.txt').read_text(encoding='utf-8')
        self.assertIn('known vanilla: WARNING: Wrong number of selection circles [CircleRender::init]', debug)
        self.assertIn('Compiling ai\\scripts\\economic.bhs', debug)  # the raw lines stay in debug.txt

    def test_vanilla_text_from_another_function_is_a_problem(self):
        self.make(func_name=self.FUNCS.get)
        self.you('match', 0, on=True)
        self.you('error', 5, level=1, text='Wrong number of selection circles', caller=0x405000)
        self.assertEqual(len(self.kinds('warning')), 1)
        self.you('error', 6, level=1, text='Something a mod broke', caller=0x404000)
        self.assertEqual(len(self.kinds('warning')), 2)

    def test_compile_problem_names_its_script(self):
        self.make_scripts()
        self.you('match', 0, on=True)
        self.script(0, '================= Compiling scenario\\mymod.bhs...')
        self.script(0, 'ERROR: Line 12: unknown name')
        self.script(0, '0 Script(s) Compiled Successfully')
        self.script(5, 'Run Time Error: Can\'t find script "other"')
        got = self.kinds('script')
        self.assertEqual(len(got), 2, got)
        self.assertIn('ERROR: Line 12: unknown name [compiling scenario\\mymod.bhs]', got[0])
        self.assertNotIn('compiling', got[1])
        self.assertEqual(self.posted[0], youplay.line_text('script', 'ERROR: Line 12: unknown name'))

    # -- message boxes, the repeat throttle and the shot cap --------------------------------------------------------
    def test_msgbox_logged_no_shot(self):
        self.make()
        self.you('match', 0, on=True)
        self.you('msgbox', 5, caption='Rise of Nations', text='Something to say')
        self.assertEqual(len(self.kinds('msgbox')), 1)
        self.assertIn('Something to say', self.kinds('msgbox')[0])
        self.assertEqual(self.shot_files(), [])
        self.assertEqual(self.shots.png_calls, [])

    def test_repeat_collapses_and_throttles(self):
        self.make_scripts()
        self.you('match', 0, on=True)
        for i in range(60):                          # 4 s of a script error every frame
            self.clock.t += 1 / 15
            self.script(100 + i, 'ERROR: Bad thing 7')
        self.assertLessEqual(len(self.lines()), 10, self.lines())
        self.assertEqual(len(self.shot_files()), 1)          # same text (digits stripped): once per 30 s
        self.you('pause', 200, on=True)                      # a different line ends the fold
        folded = [ln for ln in self.lines() if re.search(r'\(x\d+\)$', ln)]
        self.assertTrue(folded, self.lines())
        self.clock.t += 31
        self.script(700, 'ERROR: Bad thing 7')
        self.assertEqual(len(self.shot_files()), 2)
        self.clock.t += 0.5                                  # any trigger: once per 2 s
        self.script(701, 'ERROR: Other trouble')
        self.assertEqual(len(self.shot_files()), 2)
        self.clock.t += 2
        self.script(740, 'ERROR: Other trouble')
        self.assertEqual(len(self.shot_files()), 3)

    def test_cap_stops_shots(self):
        rec = self.make_scripts()
        rec.max_shots = 2
        self.you('match', 0, on=True)
        for i in range(4):
            self.clock.t += 40
            self.script(100 * (i + 1), 'ERROR: kind %s' % 'abcd'[i])
        self.assertEqual(len(self.shot_files()), 2)
        skipped = [ln for ln in self.kinds('shot') if ln.endswith('shot skipped (limit)')]
        self.assertEqual(len(skipped), 2)
        self.clock.t += 40                                   # an incident past the shot cap: its folder still written
        self.you('error', 800, level=2, text='Severe past the cap', caller=0)
        inc = self.run_dir / 'incidents' / '01-00.53-error'
        self.assertRegex((inc / 'incident.txt').read_text(encoding='utf-8'), r'shot\.png +skipped \(limit\)')
        self.assertTrue(self.kinds('severe')[0].endswith('-> incidents\\01-00.53-error'))
        rec.max_shots = 100
        rec.max_bytes = 1                                    # the bytes cap too
        self.clock.t += 40
        self.script(900, 'ERROR: kind e')
        self.assertEqual(len(self.shot_files()), 2)

    def test_mark_exempt_from_throttle_not_cap(self):
        rec = self.make_scripts()
        rec.max_shots = 3
        self.you('match', 0, on=True)
        self.script(10, 'ERROR: Boom')
        rec.mark('key')
        self.clock.t += 0.2
        rec.mark('button')
        self.assertEqual(len(self.shot_files()), 3)
        self.assertEqual(len(self.kinds('mark')), 2)
        self.assertIn('marked by you', self.kinds('mark')[0])
        self.clock.t += 0.2
        rec.mark('key')
        self.assertEqual(len(self.shot_files()), 3)
        self.assertTrue(self.kinds('shot')[-1].endswith('shot skipped (limit)'))

    # -- plugin logs ------------------------------------------------------------------------------------------------
    def test_plugin_log_growth_and_trigger(self):
        log = self.game / 'plugins' / 'RON Revived' / 'ron_camera.log'
        log.write_bytes(b'old line before the run\r\n')
        self.make()
        self.you('match', 0, on=True)
        with open(log, 'ab') as f:
            f.write(b'camera ready\r\n[hooks] ERROR: signature mismatch at 0x123\r\npartial')
        self.frames_tick(15)
        plug = self.kinds('plugin')
        self.assertEqual(len(plug), 1)
        self.assertIn('ron_camera.log: [hooks] ERROR: signature mismatch', plug[0])
        self.assertEqual(len(self.shot_files()), 1)
        self.assertTrue(self.shot_files()[0].endswith('-plugin.png'))
        loader = self.game / 'plugins' / 'loader.log'
        loader.write_bytes(b'loader: plugin load failed\r\n')     # a log that appears during the run
        crash = self.game / 'plugins' / 'RON Revived' / 'crash' / 'crash-1.txt'
        crash.write_text('stack', encoding='utf-8')
        self.clock.t += 5
        self.rec.finish('game closed')
        grown = (self.run_dir / 'plugins' / 'ron_camera.log').read_bytes()
        self.assertEqual(grown, b'camera ready\r\n[hooks] ERROR: signature mismatch at 0x123\r\npartial')
        self.assertEqual((self.run_dir / 'plugins' / 'loader.log').read_bytes(), b'loader: plugin load failed\r\n')
        self.assertTrue((self.run_dir / 'plugins' / 'crash' / 'crash-1.txt').exists())
        self.assertEqual(len(self.kinds('plugin')), 2)

    def test_plugin_line_gets_whole_lines(self):
        """plugin_line (the daemon's ally requests) gets each whole new line with the frame; a part line waits for
        its end, a failing reader stops nothing."""
        log = self.game / 'plugins' / 'RON Revived' / 'ron_camera.log'
        log.write_bytes(b'old line before the run\r\n')
        got = []

        def reader(name, line, frame):
            got.append((name, line, frame))
            raise RuntimeError('a reader in trouble')
        self.make(plugin_line=reader)
        self.you('match', 0, on=True)
        with open(log, 'ab') as f:
            f.write(b'2026-12-10 00:07:02  ally request: player 0 asks player 2 to join an attack (army of 7 at '
                    b'cell 6,72)\r\nally req')
        self.frames_tick(15)
        self.assertEqual(got, [('ron_camera.log', '2026-12-10 00:07:02  ally request: player 0 asks player 2 to '
                                'join an attack (army of 7 at cell 6,72)', 15)])
        with open(log, 'ab') as f:
            f.write(b"uest: player 0's army goes (waited long enough)\r\n")
        self.frames_tick(30)
        self.assertEqual(got[-1][1], "ally request: player 0's army goes (waited long enough)")
        self.assertEqual(len(got), 2)

    # -- the status line --------------------------------------------------------------------------------------------
    def test_status_line_every_60s_game_time(self):
        self.status = 'food 200 (+60/min), pop 10/40, Classical Age, score 120'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(899, 70)
        self.assertEqual(self.kinds('status'), [])
        self.frames_tick(900, 1)
        self.assertEqual(len(self.kinds('status')), 1)
        self.assertIn('pop 10/40', self.kinds('status')[0])
        self.frames_tick(1800, 10)                   # 60 s of game time, but only 10 s of wall time
        self.assertEqual(len(self.kinds('status')), 1)
        self.frames_tick(1815, 51)
        self.assertEqual(len(self.kinds('status')), 2)
        self.status = None                           # outside a match the daemon answers None
        self.frames_tick(3000, 61)
        self.assertEqual(len(self.kinds('status')), 2)

    def test_status_line_is_read_outside_the_lock(self):
        # If the tick held the Recorder's lock while the status line called the game, a game notice would wait for
        # that lock on Frida's message thread (the one that delivers the game's replies), and every call to the game
        # would hang. A notice arriving while the status line runs must get through.
        import threading
        free = []

        def line():
            t = threading.Thread(target=self.rec.after_notice, args=('log', 'Arquebusiers created.', 900))
            t.start()
            t.join(2)
            free.append(not t.is_alive())
            return 'pop 10/40'
        self.make(status_line=line)
        self.you('match', 0, on=True)
        self.frames_tick(900, 61)
        self.assertEqual(free, [True])
        self.assertEqual(len(self.kinds('status')), 1)

    # -- the multiplayer debug mode (docs/debug-sessions.md) --------------------------------------------------------
    def test_mp_logs_commands(self):
        self.make()
        self.you('match', 0, on=True)
        self.you('mp', 0, on=True)
        m = struct.pack('<Biiii', 7, 41 * 192 + 96, 77 * 192 + 96, 0, 0) + struct.pack('<bbbbb', 1, 2, -1, -1, 0)
        g = bytes([0, 1, 0]) + struct.pack('<h', 5)
        self.you('cmd', 30, play=2, own=True, len=len(g), hex=g.hex(), group={'who': 0, 'ids': [5], 'types': [0x3C]})
        self.you('cmd', 31, play=2, own=True, len=len(m), hex=m.hex())
        self.you('cmd', 32, play=3, own=False, len=len(m), hex=m.hex())
        cmds = self.kinds('cmd')
        self.assertEqual(len(cmds), 2, self.lines())
        self.assertTrue(cmds[0].endswith('play 2 (this machine): move Hoplite #5 to tile 41,77'), cmds[0])
        self.assertIn('play 3: ', cmds[1])
        self.assertFalse(any('commands not logged' in ln for ln in self.lines()))

    def test_mp_mode_lines_each_way(self):
        self.make()
        self.you('match', 0, on=True)
        self.you('mp', 0, on=True)
        self.you('mp', 5, on=True)                   # said once
        self.frames_tick(15)
        self.you('match', 15, on=False)              # the match ends: the mode goes off with it
        self.you('mp', 15, on=False)                 # the game's own off after it: not said twice
        self.you('match', 20, on=True)               # a single-player match next: no mode line
        self.you('match', 40, on=False)
        modes = [ln for ln in self.lines() if 'multiplayer debug mode' in ln]
        self.assertEqual(len(modes), 2, self.lines())
        self.assertTrue(modes[0].endswith('multiplayer debug mode on'), modes[0])
        self.assertTrue(modes[1].endswith('multiplayer debug mode off'), modes[1])
        self.assertFalse(self.rec.mp)
        self.you('match', 50, on=True)
        self.you('mp', 50, on=True)
        self.you('mp', 60, on=False)                 # off from the game while the match goes on
        modes = [ln for ln in self.lines() if 'multiplayer debug mode' in ln]
        self.assertEqual([ln.rsplit(' ', 1)[1] for ln in modes], ['on', 'off', 'on', 'off'])

    # -- errors on screen (docs/debug-sessions.md): the lines offered to the game's message log ---------------------
    def test_severe_line_text(self):
        self.make_scripts()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=3, text='Out of memory', caller=0)
        self.clock.t += 3
        self.you('error', 60, level=2, text='Unit lost its path', caller=0)
        self.clock.t += 3
        self.you('error', 61, level=2, text='Unit lost its path', caller=0)     # the same problem: no second line
        self.assertEqual(self.posted, ['[Debugger] severe problem saved (fatal)',
                                       '[Debugger] severe problem saved (error)'])

    def test_problem_lines_offered_in_a_match(self):
        log = self.game / 'plugins' / 'loader.log'
        log.write_bytes(b'')
        self.make_scripts()
        self.you('error', None, level=1, text='a warning at the menus', caller=0)       # no message log there
        self.rec.on_event({'type': 'popup', 'frame': None, 'caption': 'Rise of Nations', 'text': 'Menu box',
                           'answer': None, 'shown': True})
        self.assertEqual(self.posted, [])
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 16, level=1, text='Safe to Ignore:\r\n  PROBABLY a warning', caller=0)
        self.script(17, 'ERROR: Line 12: unknown name')
        self.script(18, 'compiling the scenario script')                       # script output, not an error
        with open(log, 'ab') as f:
            f.write(b'plugin X: load failed\r\n')
        self.frames_tick(30)
        self.rec.on_event({'type': 'popup', 'frame': 31, 'caption': 'Rise of Nations', 'text': 'Out of memory',
                           'answer': 5, 'shown': False})
        self.assertEqual(self.posted, ['[Debugger] warning: Safe to Ignore: PROBABLY a warning',
                                       '[Debugger] script: ERROR: Line 12: unknown name',
                                       '[Debugger] plugin: loader.log: plugin X: load failed',
                                       '[Debugger] box: Rise of Nations: Out of memory'])
        box = self.kinds('msgbox')
        self.assertTrue(box[0].endswith('"Rise of Nations": Menu box (shown)'), box[0])
        self.assertTrue(box[1].endswith('"Rise of Nations": Out of memory (not shown: answered 5)'), box[1])


if __name__ == '__main__':
    unittest.main()
