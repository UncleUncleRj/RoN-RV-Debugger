"""The loopback viewer: the live picture, the agent's actions and the game's output in a browser tab.

Served by the daemon on 127.0.0.1 only (user decision 2026-11-29: this PC only). Guarded against other
web pages in the same browser: the Host header must name this server (DNS rebinding), an Origin must be
this server's and cross-site fetches are refused (no token: the user's choice, 2026-11-30; the address stays
`rondbg view` puts in the URL. The page itself (viewer/) is static; it acts only through the POST routes: a screenshot, a message for the
agent (Talk to Agent), the End game / Restart game / Start a New Game buttons (a battle from the setup window, or a
Conquer the World campaign) and the play controls on the picture (pause and speed, solo matches only).
notes/headless-play.md section 4.
"""
import hmac
import json
import queue
import secrets
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PAGE_DIR = Path(__file__).resolve().parent / 'viewer'
STATIC = {'/': ('index.html', 'text/html; charset=utf-8'), '/index.html': ('index.html', 'text/html; charset=utf-8'),
          '/view.js': ('view.js', 'text/javascript; charset=utf-8'), '/view.css': ('view.css', 'text/css; charset=utf-8')}
API = ('/stream.mjpg', '/audio.pcm', '/frame.jpg', '/events', '/api/screenshot', '/api/say', '/api/end', '/api/restart', '/api/ctw',
       '/api/ctw-nations', '/api/battle-options', '/api/battle', '/api/control')
POSTS = ('/api/screenshot', '/api/say', '/api/end', '/api/restart', '/api/ctw', '/api/playmode', '/api/battle',
         '/api/control')
MAX_BODY = 8192
DRAIN_MAX = 1 << 20     # a too-large body up to this size is read before the 413, so the client sees the answer


