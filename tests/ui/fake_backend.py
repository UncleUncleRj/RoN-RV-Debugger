"""Fake RoN-RV-Debugger host and engine, for building and checking the window's UI without the game.

It stands in for the C# host (the /host/* routes and their guard, and the terminal WebSocket /host/term)
and for the engine behind the host's proxy (/api/*, /stream.mjpg, /audio.pcm and /events, in the shapes
rondbg's viewer serves them, plus the talk-state and agent events).

Every load of / or /index.html starts a fresh canned world. ?scenario= on the page's URL picks it:
first-run, setup-problems, ready, playing, standing (playing, with standing orders), online, agent-waiting, engine-failed, theater, first-agent,
first-guide, you-playing (the person plays a battle in the game's own window: the You card) or after-battle (an
automation match ended and the game quit: the after-battle report) (default ready);
?mode=window|browser sets the page's rvdbg-mode (default window). A cookie carries the world to the page's
later requests, so pages loaded one after another never share state.

    python -P -E tests\\ui\\fake_backend.py --port 5290 [--ui DIR]

Standard library only. The picture is a generated test card (a DC-only baseline JPEG: every 8x8 block is
one flat colour, so no DCT is needed), the sound is silence, and the terminal shows a fake Claude Code
banner and echoes what is typed. GET /__fake/calls lists the POST and PUT requests the page has sent.

This file is the entry: the HTTP handler (static files, the guard, the event streams, the picture and sound
streams, the terminal) and main. The canned parts are in the fake/ package beside it:
    fake/machine.py        the fake PC: folders, Claude Code, mark keys, the setup's game check, the terminal's text
    fake/picture.py        the test card JPEG and the one-colour flag stand-ins
    fake/game_data.py      canned game data: nations, battle options, players, the after-battle report
    fake/world.py          one page's world: each scenario's canned state, its events and the worlds by cookie
    fake/websocket.py      a minimal WebSocket (RFC 6455, text frames) for the terminal
    fake/engine_routes.py  the engine's POST routes (/api/*)
    fake/host_routes.py    the host's PUT and POST routes (/host/*)
"""
import argparse
import base64
import hashlib
import json
import queue
import re
import secrets
import struct
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
UI_DIR = HERE.parent.parent / 'ui'

# the fake/ package sits next to this file; python -P leaves the script's folder off sys.path
sys.path.insert(0, str(HERE))
from fake.machine import MARK_KEY, SEVERE_KEY  # noqa: E402
from fake.picture import card_frame, flag_png  # noqa: E402
from fake.game_data import NATIONS, battle_options  # noqa: E402
from fake.world import STOP, WORLDS, WORLDS_LOCK, new_world  # noqa: E402
from fake.websocket import WebSocket  # noqa: E402
from fake.engine_routes import engine_post  # noqa: E402
from fake.host_routes import host_write  # noqa: E402

TOKEN = secrets.token_hex(16)            # the host's per-start cookie value

SCENARIOS = ('first-run', 'setup-problems', 'ready', 'playing', 'standing', 'online', 'agent-waiting', 'engine-failed',
             'theater', 'first-agent', 'first-guide', 'you-playing', 'after-battle', 'opened-by-hand')
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
         '.svg': 'image/svg+xml', '.ttf': 'font/ttf', '.woff2': 'font/woff2', '.png': 'image/png',
         '.ico': 'image/x-icon', '.json': 'application/json', '.txt': 'text/plain; charset=utf-8',
         '': 'text/plain; charset=utf-8'}


def sse(event, data):
    return ('event: %s\ndata: %s\n\n' % (event, json.dumps(data, separators=(',', ':')))).encode()


