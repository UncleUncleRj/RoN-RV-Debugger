"""Shared by the Recorder tests (test_recorder_timeline.py, test_recorder_freezes.py, test_recorder_incidents.py,
test_recorder_end.py; test_aftermatch.py and test_talk.py use Clock and FakeShots): a clock, a fake screenshot
source, and RecorderCase, a Recorder over a temporary run folder with the helpers that feed it and read what it
wrote."""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import commands  # noqa: E402
import youplay  # noqa: E402
from framebuf import Frame  # noqa: E402


# Type index -> name: the Recorder's type_name.
TYPES = {0x32: 'Citizen', 0x3C: 'Hoplite'}


# One timeline.txt line: game time (or --:--), frame (or -), kind, text.
LINE = re.compile(r'^(--:--|\d{2,}:\d{2})  +(-|\d+)  (\S+) +(.*)$')


class Clock:
    """A clock the test sets: the Recorder's time.time."""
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


class RecorderCase(unittest.TestCase):
    """A Recorder over a temporary run folder, with its clock, its shots and the lists it reports to (said, severe,
    posted); the helpers feed it and read what it wrote. It holds no tests: each Recorder test class derives from it."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='youplay-'))
        self.run_dir = self.tmp / 'runs' / '2026-12-07-001'
        self.run_dir.mkdir(parents=True)
        (self.run_dir / 'run.json').write_text(json.dumps({'pid': 1, 'ended': '2026-12-07 10:00:00'}), encoding='utf-8')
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
        """The Recorder, started, with the test's fakes; kw replaces any of its arguments."""
        args = dict(clock=self.clock, shots=self.shots, say=self.said.append, decoder=commands.Decoder(),
                    type_name=lambda t: TYPES.get(t, 'type %d' % t),
                    plugin_logs=youplay.default_plugin_logs(self.game), crash_dir=youplay.crash_dir(self.game),
                    status_line=lambda: self.status, background=False, on_severe=self.severe.append,
                    post_line=self.posted.append, match_text=lambda: 'Match: Quick Battle\r\n',
                    installed_text=lambda: 'Plugins\r\n  RON Revived\r\n', game_log=self.gamelog,
                    free_bytes=lambda p: 100 * 2 ** 30)
        args.update(kw)
        self.rec = youplay.Recorder(self.run_dir, **args)
        self.rec.start('Random Land Map, Small, 2 players: Greeks (you), Romans (computer)')
        return self.rec

    def you(self, kind, frame, **kw):
        """Send the Recorder a You event of this kind at this game frame."""
        ev = {'type': 'you', 'kind': kind, 'frame': frame, 't': self.clock.t}
        ev.update(kw)
        self.rec.on_event(ev)

    def lines(self):
        """timeline.txt's lines so far."""
        p = self.run_dir / 'timeline.txt'
        return p.read_text(encoding='utf-8').splitlines() if p.exists() else []

    def kinds(self, kind):
        """timeline.txt's lines of one kind."""
        return [ln for ln in self.lines() if LINE.match(ln) and LINE.match(ln).group(3) == kind]

    def shot_files(self):
        """The file names in the run's shots folder."""
        d = self.run_dir / 'shots'
        return sorted(p.name for p in d.iterdir() if p.is_file()) if d.exists() else []

    def frames_tick(self, frame, dt=1.0):
        """Time passes: the game draws a new frame and the second's tick runs."""
        self.clock.t += dt
        self.shots.push(frame)
        self.rec.tick()

    def incident_dirs(self):
        """The run's incident folder names, sorted."""
        d = self.run_dir / 'incidents'
        return sorted(p.name for p in d.iterdir()) if d.is_dir() else []