def page_version():
    """Changes when the page's files change: an open tab reloads itself when it sees a new one."""
    parts = []
    for name in ('index.html', 'view.js', 'view.css'):
        try:
            st = (PAGE_DIR / name).stat()
            parts.append('%d.%d' % (st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append('-')
    return '/'.join(parts)
BOUNDARY = 'frame'
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def guard(headers, port):
    """(ok, reason) for one request. headers: a dict-like with .get. No token (the user's choice, 2026-11-30):
    the Host, Origin and Sec-Fetch-Site checks keep web pages from driving the game through the browser."""
    hosts = {'127.0.0.1:%d' % port, 'localhost:%d' % port}
    host = (headers.get('Host') or '').lower()
    if host not in hosts:
        return False, 'wrong Host header'
    origin = headers.get('Origin')
    if origin and origin.lower() not in {'http://' + h for h in hosts}:
        return False, 'request from another origin'
    site = (headers.get('Sec-Fetch-Site') or '').lower()
    if site and site not in ('same-origin', 'none'):
        return False, 'cross-site request'
    return True, ''


def mjpeg_part(data):
    return (b'--' + BOUNDARY.encode() + b'\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
            str(len(data)).encode() + b'\r\n\r\n' + data + b'\r\n')


def audio_part(sample_rate, channels, data):
    """16-byte little-endian header ('RPKT', rate u32, channels u16, flags u16, byte_len u32) + s16le PCM."""
    return struct.pack('<4sIHHI', b'RPKT', int(sample_rate or 48000), int(channels or 2), 0, len(data)) + data


def sse(event, data):
    return ('event: %s\ndata: %s\n\n' % (event, json.dumps(data, default=str, separators=(',', ':')))).encode()


def frames(get_reader, stop, wait=1.0):
    """JPEG frames for a stream: follows the current game (a new reader when it changes) and ends when no
    game is left. get_reader() -> FrameReader or None; stop() -> True to end."""
    last = None
    reader = None
    idle = 0.0
    while not stop():
        r = get_reader()
        if r is None:
            return
        if r is not reader:
            reader, last = r, None
        try:
            f = reader.latest(wait, after=last)
        except ValueError:          # the game ended mid-read and its shared memory was closed: follow on
            reader = None
            time.sleep(0.1)
            continue
        if f is None:
            idle += wait
            continue
        idle = 0.0
        last = f.seq
        yield f


def audio_chunks(get_reader, stop, wait=0.5):
    """Stereo PCM chunks (or empty heartbeat chunks while quiet) for /audio.pcm; follows game restarts."""
    last = None
    reader = None
    while not stop():
        r = get_reader()
        if r is None:
            return
        if r is not reader:
            reader, last = r, None
        try:
            c = r.next_chunk(after=last, timeout_s=wait)
        except ValueError:
            reader = None
            time.sleep(0.1)
            continue
        if c is None:
            yield (48000, 2, b'')   # heartbeat so a closed or muted tab breaks the socket promptly
            continue
        last = c.end_pos
        yield (c.sample_rate, c.channels, c.data)


class ViewerServer:
    def __init__(self, daemon, port=5185, tries=10):
        self.daemon = daemon
        self.started = time.time()          # a tab left open from the last daemon reconnects soon after (op_view)
        self.httpd = None
        self.port = None
        self._stop = threading.Event()
        for p in range(port, port + tries):
            try:
                self.httpd = _Server(('127.0.0.1', p), _Handler)
                self.port = p
                break
            except OSError:
                continue
        if not self.httpd:
            raise RuntimeError('no free port for the viewer in %d..%d' % (port, port + tries - 1))
        self.httpd.viewer = self

    @property
    def url(self):
        return 'http://127.0.0.1:%d/' % self.port

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, name='viewer-http', daemon=True).start()
        threading.Thread(target=self._status_loop, name='viewer-status', daemon=True).start()
        return self

    def stop(self):
        self._stop.set()
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass

    def stopping(self):
        return self._stop.is_set()

    def snapshot(self):
        d = self.daemon
        g = None
        try:
            if d.game and d.game.rpc and d.game.alive():
                g = d.game.status()
        except Exception:
            g = None
        cap = None
        try:
            cap = d.capture_status() if g else None
        except Exception:
            cap = None
        if cap and g and isinstance(g.get('frame'), int) and cap.get('game_frame') is not None:
            cap['lag'] = g['frame'] - cap['game_frame']     # how far the picture is behind the game
        players = None
        online = bool(getattr(d, 'online', False))
        try:
            if g and g.get('playing'):
                # multiplayer (or an online run): only what the game shows every player, our own seat whole
                players = d.players(d.game, shared=bool(g.get('mp') or online))
        except Exception:
            players = None
        aud = None
        try:
            aud = d.audio_status() if g and hasattr(d, 'audio_status') else None
        except Exception:
            aud = None
        return {'game': g, 'capture': cap, 'audio': aud, 'players': players,
                'streams': d.streams, 'audio_streams': getattr(d, 'audio_streams', 0), 'url': self.url,
                't': round(time.time(), 3),
                'busy': getattr(d, 'busy', None),
                'can_restart': bool(getattr(d, 'last_start', None)) and not online, 'online': online,
                'play_mode': getattr(d, 'play_mode', 'wire'),
                'page': page_version(),
                'unread': len(d.inbox.unread()) if getattr(d, 'inbox', None) else 0}

    def _status_loop(self):
        while not self._stop.wait(1.0):
            if self.daemon.hub.clients():
                self.daemon.hub.publish({'type': 'status', **self.snapshot()})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class _Handler(BaseHTTPRequestHandler):
    server_version = 'rondbg'
    sys_version = ''

    def log_message(self, fmt, *args):     # quiet: the daemon has no console
        pass

    def _check(self, api):
        v = self.server.viewer
        u = urlsplit(self.path)
        ok, why = guard(self.headers, v.port)
        if not ok:
            self._send(403, 'text/plain; charset=utf-8', ('refused: %s\n' % why).encode())
        return u.path if ok else None

    def _head(self, code, ctype, length=None, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', CSP)
        if length is not None:
            self.send_header('Content-Length', str(length))
        for k, val in (extra or {}).items():
            self.send_header(k, val)
        self.end_headers()

    def _send(self, code, ctype, body):
        self._head(code, ctype, len(body))
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, 'application/json; charset=utf-8', json.dumps(obj, default=str).encode())

    def do_GET(self):
        # a page from before the token went (2026-11-30) asks for "stream.mjpg&r=N": the part after '&' is
        # its cache-buster, so the tab still open from then keeps working
        path = urlsplit(self.path).path.split('&', 1)[0]
        if path in STATIC:
            if self._check(api=False) is None:
                return
            name, ctype = STATIC[path]
            try:
                body = (PAGE_DIR / name).read_bytes()
            except OSError:
                return self._send(404, 'text/plain', b'the viewer page is missing\n')
            return self._send(200, ctype, body)
        if path not in API:
            return self._send(404, 'text/plain', b'not found\n')
        if self._check(api=True) is None:
            return
        if path == '/stream.mjpg':
            return self._stream()
        if path == '/audio.pcm':
            return self._audio()
        if path == '/frame.jpg':
            return self._frame()
        if path == '/events':
            return self._events()
        if path == '/api/ctw-nations':
            try:
                return self._json(200, {'nations': self.server.viewer.daemon.op_ctw_nations()['nations']})
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path == '/api/battle-options':
            try:
                r = self.server.viewer.daemon.op_battle_options()
                return self._json(200, {k: v for k, v in r.items() if k != 'lines'})
            except Exception as e:
                return self._json(200, {'error': str(e)})
        self._send(405, 'text/plain', b'POST only\n')

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        # read the body before any answer: answering a refused request at once made Windows reset the
        # connection while the client was still writing, so the client saw a connection error instead of the
        # 404, 403 or 413 (test_refusals failed about one run in three)
        body = b''
        if 0 < n <= DRAIN_MAX:
            try:
                body = self.rfile.read(n)
            except OSError:
                return
        if path not in POSTS:
            return self._send(404, 'text/plain', b'not found\n')
        if self._check(api=True) is None:
            return
        d = self.server.viewer.daemon
        if n < 0 or n > MAX_BODY:
            return self._json(413, {'error': 'request too large'})
        if path == '/api/screenshot':
            try:
                d.source = 'viewer'
                r = d.op_screenshot(name='viewer', user=True)     # the user's own: Pictures/rondbg
                return self._json(200, {k: r[k] for k in ('path', 'width', 'height', 'game_frame')})
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path == '/api/say':
            try:
                text = (json.loads(body.decode('utf-8') or '{}') or {}).get('text')
            except (ValueError, AttributeError):
                return self._json(400, {'error': 'the message must be JSON {"text": ...}'})
            rep = d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': text}})
            return self._json(200, rep.get('data') if rep.get('ok') else {'error': rep.get('error')})
        if path == '/api/control':
            try:
                action = (json.loads(body.decode('utf-8') or '{}') or {}).get('action')
            except (ValueError, AttributeError):
                return self._json(400, {'error': 'the request must be JSON {"action": ...}'})
            try:
                return self._json(200, d.viewer_control(action))
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path == '/api/playmode':
            try:
                mode = (json.loads(body.decode('utf-8') or '{}') or {}).get('mode')
            except (ValueError, AttributeError):
                return self._json(400, {'error': 'the request must be JSON {"mode": "wire" | "lmh"}'})
            try:
                return self._json(200, d.set_play_mode(mode))
            except Exception as e:
                return self._json(200, {'error': str(e)})
        try:
            nation = setup = None
            if path in ('/api/ctw', '/api/battle') and body:
                try:
                    req = json.loads(body.decode('utf-8') or '{}') or {}
                    nation, setup = req.get('nation'), req.get('setup')
                except (ValueError, AttributeError):
                    return self._json(400, {'error': 'the request must be JSON {"nation": ...} or {"setup": ...}'})
            return self._json(200, d.viewer_button(path.rsplit('/', 1)[1], nation=nation, setup=setup))
        except Exception as e:
            return self._json(200, {'error': str(e)})

    def _frame(self):
        d = self.server.viewer.daemon
        try:
            r = d.op_frame()
        except Exception as e:
            return self._send(503, 'text/plain; charset=utf-8', ('%s\n' % e).encode())
        import base64
        self._send(200, 'image/jpeg', base64.b64decode(r['jpeg_b64']))

    def _stream(self):
        v = self.server.viewer
        d = v.daemon
        if d.frames(need=False) is None:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'multipart/x-mixed-replace; boundary=' + BOUNDARY)
        d.stream_open()
        try:
            for f in frames(lambda: d.frames(need=False), v.stopping):
                self.wfile.write(mjpeg_part(f.data))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            d.stream_close()

    def _audio(self):
        v = self.server.viewer
        d = v.daemon
        get_audio = getattr(d, 'audio', None)
        if not get_audio or get_audio(need=False) is None:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'application/octet-stream')
        d.audio_open()
        try:
            for rate, ch, data in audio_chunks(lambda: get_audio(need=False), v.stopping):
                self.wfile.write(audio_part(rate, ch, data))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            d.audio_close()

    def _events(self):
        v = self.server.viewer
        hub = v.daemon.hub
        self._head(200, 'text/event-stream; charset=utf-8')
        q = hub.subscribe()
        try:
            self.wfile.write(b'retry: 2000\n\n')
            self.wfile.write(sse('status', v.snapshot()))
            self.wfile.flush()
            while not v.stopping():
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                    continue
                kind = ev.get('type', 'log')
                if kind not in ('status', 'action', 'log', 'popup', 'message-read', 'message-answered'):
                    kind = 'log'
                    ev = {'src': '!', 'text': '%s: %s' % (ev.get('type'), ev.get('text') or ev.get('reason') or ''),
                          'frame': ev.get('frame'), 't': ev.get('t')}
                self.wfile.write(sse(kind, {k: val for k, val in ev.items() if k != 'type'}))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            hub.unsubscribe(q)