# ---- HTTP -------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = 'fake-rvdbg'
    sys_version = ''

    def log_message(self, fmt, *args):
        pass

    # plumbing
    def _head(self, code, ctype, length=None, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', CSP)
        if length is not None:
            self.send_header('Content-Length', str(length))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()

    def _send(self, code, ctype, body, extra=None):
        self._head(code, ctype, len(body), extra)
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, 'application/json; charset=utf-8', json.dumps(obj).encode())

    def _cookies(self):
        out = {}
        for part in (self.headers.get('Cookie') or '').split(';'):
            if '=' in part:
                k, v = part.strip().split('=', 1)
                out[k] = v
        return out

    def _guard(self, path, method):
        """The host's guard on its routes: loopback Host, the per-start cookie except on the index, same-origin writes."""
        host = self.headers.get('Host') or ''
        port = self.server.server_address[1]
        if host not in ('127.0.0.1:%d' % port, 'localhost:%d' % port):
            return 'bad host'
        if not (method == 'GET' and path in ('/', '/index.html')) and self._cookies().get('rvdbg_host') != TOKEN:
            return 'missing cookie'
        if method in ('POST', 'PUT'):
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + host:
                return 'cross-origin'
        return None

    def _world(self):
        with WORLDS_LOCK:
            return WORLDS.get(self._cookies().get('rvdbg_fake', ''))

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n > 0 else b''
        try:
            return json.loads(raw.decode('utf-8') or 'null')
        except ValueError:
            return None

    # routes
    def do_GET(self):
        u = urlsplit(self.path)
        path = u.path
        why = self._guard(path, 'GET')
        if why:
            return self._json(403, {'error': why})
        if path in ('/', '/index.html'):
            return self._index(parse_qs(u.query))
        if path == '/host/term' and (self.headers.get('Upgrade') or '').lower() == 'websocket':
            return self._term()
        w = self._world()
        if path.startswith(('/host/', '/api/', '/__fake/')) or path in ('/events', '/stream.mjpg', '/audio.pcm'):
            if w is None:
                return self._json(409, {'error': 'no fake world: load the page first'})
            return self._get_dynamic(w, path)
        return self._static(path)

    def do_PUT(self):
        return self._write('PUT')

    def do_POST(self):
        return self._write('POST')

    def _write(self, method):
        path = urlsplit(self.path).path
        body = self._body()
        why = self._guard(path, method)
        if why:
            return self._json(403, {'error': why})
        w = self._world()
        if w is None:
            return self._json(409, {'error': 'no fake world: load the page first'})
        with w.lock:
            w.calls.append({'method': method, 'path': path, 'body': body, 't': round(time.time() - w.t0, 3)})
        if path == '/__fake/debug':                    # the checks set the debug status (problems, recent, ...)
            with w.lock:
                if w.debug is not None and isinstance(body, dict):
                    w.debug.update(body)
                return self._json(200, dict(w.debug or {}))
        if path == '/__fake/setup':                    # the checks set the setup's state (game_running, ...)
            with w.lock:
                w.setup.update(body if isinstance(body, dict) else {})
            return self._json(200, {'ok': True})
        if path == '/__fake/revived':                  # the checks set the switch's state (installed, reason, ...)
            with w.lock:
                w.revived.update(body if isinstance(body, dict) else {})
            return self._json(200, dict(w.revived))
        if path == '/__fake/plan':                     # the checks set the standing orders of the status (or None)
            with w.lock:
                w.plan = (body or {}).get('plan')
            return self._json(200, {'ok': True})
        if path == '/__fake/action':                   # the checks push one action to the feed
            w.push_engine('action', body or {})
            return self._json(200, {'ok': True})
        if path == '/__fake/update':                   # the checks set where the app's update stands
            with w.lock:
                w.update = dict({'version': '1.4.0', 'url': 'https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/tag/v1.4.0',
                                 'state': 'downloading', 'progress': 0, 'error': None}, **(body or {}))
                evt = dict(w.update, type='update')
            w.push_host(evt)
            return self._json(200, evt)
        if path.startswith('/api/'):
            if w.engine['state'] != 'running':
                return self._json(503, {'error': 'engine not running'})
            with w.lock:
                code, obj = engine_post(w, path, body if isinstance(body, dict) else {})
        else:
            with w.lock:
                code, obj = host_write(w, method, path, body)
        if code == 204:
            return self._send(204, 'text/plain', b'')
        return self._json(code, obj)

    def _index(self, q):
        scenario = (q.get('scenario') or ['ready'])[0]
        if scenario not in SCENARIOS:
            return self._json(404, {'error': 'unknown scenario %r; known: %s' % (scenario, ', '.join(SCENARIOS))})
        mode = (q.get('mode') or ['window'])[0]
        if mode not in ('window', 'browser'):
            mode = 'window'
        try:
            html = (UI_DIR / 'index.html').read_text(encoding='utf-8')
        except OSError:
            return self._send(404, 'text/plain; charset=utf-8', b'ui/index.html is missing\n')
        html = re.sub(r'(<meta name="rvdbg-mode" content=")[^"]*(")', r'\g<1>%s\g<2>' % mode, html)
        sid = new_world(scenario, mode)
        cookies = [('Set-Cookie', 'rvdbg_host=%s; HttpOnly; SameSite=Strict; Path=/' % TOKEN),
                   ('Set-Cookie', 'rvdbg_fake=%s; HttpOnly; SameSite=Strict; Path=/' % sid)]
        self._send(200, 'text/html; charset=utf-8', html.encode('utf-8'), cookies)

    def _static(self, path):
        rel = path.lstrip('/')
        p = (UI_DIR / rel).resolve()
        if UI_DIR.resolve() not in p.parents or not p.is_file():
            return self._send(404, 'text/plain; charset=utf-8', b'not found\n')
        ctype = TYPES.get(p.suffix.lower(), 'application/octet-stream') if p.suffix else TYPES['']
        self._send(200, ctype, p.read_bytes())

    def _get_dynamic(self, w, path):
        if path == '/__fake/calls':
            with w.lock:
                return self._json(200, {'scenario': w.scenario, 'calls': list(w.calls),
                                        'streams': w.stream_opens, 'marked_key': w.marked_key,
                                        'marked_severe': w.marked_severe})
        if path == '/host/info':
            with w.lock:
                return self._json(200, {'version': '0.1.0', 'build': 'fake', 'mode': w.mode, 'markKey': MARK_KEY,
                                        'severeKey': SEVERE_KEY,
                                        'engine': dict(w.engine), 'setupDone': w.settings['setupDone'],
                                        'askModel': w.ask_model, 'update': w.update,
                                        'agent': dict(w.agent)})
        if path == '/host/settings':
            with w.lock:
                return self._json(200, dict(w.settings))
        if path == '/host/prefs':
            with w.lock:
                return self._json(200, dict(w.prefs))
        if path == '/host/setup':
            with w.lock:
                return self._json(200, json.loads(json.dumps(w.setup)))
        if path == '/host/agent':
            with w.lock:
                return self._json(200, dict(w.agent))
        if path == '/host/events':
            return self._host_events(w)
        if path.startswith('/host/'):
            return self._json(404, {'error': 'not found'})
        # the engine's routes, as the host proxies them
        if w.engine['state'] != 'running':
            return self._json(503, {'error': 'engine not running'})
        if path == '/events':
            return self._engine_events(w)
        if path == '/stream.mjpg':
            return self._mjpeg(w)
        if path == '/audio.pcm':
            return self._audio(w)
        if path == '/api/battle-options':
            return self._json(200, battle_options())
        if path == '/api/ctw-nations':
            return self._json(200, {'nations': NATIONS})
        if path == '/api/aftermatch':      # the engine's last after-battle report, {} before the first end
            return self._json(200, w.after or {})
        if path == '/api/flags':           # the engine's flags.py: a flag by nation index, one by name (a mod's new nation)
            return self._json(200, {'tribes': {'1': flag_png((60, 90, 200)), '13': flag_png((200, 40, 40))},
                                    'names': {'mongols': flag_png((240, 200, 40))}, 'source': 'setupwin.xml'})
        return self._json(404, {'error': 'not found'})

    # streams
    def _host_events(self, w):
        q = queue.Queue()
        with w.lock:
            w.host_subs.append(q)
            first = [{'type': 'engine', 'state': w.engine['state'], 'error': w.engine['error']},
                     dict(w.agent, type='agent')]
        self._head(200, 'text/event-stream; charset=utf-8')
        try:
            self.wfile.write(b'retry: 2000\n\n')
            for evt in first:
                self.wfile.write(('data: %s\n\n' % json.dumps(evt)).encode())
            idle = 0.0
            while not STOP.is_set():
                try:
                    evt = q.get(timeout=1.0)
                except queue.Empty:
                    idle += 1.0
                    if idle >= 15:
                        self.wfile.write(b': ping\n\n')
                        idle = 0.0
                    continue
                idle = 0.0
                self.wfile.write(('data: %s\n\n' % json.dumps(evt)).encode())
        except OSError:
            pass
        finally:
            with w.lock:
                if q in w.host_subs:
                    w.host_subs.remove(q)

    def _engine_events(self, w):
        q = queue.Queue()
        with w.lock:
            w.engine_subs.append(q)
            backlog = list(w.backlog)
            talk = w.talk_state()
            agent_event = w.agent_event
        self._head(200, 'text/event-stream; charset=utf-8')
        if agent_event:
            delay, kind, message = agent_event
            w.later(delay, lambda: w.push_engine('agent', {'type': 'agent', 'kind': kind, 'message': message,
                                                           't': round(time.time(), 3)}))
        try:
            self.wfile.write(b'retry: 2000\n\n')
            self.wfile.write(sse('status', w.snapshot()))
            for event, data in backlog:
                self.wfile.write(sse(event, data))
            self.wfile.write(sse('talk-state', {'type': 'talk-state', 'messages': talk}))
            last = time.time()
            while not STOP.is_set():
                try:
                    event, data = q.get(timeout=0.25)
                    self.wfile.write(sse(event, data))
                except queue.Empty:
                    pass
                if time.time() - last >= 1.0:
                    self.wfile.write(sse('status', w.snapshot()))
                    last = time.time()
        except OSError:
            pass
        finally:
            with w.lock:
                if q in w.engine_subs:
                    w.engine_subs.remove(q)

    def _mjpeg(self, w):
        with w.lock:
            w.stream_opens += 1
        if not w.game:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'multipart/x-mixed-replace; boundary=frame')
        i = 0
        try:
            while not STOP.is_set() and w.game:
                data = card_frame(i)
                self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
                                 str(len(data)).encode() + b'\r\n\r\n' + data + b'\r\n')
                i += 1
                time.sleep(0.125)
        except OSError:
            pass

    def _audio(self, w):
        if not w.game:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'application/octet-stream')
        quiet = b'\0' * (4800 * 4)                    # 0.1 s of 48 kHz stereo s16le silence
        packet = struct.pack('<4sIHHI', b'RPKT', 48000, 2, 0, len(quiet)) + quiet
        try:
            while not STOP.is_set() and w.game:
                self.wfile.write(packet)
                time.sleep(0.1)
        except OSError:
            pass

    def _term(self):
        w = self._world()
        if w is None:
            return self._json(409, {'error': 'no fake world'})
        key = self.headers.get('Sec-WebSocket-Key') or ''
        accept = base64.b64encode(hashlib.sha1((key + WebSocket.GUID).encode()).digest()).decode()
        self.wfile.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                          'Sec-WebSocket-Accept: %s\r\n\r\n' % accept).encode())
        self.wfile.flush()
        self.close_connection = True
        ws = WebSocket(self.connection)
        with w.lock:
            ws.send_text(json.dumps({'type': 'hello', 'state': w.agent}))
            if w.scroll:
                ws.send_text(json.dumps({'type': 'output', 'data': w.scroll}))
            w.term_subs.append(ws)
        try:
            while not STOP.is_set():
                text = ws.recv()
                if text is None:
                    break
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                with w.lock:
                    if msg.get('type') == 'input':
                        w.term_input(str(msg.get('data') or ''))
                    elif msg.get('type') == 'resize':
                        w.calls.append({'method': 'WS', 'path': '/host/term', 'body': msg,
                                        't': round(time.time() - w.t0, 3)})
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            with w.lock:
                if ws in w.term_subs:
                    w.term_subs.remove(ws)


def main():
    global UI_DIR
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--port', type=int, default=5290)
    ap.add_argument('--ui', default=str(UI_DIR), help='the UI folder to serve (default: the repository\'s ui)')
    a = ap.parse_args()
    UI_DIR = Path(a.ui).resolve()
    # a page opens its streams, events and API calls at once: Windows refuses connections past the listen
    # queue (socketserver's default is 5), which showed as ERR_CONNECTION_REFUSED in the checks
    ThreadingHTTPServer.request_queue_size = 128
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    srv.daemon_threads = True
    print('fake backend on http://127.0.0.1:%d/?scenario=<%s>' % (a.port, '|'.join(SCENARIOS)), flush=True)
    try:
        srv.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        STOP.set()
        srv.server_close()


if __name__ == '__main__':
    main()
