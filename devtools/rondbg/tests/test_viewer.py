import http.client
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import appmode  # noqa: E402
import viewer  # noqa: E402
from actions import ActionLog, Hub  # noqa: E402
from daemon import Daemon  # noqa: E402
from viewer import ViewerServer, audio_chunks, audio_part, frames, guard, mjpeg_part, sse  # noqa: E402

F = namedtuple('F', 'seq data')
A = namedtuple('A', 'end_pos sample_rate channels data')
SECRET = '0123456789abcdef' * 2         # RVDBG_HTTP_SECRET as the host makes it: 32 hex characters


def open_events(port, headers):
    """GET /events -> (status, the first line of the body)."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.request('GET', '/events', headers=headers)
        r = conn.getresponse()
        return r.status, r.readline().decode('utf-8').rstrip('\n')
    finally:
        conn.close()


def read_events(port, until, within=5.0):
    """One /events connection's events, [(event, data)], up to the first `until` event or `within` seconds."""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=within)
    out, name, end = [], None, time.time() + within
    try:
        conn.request('GET', '/events')
        r = conn.getresponse()
        while time.time() < end:
            line = r.readline().decode('utf-8')
            if not line:
                break
            line = line.rstrip('\n')
            if line.startswith('event: '):
                name = line[len('event: '):]
            elif line.startswith('data: '):
                out.append((name, json.loads(line[len('data: '):])))
                if name == until:
                    break
    finally:
        conn.close()
    return out


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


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

    def test_guard_secret(self):
        h = {'Host': '127.0.0.1:5185', 'X-Rvdbg-Secret': SECRET}
        self.assertTrue(guard(h, 5185, secret=SECRET)[0])
        # the host's proxy passes the page's own Origin, Sec-Fetch-Site and Host on
        proxied = dict(h, Host='127.0.0.1:5280', Origin='http://127.0.0.1:5280', **{'Sec-Fetch-Site': 'cross-site'})
        self.assertTrue(guard(proxied, 5185, secret=SECRET)[0])
        self.assertTrue(guard(dict(proxied, Host='localhost:5280'), 5185, secret=SECRET)[0])
        self.assertFalse(guard(dict(proxied, Host='evil.example:5280'), 5185, secret=SECRET)[0])
        self.assertFalse(guard({'Host': '127.0.0.1:5185'}, 5185, secret=SECRET)[0])
        self.assertFalse(guard(dict(h, **{'X-Rvdbg-Secret': SECRET.upper()}), 5185, secret=SECRET)[0])
        self.assertFalse(guard(dict(h, **{'X-Rvdbg-Secret': ''}), 5185, secret='')[0])   # none set: all refused

    def test_secret_only_in_app_mode(self):
        with mock.patch.dict(os.environ, {'RVDBG_HTTP_SECRET': SECRET}):
            self.assertIsNone(appmode.http_secret())            # outside app mode: the browser checks
            with mock.patch.object(appmode, 'APP', True):
                self.assertEqual(appmode.http_secret(), SECRET)
        with mock.patch.dict(os.environ), mock.patch.object(appmode, 'APP', True):
            os.environ.pop('RVDBG_HTTP_SECRET', None)
            self.assertEqual(appmode.http_secret(), '')         # app mode without one: every request refused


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
        self.sight = 'engine'

    def set_sight(self, mode):
        if mode not in ('insight', 'engine'):
            raise ValueError('sight must be one of insight, engine')
        self.sight = mode
        return {'sight': mode, 'name': {'insight': 'In sight', 'engine': 'Engine'}[mode]}

    def viewer_button(self, which, nation=None, setup=None, player='agent', recording=True, steam=True,
                      game_lines=True):
        self.pressed = (which, nation, setup)
        self.who = (player, recording)
        self.steam = steam
        self.game_lines = game_lines
        return {'started': which}

    def handle(self, req):
        self.handled = req
        if req['op'] == 'mark':
            return {'ok': True, 'data': {'mark': 'button', 'lines': ['marked (Mark now)']}}
        if req['op'] == 'window':
            return {'ok': False, 'error': 'the game has no visible window'}
        return {'ok': False, 'error': 'unknown op'}

    def revived_status(self, st=None, mods_info=None):
        return {'installed': True, 'available': True, 'on': True, 'pending': False}

    def set_revived(self, on, action, goodbye=None):
        if action not in ('write', 'restart'):
            raise ValueError('action must be write or restart')
        self.revived = (on, action, goodbye)
        return {'on': on, 'changed': True, 'action': action}

    def play_locked(self):
        return getattr(self, 'locked', False)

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

    def test_refusals(self):
        code, body = self.get('/frame.jpg')
        self.assertEqual(code, 503)                     # no game
        code, _ = self.get('/stream.mjpg')
        self.assertEqual(code, 503)
        code, _ = self.get('/audio.pcm')
        self.assertEqual(code, 503)
        code, _ = self.get('/events', {'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(code, 403)
        code, _ = self.get('/nothing')
        self.assertEqual(code, 404)

    def test_standalone_serves_its_page(self):
        # standalone rondbg (no RVDBG_APP) serves its own viewer page from viewer\
        for path, ctype in (('/', 'text/html'), ('/index.html', 'text/html'), ('/view.js', 'text/javascript'),
                            ('/view.css', 'text/css'), ('/demo', 'text/html')):
            with self.subTest(path=path):
                req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path))
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual((r.status, r.headers.get_content_type()), (200, ctype))
                    self.assertTrue(r.read())
        code, _ = self.get('/', {'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(code, 403)                     # the page has the API's guard

    def test_old_page_routes_answer_404(self):
        # app mode: the RoN-RV-Debugger window serves the page, so the old page's addresses answer a 404
        for path in ('/', '/index.html', '/view.js', '/view.css', '/demo', '/markup.js', '/viewer-core/state.js'):
            with self.subTest(path=path), mock.patch.object(appmode, 'APP', True):
                req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path))
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=5).close()
                with cm.exception as e:
                    self.assertEqual((e.code, e.headers.get_content_type()), (404, 'application/json'))
                    self.assertEqual(json.loads(e.read()), {'error': 'the RoN-RV-Debugger window serves the page'})

    def test_standalone_serves_its_modules(self):
        # the page's own modules beside view.js and every module of the viewer core, each as JavaScript
        paths = [p for p, (name, _) in viewer.STATIC.items() if name.endswith('.js') and name != 'view.js']
        self.assertEqual(len(paths), 12)
        core = sorted(viewer.CORE_DIR.glob('*.js'))
        self.assertTrue(core, 'no viewer core beside this engine')
        paths += ['/viewer-core/' + f.name for f in core]
        for path in paths:
            with self.subTest(path=path):
                req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path))
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual((r.status, r.headers.get_content_type()), (200, 'text/javascript'))
                    self.assertTrue(r.read())

    def test_view_css_parts(self):
        # view.css only @imports its parts, in VIEW_CSS's order; standalone serves each part as CSS, and app mode
        # answers each with the old page's 404
        hub = (viewer.PAGE_DIR / 'view.css').read_text(encoding='utf-8')
        self.assertEqual(tuple(re.findall(r'@import url\("([^"]+)"\);', hub)), viewer.VIEW_CSS)
        for name in viewer.VIEW_CSS:
            path = '/' + name
            with self.subTest(path=path):
                req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path))
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual((r.status, r.headers.get_content_type()), (200, 'text/css'))
                    self.assertTrue(r.read())
                with mock.patch.object(appmode, 'APP', True):
                    with self.assertRaises(urllib.error.HTTPError) as cm:
                        urllib.request.urlopen(req, timeout=5).close()
                    with cm.exception as e:
                        self.assertEqual((e.code, e.headers.get_content_type()), (404, 'application/json'))
                        self.assertEqual(json.loads(e.read()), {'error': 'the RoN-RV-Debugger window serves the page'})

    def test_core_modules_and_their_refusals(self):
        # the standalone page imports the viewer core as /viewer-core/<name>.js: plain names of files in CORE_DIR
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp).resolve()
            (core / 'x.js').write_bytes(b'export const x = 1;\n')
            (core / 'x.py').write_text('x = 1\n', encoding='utf-8')
            (core / 'sub').mkdir()
            (core / 'sub' / 'x.js').write_text('export const x = 2;\n', encoding='utf-8')
            with mock.patch.object(viewer, 'CORE_DIR', core):
                req = urllib.request.Request('http://127.0.0.1:%d/viewer-core/x.js' % self.v.port)
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual((r.status, r.headers.get_content_type()), (200, 'text/javascript'))
                    self.assertEqual(r.read(), b'export const x = 1;\n')
                for path in ('/viewer-core/missing.js', '/viewer-core/x.py', '/viewer-core/..%2Fviewer.py',
                             '/viewer-core/sub/x.js'):
                    with self.subTest(path=path):
                        code, body = self.get(path)
                        self.assertEqual((code, body), (404, b'not found\n'))
                code, _ = self.get('/viewer-core/x.js', {'Sec-Fetch-Site': 'cross-site'})
                self.assertEqual(code, 403)                 # the core has the page's guard

    def test_old_page_addresses(self):
        # an older page still asks for stream.mjpg&r=N: served as the stream, not a 404
        code, _ = self.get('/stream.mjpg&r=3')
        self.assertEqual(code, 503)                     # no game, same as /stream.mjpg
        self.assertIn('page', self.v.snapshot())         # the page reloads itself when this changes

    def test_url_has_no_token(self):
        self.assertEqual(self.v.url, 'http://127.0.0.1:%d/' % self.v.port)

    def post(self, path, obj):
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.v.port, path), data=json.dumps(obj).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_plan_route_and_status(self):
        asked = []
        d = self.v.daemon
        self.assertIsNone(self.v.snapshot()['plan'])
        d.plan_status = lambda: {'rules': 8, 'orders': 3, 'held': False, 'by_person': False, 'barred': ''}
        d.handle = lambda req: asked.append(req) or {'ok': True, 'data': {'plan': d.plan_status()}}
        self.assertEqual(self.v.snapshot()['plan']['rules'], 8)
        code, body = self.post('/api/plan', {'hold': True})
        self.assertEqual((code, body['plan']['orders']), (200, 3))
        self.assertEqual(asked, [{'op': 'plan_hold', 'args': {'_source': 'viewer', 'hold': True}}])
        d.handle = lambda req: {'ok': False, 'error': 'there are no standing orders'}
        self.assertEqual(self.post('/api/plan', {'hold': False})[1], {'error': 'there are no standing orders'})
        self.assertEqual(self.post('/api/plan', {'hold': 'yes'})[0], 400)

    def test_quick_route(self):
        code, body = self.post('/api/quick', {})
        self.assertEqual((code, body), (200, {'started': 'quick'}))
        self.assertEqual(self.v.daemon.pressed, ('quick', None, None))

    def test_status_has_player_fields(self):
        snap = self.v.snapshot()
        self.assertEqual((snap['player'], snap['recording'], snap['play_locked'], snap['you']),
                         ('agent', True, False, None))
        d = self.v.daemon
        d.player, d.recording, d.locked = 'you', False, True

        class Rec:
            def card(self):
                return {'recording': False, 'lines': 3, 'warnings': 1, 'shots': 1, 'last': 'error', 'ended': None,
                        'run': 'r'}
        d.recorder = Rec()
        snap = self.v.snapshot()
        self.assertEqual((snap['player'], snap['recording'], snap['play_locked']), ('you', False, True))
        self.assertEqual(snap['you']['lines'], 3)

    def test_menu_route(self):
        code, body = self.post('/api/menu', {'player': 'you'})
        self.assertEqual((code, body), (200, {'started': 'menu'}))
        self.assertEqual(self.v.daemon.pressed, ('menu', None, None))
        self.assertEqual(self.v.daemon.who, ('you', True))
        self.post('/api/menu', {})
        self.assertEqual(self.v.daemon.who, ('agent', True))
        self.post('/api/menu', {'player': 'you', 'recording': False})
        self.assertEqual(self.v.daemon.who, ('you', False))

    def test_mark_and_front_routes(self):
        code, body = self.post('/api/mark', {})
        self.assertEqual((code, body), (200, {'mark': 'button', 'lines': ['marked (Mark now)']}))
        self.assertEqual(self.v.daemon.handled, {'op': 'mark', 'args': {'_source': 'viewer'}})
        self.post('/api/mark', {'severe': True})            # Severe mark (the You card, the debug status)
        self.assertEqual(self.v.daemon.handled, {'op': 'mark', 'args': {'severe': True, '_source': 'viewer'}})
        code, body = self.post('/api/front', {})
        self.assertEqual((code, body), (200, {'error': 'the game has no visible window'}))
        self.assertEqual(self.v.daemon.handled, {'op': 'window', 'args': {'action': 'front', '_source': 'viewer'}})

    def test_battle_passes_player_and_recording(self):
        code, body = self.post('/api/battle', {'setup': {'players': [{}]}, 'player': 'you', 'recording': False})
        self.assertEqual((code, body), (200, {'started': 'battle'}))
        self.assertEqual(self.v.daemon.pressed, ('battle', None, {'players': [{}]}))
        self.assertEqual(self.v.daemon.who, ('you', False))
        self.post('/api/quick', {'player': 'you'})
        self.assertEqual(self.v.daemon.who, ('you', True))
        self.post('/api/ctw', {'nation': 'Greeks', 'player': 'you'})
        self.assertEqual(self.v.daemon.pressed, ('ctw', None, None))          # the person chooses at the screen
        self.post('/api/ctw', {'nation': 'Greeks'})
        self.assertEqual((self.v.daemon.pressed, self.v.daemon.who), (('ctw', 'Greeks', None), ('agent', True)))

    def test_starts_pass_steam(self):
        for path in ('/api/battle', '/api/quick', '/api/ctw', '/api/menu'):
            self.post(path, {'setup': {'players': [{}]}, 'steam': False})
            self.assertIs(self.v.daemon.steam, False, path)
            self.post(path, {'setup': {'players': [{}]}})
            self.assertIs(self.v.daemon.steam, True, path)          # Steam on unless the window says off
        self.v.daemon.pressed = None
        code, _body = self.post('/api/menu', {'steam': 'no'})
        self.assertEqual(code, 400)
        self.assertIsNone(self.v.daemon.pressed)

    def test_starts_pass_game_lines(self):
        for path in ('/api/battle', '/api/quick', '/api/ctw', '/api/menu'):
            self.post(path, {'setup': {'players': [{}]}, 'game_lines': False})
            self.assertIs(self.v.daemon.game_lines, False, path)
            self.post(path, {'setup': {'players': [{}]}})
            self.assertIs(self.v.daemon.game_lines, True, path)     # on unless the window says off
        self.v.daemon.pressed = None
        code, _body = self.post('/api/menu', {'game_lines': 'no'})
        self.assertEqual(code, 400)
        self.assertIsNone(self.v.daemon.pressed)

    def test_bad_player_400(self):
        self.v.daemon.pressed = None
        for path in ('/api/battle', '/api/quick', '/api/ctw', '/api/menu'):
            code, _body = self.post(path, {'player': 'robot'})
            self.assertEqual(code, 400, path)
        code, _body = self.post('/api/menu', {'player': 'you', 'recording': 'yes'})
        self.assertEqual(code, 400)
        self.assertIsNone(self.v.daemon.pressed)

    def test_revived_route(self):
        code, body = self.post('/api/revived', {'on': False, 'action': 'restart', 'goodbye': 'Bye!'})
        self.assertEqual((code, body), (200, {'on': False, 'changed': True, 'action': 'restart'}))
        self.assertEqual(self.v.daemon.revived, (False, 'restart', 'Bye!'))
        code, body = self.post('/api/revived', {'on': True, 'action': 'write'})
        self.assertEqual(self.v.daemon.revived, (True, 'write', None))
        for bad in ({'on': 'yes', 'action': 'write'}, {'action': 'write'}, {'on': True, 'action': 'later'},
                    {'on': True, 'action': 'write', 'goodbye': 5}):
            with self.subTest(bad=bad):
                self.assertEqual(self.post('/api/revived', bad)[0], 400)
        self.assertEqual(self.v.daemon.revived, (True, 'write', None))
        req = urllib.request.Request('http://127.0.0.1:%d/api/revived' % self.v.port, data=b'not json',
                                     headers={'Content-Type': 'application/json'}, method='POST')
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5).close()
        with cm.exception as e:
            self.assertEqual(e.code, 400)

    def test_status_has_revived(self):
        self.assertEqual(self.v.snapshot()['revived']['on'], True)

    def test_knowledge_route(self):
        code, body = self.post('/api/knowledge', {'sight': 'insight'})
        self.assertEqual((code, body), (200, {'sight': 'insight', 'name': 'In sight'}))
        self.assertEqual(self.v.daemon.sight, 'insight')
        code, body = self.post('/api/knowledge', {'sight': 'blind'})
        self.assertEqual(code, 200)
        self.assertIn('error', body)
        self.assertEqual(self.v.daemon.sight, 'insight')


