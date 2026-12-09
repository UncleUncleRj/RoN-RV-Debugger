import json
import sys
import unittest
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from actions import ActionLog, Hub  # noqa: E402
from viewer import ViewerServer, audio_chunks, audio_part, frames, guard, mjpeg_part, sse  # noqa: E402

F = namedtuple('F', 'seq data')
A = namedtuple('A', 'end_pos sample_rate channels data')
class PageUrlTest(unittest.TestCase):
    def test_no_query_glued_to_api(self):
        # api(path) has no '?' since the token went: "api('stream.mjpg') + '&r=1'" asked for stream.mjpg&r=1 (404)
        import re
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / 'viewer' / 'view.js').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r"api\([^)]*\)\s*\+\s*['\"][&?]", js), [])


class GuardTest(unittest.TestCase):
    def test_guard_no_token(self):
        h = {'Host': '127.0.0.1:5185'}
        self.assertTrue(guard(h, 5185)[0])          # no token: this machine's own requests pass

    def test_guard_host(self):
        self.assertFalse(guard({'Host': 'evil.example:5185'}, 5185)[0])
        self.assertFalse(guard({}, 5185)[0])
        self.assertTrue(guard({'Host': 'localhost:5185'}, 5185)[0])
        self.assertFalse(guard({'Host': '127.0.0.1:9999'}, 5185)[0])

    def test_guard_origin(self):
        h = {'Host': '127.0.0.1:5185'}
        self.assertFalse(guard(dict(h, Origin='https://evil.example'), 5185)[0])
        self.assertTrue(guard(dict(h, Origin='http://127.0.0.1:5185'), 5185)[0])

    def test_guard_cross_site(self):
        h = {'Host': '127.0.0.1:5185'}
        self.assertFalse(guard(dict(h, **{'Sec-Fetch-Site': 'cross-site'}), 5185)[0])
        self.assertFalse(guard(dict(h, **{'Sec-Fetch-Site': 'same-site'}), 5185)[0])
        self.assertTrue(guard(dict(h, **{'Sec-Fetch-Site': 'same-origin'}), 5185)[0])


class FormatTest(unittest.TestCase):
    def test_mjpeg_framing(self):
        self.assertEqual(mjpeg_part(b'abc'),
                         b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 3\r\n\r\nabc\r\n')

    def test_audio_framing(self):
        import struct
        pkt = audio_part(48000, 2, b'\x01\x02\x03\x04')
        self.assertEqual(len(pkt), 20)
        magic, rate, ch, flags, n = struct.unpack('<4sIHHI', pkt[:16])
        self.assertEqual((magic, rate, ch, flags, n, pkt[16:]), (b'RPKT', 48000, 2, 0, 4, b'\x01\x02\x03\x04'))

    def test_sse_format(self):
        b = sse('action', {'op': 'click', 'x': 1})
        self.assertTrue(b.startswith(b'event: action\ndata: '))
        self.assertTrue(b.endswith(b'\n\n'))
        self.assertEqual(json.loads(b.split(b'data: ')[1]), {'op': 'click', 'x': 1})


class FakeReader:
    def __init__(self, items):
        self.items = list(items)

    def latest(self, wait, after=None):
        while self.items:
            f = self.items.pop(0)
            if f.seq != after:
                return f
        return None


class StreamTest(unittest.TestCase):
    def test_stream_rebinds_after_restart(self):
        a = FakeReader([F(2, b'a1'), F(4, b'a2')])
        b = FakeReader([F(2, b'b1')])
        seq = [a, a, a, b, b, None]
        calls = {'n': 0}

        def get_reader():
            r = seq[min(calls['n'], len(seq) - 1)]
            calls['n'] += 1
            return r
        got = [f.data for f in frames(get_reader, lambda: False, wait=0)]
        # b's first frame has the same seq as one of a's: still shown, because the reader changed
        self.assertEqual(got, [b'a1', b'a2', b'b1'])

    def test_stream_survives_a_reader_closed_mid_read(self):
        class Closed:
            def latest(self, wait, after=None):
                raise ValueError('mmap closed or invalid')
        b = FakeReader([F(2, b'b1')])
        seq = [Closed(), b, b, None]
        calls = {'n': 0}

        def get_reader():
            r = seq[min(calls['n'], len(seq) - 1)]
            calls['n'] += 1
            return r
        self.assertEqual([f.data for f in frames(get_reader, lambda: False, wait=0)], [b'b1'])

    def test_stream_ends_without_game(self):
        self.assertEqual(list(frames(lambda: None, lambda: False)), [])

    def test_audio_stream_rebinds_and_heartbeats(self):
        class FakeAudio:
            def __init__(self, items):
                self.items = list(items)

            def next_chunk(self, after=None, timeout_s=0.5):
                return self.items.pop(0) if self.items else None

        a = FakeAudio([A(480, 48000, 2, b'pcm1'), None])
        b = FakeAudio([A(480, 44100, 2, b'pcm2')])
        seq = [a, a, b, None]
        calls = {'n': 0}

        def get_reader():
            r = seq[min(calls['n'], len(seq) - 1)]
            calls['n'] += 1
            return r

        got = list(audio_chunks(get_reader, lambda: False, wait=0))
        self.assertEqual(got, [(48000, 2, b'pcm1'), (48000, 2, b''), (44100, 2, b'pcm2')])


class FakeDaemon:
    def __init__(self):
        self.hub = Hub()
        self.actions = ActionLog(self.hub)
        self.game = None
        self.streams = 0
        self.source = 'cli'

    def frames(self, need=True):
        return None

    def capture_status(self):
        return None


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.v = ViewerServer(FakeDaemon(), port=5290).start()

    def tearDown(self):
        self.v.stop()

    def get(self, path, headers=None):
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path), headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_page_and_refusals(self):
        code, body = self.get('/frame.jpg')
        self.assertEqual(code, 503)                     # no game
        code, _ = self.get('/stream.mjpg')
        self.assertEqual(code, 503)
        code, _ = self.get('/audio.pcm')
        self.assertEqual(code, 503)
        code, _ = self.get('/', {})
        self.assertEqual(code, 200)
        code, js = self.get('/view.js', {})
        self.assertEqual(code, 200)
        self.assertIn(b'audio.pcm', js)
        self.assertIn(b'id="mute"', js)
        self.assertIn(b'id="fs"', js)
        self.assertIn(b'requestFullscreen', js)
        code, css = self.get('/view.css', {})
        self.assertEqual(code, 200)
        for part in (b'.pic-btn', b'.transport', b'--pic-w', b'data-theater', b'.setup'):
            self.assertIn(part, css)
        for part in (b'id="theater"', b'id="transport"', b'id="battleDlg"', b'id="ctwDlg"', b'api/control',
                     b'api/battle-options'):
            self.assertIn(part, js)
        code, _ = self.get('/events', {'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(code, 403)
        code, _ = self.get('/nothing')
        self.assertEqual(code, 404)

    def test_old_page_addresses(self):
        # a tab from before the token went asks for stream.mjpg&r=N: served as the stream, not a 404
        code, _ = self.get('/stream.mjpg&r=3')
        self.assertEqual(code, 503)                     # no game, same as /stream.mjpg
        self.assertIn('page', self.v.snapshot())         # the page reloads itself when this changes

    def test_url_has_no_token(self):
        self.assertEqual(self.v.url, 'http://127.0.0.1:%d/' % self.v.port)


if __name__ == '__main__':
    unittest.main()
