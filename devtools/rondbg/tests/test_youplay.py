import json
import re
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import commands  # noqa: E402
import youplay  # noqa: E402
from framebuf import Frame  # noqa: E402

TYPES = {0x32: 'Citizen', 0x3C: 'Hoplite'}
LINE = re.compile(r'^(--:--|\d{2,}:\d{2})  +(-|\d+)  (\S+) +(.*)$')


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeShots:
    """A ShotSource: JPEG frames pushed by the test, PNGs on request."""
    def __init__(self):
        self.wants = []
        self.cur = None
        self.seq = 0
        self.png_calls = []
        self.png_error = None           # raised when jpeg == 0
        self.png_timeout = False

    def push(self, game_frame, size=1000):
        self.seq += 2
        self.cur = Frame(self.seq, 640, 360, game_frame, 0, 'jpeg', b'J' * size)

    def want(self, on, rate, quality):
        self.wants.append((on, rate, quality))

    def latest(self, after=None):
        if self.cur and self.cur.seq != after:
            return self.cur
        return None

    def png(self, timeout_s, jpeg=0):
        self.png_calls.append((timeout_s, jpeg))
        if self.png_timeout:
            raise TimeoutError('no screenshot within 5.0 s')
        if jpeg == 0 and self.png_error:
            raise self.png_error
        gf = self.cur.game_frame if self.cur else 0
        return Frame(99, 1920, 1080, gf, 0, 'jpeg' if jpeg else 'png', b'P' * 5000)


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='youplay-'))
        self.run = self.tmp / 'runs' / '2026-12-07-001'
        self.run.mkdir(parents=True)
        (self.run / 'run.json').write_text(json.dumps({'pid': 1, 'ended': '2026-12-07 10:00:00'}), encoding='utf-8')
        self.game = self.tmp / 'game'
        (self.game / 'plugins' / 'RON Revived' / 'crash').mkdir(parents=True)
        self.clock = Clock()
        self.shots = FakeShots()
        self.said = []
        self.status = None
        self.severe = []
        self.posted = []
        self.gamelog = self.tmp / 'user' / 'Logs' / 'gamelog.txt'
        self.gamelog.parent.mkdir(parents=True)

    def tearDown(self):
        rec = getattr(self, 'rec', None)
        if rec is not None and rec.ended is None:
            rec.finish('test over')
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, **kw):
        args = dict(clock=self.clock, shots=self.shots, say=self.said.append, decoder=commands.Decoder(),
                    type_name=lambda t: TYPES.get(t, 'type %d' % t),
                    plugin_logs=youplay.default_plugin_logs(self.game), crash_dir=youplay.crash_dir(self.game),
                    status_line=lambda: self.status, background=False, on_severe=self.severe.append,
                    post_line=self.posted.append, match_text=lambda: 'Match: Quick Battle\r\n',
                    installed_text=lambda: 'Plugins\r\n  RON Revived\r\n', game_log=self.gamelog,
                    free_bytes=lambda p: 100 * 2 ** 30)
        args.update(kw)
        self.rec = youplay.Recorder(self.run, **args)
        self.rec.start('Random Land Map, Small, 2 players: Greeks (you), Romans (computer)')
        return self.rec

    def you(self, kind, frame, **kw):
        ev = {'type': 'you', 'kind': kind, 'frame': frame, 't': self.clock.t}
        ev.update(kw)
        self.rec.on_event(ev)

    def lines(self):
        p = self.run / 'timeline.txt'
        return p.read_text(encoding='utf-8').splitlines() if p.exists() else []

    def kinds(self, kind):
        return [ln for ln in self.lines() if LINE.match(ln) and LINE.match(ln).group(3) == kind]

    def shot_files(self):
        d = self.run / 'shots'
        return sorted(p.name for p in d.iterdir() if p.is_file()) if d.exists() else []

    def frames_tick(self, frame, dt=1.0):
        """Time passes: the game draws a new frame and the second's tick runs."""
        self.clock.t += dt
        self.shots.push(frame)
        self.rec.tick()

    # -- the timeline ------------------------------------------------------------------------------------------------
    def test_timeline_format(self):
        self.make()
        self.you('match', 0, on=True)
        self.you('pause', 150, on=True)
        self.you('pause', 9000, on=False)
        raw = (self.run / 'timeline.txt').read_bytes()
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

    # -- triggers ----------------------------------------------------------------------------------------------------
    def script(self, frame, text):
        """A script error in the debug output (the writer a script compiler function): an ordinary trigger."""
        self.rec.on_event({'type': 'log', 'frame': frame, 'src': 'G', 'text': text, 'caller': 0x401000})

    def make_scripts(self, **kw):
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
        before = sorted((self.run / 'shots' / '41-script-before').iterdir())
        self.assertEqual([p.name for p in before], ['01.jpg', '02.jpg', '03.jpg'])
        self.assertIn('shots\\41-script', self.kinds('script')[1])
        self.assertEqual(len(self.kinds('shot')), 1)
        self.assertEqual(self.incident_dirs(), [])                  # not severe

    # -- the stock game's own messages (vanilla.py) -------------------------------------------------------------------
    FUNCS = {0x401000: 'Compiler::comp_error', 0x402000: 'CircleRender::init', 0x403000: 'OptionInfo::init',
             0x404000: 'Filemap::open_read', 0x405000: 'SomeMod::init'}

    def test_vanilla_messages_left_out(self):
        # run 2026-12-10-003's 18 problems: all the stock game's own; none is a problem any more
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
        debug = (self.run / 'debug.txt').read_text(encoding='utf-8')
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
        inc = self.run / 'incidents' / '01-00.53-error'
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
        grown = (self.run / 'plugins' / 'ron_camera.log').read_bytes()
        self.assertEqual(grown, b'camera ready\r\n[hooks] ERROR: signature mismatch at 0x123\r\npartial')
        self.assertEqual((self.run / 'plugins' / 'loader.log').read_bytes(), b'loader: plugin load failed\r\n')
        self.assertTrue((self.run / 'plugins' / 'crash' / 'crash-1.txt').exists())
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
        self.assertFalse((self.run / 'shots').exists() and any((self.run / 'shots').iterdir()))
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
        before = self.run / 'incidents' / '01-00.04-freeze' / 'before'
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
        before = self.run / 'incidents' / '01-00.02-crash' / 'before'
        self.assertEqual(sorted(p.name for p in before.iterdir()), ['01.jpg', '02.jpg'])
        self.assertTrue(any('crash' in ln for ln in self.kinds('severe')))
        self.assertRegex((before.parent / 'incident.txt').read_text(encoding='utf-8'),
                         r'shot\.png +not taken \(the game crashed, froze or died: the frames before only\)')
        self.assertTrue(any('ended' in ln for ln in self.kinds('match')))

    def test_end_pressed_exit_is_no_crash(self):
        # run 2026-12-10-003: End closed the game and its detached message reached the Recorder before finish():
        # with 'stopping' (game.py's stop) the exit is the person's End, not a crash, in either order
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
        # run 2026-12-10-010: the tick held the Recorder's lock while the status line called the game, a game notice
        # waited for that lock on Frida's message thread (the one that delivers the game's replies), and every call
        # to the game hung. A notice arriving while the status line runs must get through.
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

    # -- the end -----------------------------------------------------------------------------------------------------
    def test_finish_without_match(self):
        self.make()
        path = self.rec.finish('game closed')
        self.assertEqual(path, self.run / 'summary.txt')
        text = path.read_text(encoding='utf-8')
        self.assertIn('no match played', text)
        self.assertIn('Random Land Map', text)
        self.assertIn('game closed', text)
        self.assertEqual(self.said, ["The person's game ended (game closed); logs in %s; read summary.txt first; "
                                     "review only when the person asks." % self.run])
        info = json.loads((self.run / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual((info['player'], info['recording'], info['how_ended']), ('you', True, 'game closed'))
        self.assertEqual(info['pid'], 1)
        self.assertEqual(self.rec.card()['ended'], 'game closed')

    def test_session_names_who_plays(self):
        # docs/debug-sessions.md "Debug sessions": the Recorder runs for every start, the agent's games too
        self.make()
        self.assertEqual(self.kinds('note')[0].split(None, 3)[3], 'Debug session: the person plays')
        self.rec.finish('test over')
        self.assertTrue(self.rec.summary_path.read_text(encoding='utf-8').startswith(
            'Debug session %s: the person played; the agent did not act.' % self.run.name))
        self.assertEqual(self.rec.run_info()['player'], 'you')
        (self.run / 'timeline.txt').unlink()
        self.said.clear()
        self.make(player='agent')
        self.assertEqual(self.kinds('note')[0].split(None, 3)[3], 'Debug session: the agent plays')
        self.rec.mark('agent')
        self.assertIn('marked by the agent', '\n'.join(self.kinds('mark')))
        self.rec.finish('stopped')
        self.assertTrue(self.rec.summary_path.read_text(encoding='utf-8').startswith(
            'Debug session %s: the agent played.' % self.run.name))
        info = json.loads((self.run / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(info['player'], 'agent')
        self.assertEqual(self.said, [])           # the agent is not told its own game ended as if it were the person's
        with self.assertRaises(ValueError):
            self.make(player='robot')

    def test_finish_is_idempotent(self):
        self.make()
        self.you('match', 0, on=True)
        a = self.rec.finish('End pressed')
        n = len(self.lines())
        b = self.rec.finish('game exited: process-terminated')
        self.assertEqual(a, b)
        self.assertEqual(len(self.said), 1)
        self.assertIn('End pressed', self.said[0])
        self.assertEqual(len(self.lines()), n)
        self.you('error', 50, level=2, text='after the end', caller=0)
        self.assertEqual(len(self.lines()), n)

    def test_summary_lists_shots_with_lines(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Unit lost its path', caller=0)
        self.clock.t += 5
        self.frames_tick(80)
        self.rec.mark()
        self.you('match', 300, on=False)
        card = self.rec.card()
        self.assertEqual((card['shots'], card['warnings'], card['ended']), (2, 1, None))
        self.assertIn('marked by you', card['last'])
        text = self.rec.finish('game closed').read_text(encoding='utf-8')
        self.assertIn('incidents\\01-00.01-error\\shot.png', text)
        self.assertIn('Unit lost its path', text)
        self.assertIn('shots\\80-mark.png', text)
        self.assertIn('matches: 1', text.lower())
        self.assertRegex(text, r'severe\s+1')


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
        self.assertTrue((self.run / 'shots' / '15-mark-before' / '01.jpg').exists())
        self.assertFalse(self.rec._worker.is_alive())

    # -- incidents (docs/debug-sessions.md "Severe problems", "The incident folder") ----------------------------------
    def incident_dirs(self):
        d = self.run / 'incidents'
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []

    def test_recent_problems_behind_the_count(self):
        # the window's debug card lists the problem lines its count counts: the latest few, a repeat counted on one
        self.make()
        self.you('match', 0, on=True)
        self.you('error', 40, level=1, text='Safe to Ignore: PROBABLY a warning')
        self.you('error', 41, level=1, text='Safe to Ignore: PROBABLY a warning')
        got = self.rec.recent_problems()
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]['kind'], got[0]['n'], got[0]['text']),
                         ('warning', 2, 'WARNING: Safe to Ignore: PROBABLY a warning'))
        self.assertEqual(got[0]['at'], youplay.game_time(41))
        for i in range(youplay.RECENT_PROBLEMS + 2):
            self.you('error', 50 + i, level=1, text='other %d' % i)
        got = self.rec.recent_problems()
        self.assertEqual(len(got), youplay.RECENT_PROBLEMS)
        self.assertEqual(got[-1]['text'], 'WARNING: other %d' % (youplay.RECENT_PROBLEMS + 1))
        self.assertEqual(self.rec.card()['warnings'], 2 + youplay.RECENT_PROBLEMS + 2)

    def test_level2_is_severe_level1_is_line(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (10, 20, 30):
            self.frames_tick(f, 0.25)
        self.you('error', 40, level=1, text='Safe to Ignore: PROBABLY a warning', caller=0x401000)
        self.assertEqual(self.incident_dirs(), [])
        self.assertEqual(len(self.kinds('warning')), 1)
        self.assertEqual(self.severe, [])
        self.you('error', 41, level=2, text='Something broke', caller=0x401000)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])
        folder = self.run / 'incidents' / '01-00.02-error'
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['before', 'incident.txt', 'installed.txt', 'match-log.txt', 'match.txt', 'shot.png'])
        self.assertEqual(sorted(p.name for p in (folder / 'before').iterdir()), ['01.jpg', '02.jpg', '03.jpg'])
        self.assertEqual(self.shot_files(), [])                     # the shot went into the incident, not shots\
        self.assertEqual((folder / 'match.txt').read_bytes(), b'Match: Quick Battle\r\n')
        self.assertEqual((folder / 'installed.txt').read_bytes(), b'Plugins\r\n  RON Revived\r\n')
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        for want in ('Kind: error', 'Text: Something broke', 'Level: 2 (ERROR)', 'Who played: the person',
                     'Guess: no agent guess yet'):
            self.assertIn(want, text)
        self.assertRegex(text, r'shot\.png +written, 1920x1080')
        self.assertRegex(text, r'before\\ +3 frames \(frames 10\.\.30\)')
        self.assertRegex(text, r'match-log\.txt +written')
        self.assertEqual([i.folder for i in self.severe], ['incidents\\01-00.02-error'])
        self.assertEqual(self.posted, ['[Debugger] warning: Safe to Ignore: PROBABLY a warning',
                                       '[Debugger] severe problem saved (error)'])
        self.clock.t += 3
        self.you('error', 90, level=3, text='Fatal thing', caller=0x401000)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error', '02-00.06-fatal'])
        self.assertIn('Level: 3 (FATAL)',
                      (self.run / 'incidents' / '02-00.06-fatal' / 'incident.txt').read_text(encoding='utf-8'))
        self.assertEqual(len(self.kinds('severe')), 2)
        self.assertEqual(self.kinds('error'), [])
        self.assertEqual(self.rec.card()['warnings'], 3)            # the card counts severe lines among its warnings

    def test_severe_line_names_folder(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        for i in range(100):                                     # an ERROR report every frame
            self.clock.t += 1 / 15
            self.you('error', 30 + i, level=2, text='Bad thing %d' % i, caller=0x401000)
        sev = self.kinds('severe')
        self.assertTrue(sev[0].endswith('ERROR: Bad thing 0 -> incidents\\01-00.02-error'), sev[0])
        self.assertLessEqual(len(self.lines()), 12, self.lines())   # the repeats fold
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])  # one folder, one agent message, one line posted
        self.assertEqual(len(self.severe), 1)
        self.assertEqual(len(self.posted), 1)
        self.you('pause', 200, on=True)
        folded = [ln for ln in self.kinds('severe') if re.search(r'error again -> incidents\\01-00\.02-error \(x98\)$',
                                                                   ln)]
        self.assertTrue(folded, self.lines())
        self.assertIn('This problem: seen 100 times, last at 00:08',
                      (self.run / 'incidents' / '01-00.02-error' / 'incident.txt').read_text(encoding='utf-8'))
        self.rec.mark('key')                                     # an ordinary mark stays a mark, in shots\
        self.assertEqual(self.incident_dirs(), ['01-00.02-error'])
        self.assertTrue(self.shot_files()[0].endswith('-mark.png'))
        self.rec.mark('button', severe=True)                     # the severe mark: always a new incident
        self.rec.mark('button', severe=True)
        self.assertEqual(self.incident_dirs(), ['01-00.02-error', '02-00.13-mark', '03-00.13-mark'])
        self.assertTrue(self.kinds('severe')[-1].endswith('-> incidents\\03-00.13-mark'))
        self.assertEqual(self.rec.mark('key', severe=True), 'saved in incidents\\04-00.13-mark')

    def test_crash_folder_new_file_is_severe(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        (crash / 'crash_20261201_100000.txt').write_text('an older report', encoding='utf-8')
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.frames_tick(30)
        self.assertEqual(self.incident_dirs(), [])               # a report from before the session: not new
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005 at ron_camera.dll+0x1234',
                                                          encoding='utf-8')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)
        self.clock.t += 1
        self.rec.tick()
        self.assertEqual(self.incident_dirs(), ['01-00.02-revived-crash'])
        folder = self.run / 'incidents' / '01-00.02-revived-crash'
        self.assertEqual(sorted(p.name for p in (folder / 'revived-crash').iterdir()),
                         ['crash_20261208_101500.dmp', 'crash_20261208_101500.txt'])
        self.assertTrue((folder / 'before').is_dir())
        self.assertFalse((folder / 'shot.png').exists())          # the game has died: the frames before only
        self.assertEqual(self.shots.png_calls, [])
        sev = self.kinds('severe')
        self.assertEqual(len(sev), 1)
        self.assertIn('RON Revived wrote a crash report: crash_20261208_101500', sev[0])
        self.assertRegex((folder / 'incident.txt').read_text(encoding='utf-8'), r'revived-crash\\ +2 files copied')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\1' * 600)     # the dump grows: copied again
        self.clock.t += 1
        self.rec.tick()
        self.assertEqual((folder / 'revived-crash' / 'crash_20261208_101500.dmp').stat().st_size, 604)
        self.assertEqual(len(self.kinds('severe')), 1)
        self.assertEqual(len(self.severe), 1)

    def test_crash_and_freeze_are_severe(self):
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30, 45, 60):
            self.frames_tick(f, 0.25)
        for _ in range(6):
            self.clock.t += 1
            self.rec.tick()
        self.assertEqual(self.incident_dirs(), ['01-00.04-freeze'])
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': 'access violation',
                           't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-00.04-freeze', '02-00.04-crash'])
        self.assertEqual(self.shots.png_calls, [])
        self.assertEqual([i.kind for i in self.severe], ['freeze', 'crash'])

    def test_detached_after_filter_is_same_incident(self):
        # the crash caught in UnhandledExceptionFilter makes the incident (the daemon dumps it); the process ending
        # after it is the same crash: counted, no second folder, on_severe once
        self.make()
        self.you('match', 0, on=True)
        for f in (15, 30):
            self.frames_tick(f, 0.25)
        text = 'the game crashed: exception 0xC0000005 (access violation) in riseofnations.exe'
        inc = self.rec.crash_filter(text, 'riseofnations.exe')
        self.assertEqual(self.incident_dirs(), ['01-00.02-crash'])
        self.assertFalse(inc.dump_pending.is_set())             # the daemon's dump sets it
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                           't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-00.02-crash'])
        self.assertEqual(inc.seen, 2)
        self.assertEqual([i.kind for i in self.severe], ['crash'])
        txt = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertIn('Where: riseofnations.exe', txt)
        self.assertIn('seen 2 times', txt)
        self.assertTrue(any('crash again -> incidents\\01-00.02-crash' in ln for ln in self.lines()))
        self.assertFalse(self.rec.match)                        # the match closed with the crash

    def test_revived_files_join_the_crash_incident(self):
        # RON Revived's filter writes its report and minidump after ours released the game; the process then ends:
        # the files go into the crash incident's revived-crash\, no incident of their own, even when no tick saw them
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)
        self.clock.t += 0.5
        self.rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                           't': self.clock.t})
        self.rec.finish('the game closed')
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash'])
        got = inc.path / 'revived-crash'
        self.assertEqual(sorted(p.name for p in got.iterdir()), ['crash_20261208_101500.dmp',
                                                                 'crash_20261208_101500.txt'])
        self.assertRegex((inc.path / 'incident.txt').read_text(encoding='utf-8'), r'revived-crash\\ +2 files copied')
        self.assertEqual([i.kind for i in self.severe], ['crash'])

    def test_revived_files_seen_by_the_tick_join_the_crash_too(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        self.clock.t += 1
        self.rec.tick()
        (crash / 'crash_20261208_101500.dmp').write_bytes(b'MDMP' + b'\0' * 60)       # written later
        self.rec.finish('the game closed')                     # finish looks one last time
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash'])
        self.assertEqual(sorted(p.name for p in (inc.path / 'revived-crash').iterdir()),
                         ['crash_20261208_101500.dmp', 'crash_20261208_101500.txt'])

    def test_revived_files_long_after_a_crash_are_their_own(self):
        crash = self.game / 'plugins' / 'RON Revived' / 'crash'
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        inc = self.rec.crash_filter('the game crashed: exception 0xC0000005 (access violation) in x.dll', 'x.dll')
        inc.dump_pending.set()
        (crash / 'crash_20261208_101500.txt').write_text('EXCEPTION C0000005', encoding='utf-8')
        self.frames_tick(30, youplay.REVIVED_JOIN_S + 1)        # the game went on (a caught exception)
        self.assertEqual(self.incident_dirs(), ['01-00.01-crash', '02-00.02-revived-crash'])
        self.assertFalse((inc.path / 'revived-crash').exists())

    def test_past_the_cap_incident_txt_only(self):
        # docs/debug-sessions.md "Severe problems": past the cap a new problem's folder holds incident.txt only;
        # no game reads (match.txt), no log copies, no shot; the line still names the folder, on_severe still runs
        reads = []
        self.make(match_text=lambda: reads.append('match') or 'Match\r\n',
                  installed_text=lambda: reads.append('installed') or 'Plugins\r\n')
        self.rec.book.max_incidents = 1
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='First trouble', caller=0)
        self.assertEqual(reads, ['match', 'installed'])
        self.clock.t += 40
        self.frames_tick(30)
        self.you('error', 40, level=3, text='Second trouble', caller=0)
        self.assertEqual(reads, ['match', 'installed'])         # no game read for the second
        folder = self.run / 'incidents' / '02-00.02-fatal'
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['incident.txt'])
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        self.assertIn('this folder holds incident.txt only', text)
        self.assertRegex(text, r'shot\.png +skipped \(limit\)')
        self.assertTrue(self.kinds('severe')[-1].endswith('-> incidents\\02-00.02-fatal (limit: incident.txt only)'))
        self.assertEqual([i.n for i in self.severe], [1, 2])     # the daemon still gets it (the line, the agent)
        self.assertEqual(len(self.posted), 2)
        self.assertEqual(self.rec.n_shots, 1)

    def test_early_incident_adopted(self):
        # a crash before the Recorder existed (loading): the daemon opened it in the session's Book; the Recorder
        # takes that Book, names the incident in its timeline and its summary, and the later detached counts in
        import incident
        book = incident.Book(self.run, clock=self.clock, free_bytes=lambda p: 100 * 2 ** 30, player='you')
        early = book.open('crash', 'the game crashed: exception 0xC0000005 (access violation) in plugin.dll',
                          frame=None, game_time=None, where='plugin.dll')
        early.early = True
        rec = self.make(book=book)
        self.assertIs(rec.book, book)
        rec.adopt_early()
        rec.adopt_early()                                        # once
        lines = [ln for ln in self.kinds('severe') if 'before the session' in ln]
        self.assertEqual(len(lines), 1)
        self.assertIn('-> incidents\\01-xx.xx-crash', lines[0])
        rec.on_event({'type': 'detached', 'pid': 1, 'reason': 'process-terminated', 'crash': None,
                      't': self.clock.t})
        self.assertEqual(self.incident_dirs(), ['01-xx.xx-crash'])
        self.assertEqual(early.seen, 2)
        text = rec.finish('the start failed').read_text(encoding='utf-8')
        self.assertIn('Incidents: 1', text)
        self.assertRegex(text, r'01  crash +--:--  incidents\\01-xx\.xx-crash')

    def test_match_log_sections(self):
        self.gamelog.write_bytes(b'gamelog line before the session\r\n')
        cam = self.game / 'plugins' / 'RON Revived' / 'ron_camera.log'
        cam.write_bytes(b'camera line before the session\r\n')
        self.make()
        self.rec.on_event({'type': 'log', 'frame': None, 'src': 'G', 'text': 'debug line at the menus'})
        self.rec.note('a note at the menus')
        self.you('match', 0, on=True)
        self.rec.on_event({'type': 'log', 'frame': 5, 'src': 'G', 'text': 'debug line in the match'})
        with open(self.gamelog, 'ab') as fh:
            fh.write(b'gamelog line in the match\r\n')
        with open(cam, 'ab') as fh:
            fh.write(b'camera line in the match\r\n')
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Something broke', caller=0)
        text = (self.run / 'incidents' / '01-00.01-error' / 'match-log.txt').read_text(encoding='utf-8')
        heads = [ln for ln in text.splitlines() if ln.startswith('== ')]
        self.assertEqual(heads, ['== Timeline ==', '== Debug output ==', '== Game log (gamelog.txt) ==',
                                 '== Plugin logs =='])
        part = {h: text.split(h, 1)[1] for h in heads}
        self.assertIn('match started (1)', part['== Timeline =='].split('== Debug output ==')[0])
        self.assertIn('ERROR: Something broke', part['== Timeline =='].split('== Debug output ==')[0])
        self.assertNotIn('a note at the menus', text)
        self.assertIn('debug line in the match', part['== Debug output =='])
        self.assertNotIn('debug line at the menus', text)
        self.assertIn('gamelog line in the match', part['== Game log (gamelog.txt) =='])
        self.assertNotIn('gamelog line before the session', text)
        self.assertIn('-- ron_camera.log --', part['== Plugin logs =='])
        self.assertIn('camera line in the match', part['== Plugin logs =='])
        self.assertNotIn('camera line before the session', text)

    def test_summary_lists_incidents(self):
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=2, text='Unit lost its path', caller=0)
        self.clock.t += 5
        self.frames_tick(80)
        self.rec.mark('button', severe=True)
        (self.run / 'incidents' / '02-00.05-mark' / 'guess.md').write_text('# What happened', encoding='utf-8')
        text = self.rec.finish('game closed').read_text(encoding='utf-8')
        self.assertIn('Incidents: 2', text)
        self.assertRegex(text, r'01  error +00:01  incidents\\01-00\.01-error  seen once, guess not written')
        self.assertRegex(text, r'02  mark +00:05  incidents\\02-00\.05-mark  seen once, guess written')
        info = json.loads((self.run / 'run.json').read_text(encoding='utf-8'))
        self.assertEqual(info['incidents'], [{'n': 1, 'kind': 'error', 'folder': 'incidents\\01-00.01-error'},
                                             {'n': 2, 'kind': 'mark', 'folder': 'incidents\\02-00.05-mark'}])
        self.assertEqual(self.rec.run_info()['incidents'], info['incidents'])

    def test_severe_callbacks_failing_keep_the_folder(self):
        def boom(*_a):
            raise RuntimeError('the game did not answer')
        self.make(match_text=boom, installed_text=None, on_severe=boom, post_line=boom)
        self.you('match', 0, on=True)
        self.frames_tick(15)
        self.you('error', 20, level=3, text='Out of memory', caller=0)
        folder = self.run / 'incidents' / '01-00.01-fatal'
        text = (folder / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'match\.txt +not written: RuntimeError: the game did not answer')
        self.assertRegex(text, r'installed\.txt +not written \(no reader\)')
        self.assertRegex(text, r'dump\.txt +not made yet')
        self.assertTrue((folder / 'match-log.txt').exists())
        self.assertTrue(any('severe problem not handed on' in ln for ln in self.kinds('note')), self.lines())

    # -- the freeze rule and the multiplayer debug mode (docs/debug-sessions.md) ------------------------------------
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

    def test_report_stack_reaches_the_incident(self):
        # hooks/you-play.js takes the stack and registers at a level 2/3 report (the box is answered after it): the
        # incident keeps them for the daemon's dump.txt
        self.make()
        self.you('match', 0, on=True)
        self.frames_tick(15)
        stack = [0x00A2E550, 0x0057F1A3, 0x06001234]
        regs = {'eax': 1, 'ecx': 0x0A1B2C30, 'esp': 0x0019F000, 'eip': 0x00A2E550}
        self.you('error', 20, level=2, text='Unit lost its path', caller=0, stack=stack, regs=regs, threadId=4242)
        self.assertEqual(len(self.severe), 1)
        self.assertEqual(self.severe[0].report_stack, {'thread_id': 4242, 'level': 2, 'text': 'Unit lost its path',
                                                       'frames': stack, 'regs': regs})
        self.clock.t += 3
        self.you('error', 60, level=3, text='No stack sent', caller=0)                  # older agent: none
        self.assertIsNone(self.severe[1].report_stack)
        self.clock.t += 3
        self.you('error', 61, level=1, text='a warning', caller=0, stack=stack)        # level 1: no incident
        self.assertEqual(len(self.severe), 2)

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


class AdapterTest(unittest.TestCase):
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