class PageVersionTest(unittest.TestCase):
    def test_page_version_app_mode_lists_the_old_three(self):
        # app mode (the engine in the payload): only index.html, view.js and view.css, so nothing outside the
        # engine's folder is read; standalone: also the page's 12 modules, every core module and view.css's parts
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp).resolve()
            for name in ('a.js', 'b.js'):
                (core / name).write_text('export {};\n', encoding='utf-8')
            with mock.patch.object(viewer, 'CORE_DIR', core):
                with mock.patch.object(appmode, 'APP', True):
                    self.assertEqual(len(viewer.page_version().split('/')), 3)
                with mock.patch.object(appmode, 'APP', False):
                    before = viewer.page_version()
                    self.assertEqual(len(before.split('/')), 3 + 12 + 2 + len(viewer.VIEW_CSS))
                    (core / 'b.js').write_text('export const b = 1;\n', encoding='utf-8')
                    self.assertNotEqual(viewer.page_version(), before)     # a core change reloads the tab


class AppModeHttpTest(unittest.TestCase):
    """In app mode the engine's HTTP server answers only the RoN-RV-Debugger host: RVDBG_HTTP_PORT names its
    port (0 picks a free one), and every request must carry the host's secret."""

    def start(self, port):
        env = {'RVDBG_HTTP_PORT': str(port), 'RVDBG_HTTP_SECRET': SECRET}
        with mock.patch.dict(os.environ, env), mock.patch.object(appmode, 'APP', True):
            v = viewer.from_env(FakeDaemon()).start()
        self.addCleanup(v.stop)
        return v

    def test_http_port_from_env(self):
        want = free_port()
        self.assertEqual(self.start(want).port, want)
        self.assertNotEqual(self.start(0).port, 0)                  # 0: a free port, as bound

    def test_http_requires_secret_in_app_mode(self):
        v = self.start(0)
        host = {'Host': '127.0.0.1:%d' % v.port}
        self.assertEqual(open_events(v.port, host)[0], 403)
        self.assertEqual(open_events(v.port, dict(host, **{'X-Rvdbg-Secret': 'f' * 32}))[0], 403)
        # the host's proxy: the page's origin, a fetch the browser calls cross-site, perhaps the page's Host
        proxied = dict(host, **{'X-Rvdbg-Secret': SECRET, 'Origin': 'http://127.0.0.1:5280',
                                'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(open_events(v.port, proxied), (200, 'retry: 2000'))
        self.assertEqual(open_events(v.port, dict(proxied, Host='localhost:5280'))[0], 200)
        # a POST route too
        url = 'http://127.0.0.1:%d/api/end' % v.port
        for headers, code in (({}, 403), ({'X-Rvdbg-Secret': SECRET, 'Origin': 'http://127.0.0.1:5280'}, 200)):
            req = urllib.request.Request(url, data=b'', method='POST', headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    got = r.status
            except urllib.error.HTTPError as e:
                with e:
                    got = e.code
            self.assertEqual(got, code, headers)


class EngineEventsTest(unittest.TestCase):
    """What the window reads on /events besides the upstream events: the talk state and Claude Code's events."""

    def test_sse_agent_event(self):
        d = Daemon(sym=object(), types=object())
        v = ViewerServer(d, port=5320).start()
        self.addCleanup(v.stop)

        def hook():                     # once the window listens: an agent event is live only, never replayed
            end = time.time() + 5
            while not d.hub.clients() and time.time() < end:
                time.sleep(0.02)
            d.handle({'op': 'agent_event', 'args': {'_source': 'hook', 'kind': 'idle_prompt',
                                                     'message': 'Claude is waiting for your input'}})
        threading.Thread(target=hook, daemon=True).start()
        name, data = read_events(v.port, 'agent')[-1]
        self.assertEqual(name, 'agent')
        self.assertEqual({k: data.get(k) for k in ('type', 'kind', 'message')},
                         {'type': 'agent', 'kind': 'idle_prompt', 'message': 'Claude is waiting for your input'})

    def test_sse_talk_state_after_replay(self):
        d = Daemon(sym=object(), types=object())                    # the talk ops read no symbols
        v = ViewerServer(d, port=5310).start()
        self.addCleanup(v.stop)
        for text in ('Scout the east', 'Build a farm'):
            d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': text}})
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'end', 'text': 'Pressed End game'}})
        d.handle({'op': 'inbox'})                                    # the agent reads all three
        d.handle({'op': 'reply', 'args': {'text': 'Scouting', 'to': '1'}})      # reply --to 1
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'And a temple'}})
        events = read_events(v.port, 'talk-state')
        # the backlog (the says and the reply as actions, the reads), then the talk state, then live events
        self.assertEqual([name for name, _ in events],
                         ['status'] + ['action'] * 3 + ['message-read'] * 3 + ['action'] * 2 + ['talk-state'])
        self.assertEqual(events[-1][1], {'type': 'talk-state', 'messages': [
            {'n': 1, 'kind': 'say', 'state': 'answered'},
            {'n': 2, 'kind': 'say', 'state': 'read'},
            {'n': 3, 'kind': 'end', 'state': 'no-answer-needed'},
            {'n': 4, 'kind': 'say', 'state': 'unread'}]})


if __name__ == '__main__':
    unittest.main()
