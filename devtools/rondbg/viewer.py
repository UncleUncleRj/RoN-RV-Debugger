"""The loopback viewer: the live picture, the agent's actions and the game's output in a browser tab.

Served by the daemon on 127.0.0.1 only: the viewer is for this PC. Guarded against other web pages in the
same browser: the Host header must name this server (DNS rebinding), an Origin must be this server's and
cross-site fetches are refused. There is no access token, so the address `rondbg view` puts in the URL is all a
tab needs. The page acts only through the POST routes: a screenshot, a message for the agent (Talk to Agent), the
End game / Restart game / Start a New Game buttons (a battle from the setup window, or a Conquer the World
campaign) and the play controls on the picture (pause and speed, solo matches only).

Standalone (no RVDBG_APP) it serves its own page: viewer/ (STATIC, the demo at /demo) and the viewer core it
shares with the RoN-RV-Debugger window, ui/js/viewer-core (CORE_DIR, at /viewer-core/).

App mode: the RoN-RV-Debugger host's proxy is the only client. RVDBG_HTTP_PORT names the port (0 picks a free
one; the port file tells the host which), and every request must carry the host's secret as X-Rvdbg-Secret
(guard). /events adds the talk state after its replay and passes Claude Code's agent events on.
"""
import hmac
import json
import queue
import re
import secrets
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from rules import CAPTIONS

import appmode  # app mode

DEFAULT_PORT = 5185
PAGE_DIR = Path(__file__).resolve().parent / 'viewer'
# view.css @imports these parts, in this order; each is served like the rest of the page
VIEW_CSS = ('css/base.css', 'css/status-bar.css', 'css/layout.css', 'css/picture-controls.css',
            'css/overlay.css', 'css/feeds.css', 'css/talk.css', 'css/players.css', 'css/narrow.css',
            'css/windows.css', 'css/reduced-motion.css')
# app mode: the RoN-RV-Debugger window serves the page; the standalone page's addresses answer 404 with this
# error. Standalone rondbg (no RVDBG_APP) serves its own page from viewer\ (STATIC, page_file).
OLD_PAGE = ('/', '/index.html', '/view.js', '/view.css', '/demo',
            '/markup.js', '/layout.js', '/status.js', '/events.js', '/players.js', '/controls.js', '/windows.js',
            '/messages.js', '/demo.js', '/storage.js', '/demo-fakes.js', '/demo-open.js',
            *('/' + name for name in VIEW_CSS))
OLD_PAGE_ERROR = {'error': 'the RoN-RV-Debugger window serves the page'}
STATIC = {'/': ('index.html', 'text/html; charset=utf-8'), '/index.html': ('index.html', 'text/html; charset=utf-8'),
          '/view.js': ('view.js', 'text/javascript; charset=utf-8'), '/view.css': ('view.css', 'text/css; charset=utf-8'),
          '/demo': ('demo.html', 'text/html; charset=utf-8'),
          # the standalone page's own modules beside view.js
          '/markup.js': ('markup.js', 'text/javascript; charset=utf-8'),
          '/layout.js': ('layout.js', 'text/javascript; charset=utf-8'),
          '/status.js': ('status.js', 'text/javascript; charset=utf-8'),
          '/events.js': ('events.js', 'text/javascript; charset=utf-8'),
          '/players.js': ('players.js', 'text/javascript; charset=utf-8'),
          '/controls.js': ('controls.js', 'text/javascript; charset=utf-8'),
          '/windows.js': ('windows.js', 'text/javascript; charset=utf-8'),
          '/messages.js': ('messages.js', 'text/javascript; charset=utf-8'),
          '/demo.js': ('demo.js', 'text/javascript; charset=utf-8'),
          '/storage.js': ('storage.js', 'text/javascript; charset=utf-8'),
          '/demo-fakes.js': ('demo-fakes.js', 'text/javascript; charset=utf-8'),
          '/demo-open.js': ('demo-open.js', 'text/javascript; charset=utf-8'),
          **{'/' + name: (name, 'text/css; charset=utf-8') for name in VIEW_CSS}}
# The viewer core both viewer pages load (ES modules): <repo>/ui/js/viewer-core, which the standalone page imports
# as /viewer-core/<name>.js. Only a path: nothing here reads it in app mode, where the engine sits in the payload and
# this path points above it.
CORE_DIR = Path(__file__).resolve().parents[2] / 'ui' / 'js' / 'viewer-core'
CORE_PREFIX = '/viewer-core/'
CORE_NAME = re.compile(r'^[a-z][a-z0-9-]*\.js$')


def old_page(path):
    """True for an address of the standalone page (its files and the core's), which app mode answers with a 404."""
    return path in OLD_PAGE or path.startswith(CORE_PREFIX)


def page_file(path):
    """(file, content type) the standalone page serves at path, or None: a STATIC path, or a core module whose
    name is plain (no folder, no other extension) and which exists in CORE_DIR itself."""
    if path in STATIC:
        name, ctype = STATIC[path]
        return PAGE_DIR / name, ctype
    if path.startswith(CORE_PREFIX):
        name = path[len(CORE_PREFIX):]
        if CORE_NAME.fullmatch(name):
            file = CORE_DIR / name
            if file.resolve().parent == CORE_DIR.resolve() and file.is_file():
                return file, 'text/javascript; charset=utf-8'
    return None
API = ('/stream.mjpg', '/audio.pcm', '/frame.jpg', '/events', '/api/screenshot', '/api/say', '/api/end', '/api/restart', '/api/ctw',
       '/api/ctw-nations', '/api/battle-options', '/api/battle', '/api/quick', '/api/control', '/api/menu', '/api/mark',
       '/api/front', '/api/flags', '/api/aftermatch', '/api/plan')
POSTS = ('/api/screenshot', '/api/say', '/api/end', '/api/restart', '/api/ctw', '/api/playmode', '/api/knowledge',
         '/api/battle', '/api/quick', '/api/control', '/api/menu', '/api/mark', '/api/front', '/api/revived', '/api/plan')
STARTS = ('/api/ctw', '/api/battle', '/api/quick', '/api/menu')      # the starts that take who plays (You play)
PLAYERS = ('agent', 'you')
MAX_BODY = 8192
DRAIN_MAX = 1 << 20     # a too-large body up to this size is read before the 413, so the client sees the answer


def page_version():
    """Changes when the page's files change: an open tab reloads itself when it sees a new one.

    Outside app mode it also covers the standalone page's modules (sorted by name), the core's (sorted) and
    view.css's parts (VIEW_CSS, in import order); in app mode only the first three, so its value there stays the
    same and nothing outside the engine's folder is read."""
    files = [PAGE_DIR / name for name in ('index.html', 'view.js', 'view.css')]
    if not appmode.APP:
        files += [PAGE_DIR / name for name in sorted({name for name, _ in STATIC.values()
                                                      if name.endswith('.js') and name != 'view.js'})]
        files += sorted(CORE_DIR.glob('*.js'))
        files += [PAGE_DIR / name for name in VIEW_CSS]
    parts = []
    for path in files:
        try:
            st = path.stat()
            parts.append('%d.%d' % (st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append('-')
    return '/'.join(parts)
BOUNDARY = 'frame'
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
LOOPBACK_NAMES = ('127.0.0.1', 'localhost')
EVENTS = ('status', 'action', 'log', 'popup', 'message-read', 'message-answered',     # sent without 'type'
          'aftermatch')       # the after-battle report (aftermatch.py), once a match has ended
WHOLE_EVENTS = ('agent', 'talk-state')      # app mode: sent as the window's contract states them, 'type' too


def guard(headers, port, secret=None):
    """(ok, reason) for one request. headers: a dict-like with .get. There is no token:
    the Host, Origin and Sec-Fetch-Site checks keep web pages from driving the game through the browser.

    secret (app mode, appmode.http_secret()): the request must carry it as X-Rvdbg-Secret, and an empty one
    refuses everything. Only the RoN-RV-Debugger host knows it. Its proxy passes the page's own Origin,
    Sec-Fetch-Site and perhaps Host on, so with the secret the browser checks are skipped and the Host need
    only name this PC."""
    host = (headers.get('Host') or '').lower()
    if secret is not None:                                              # app mode
        given = (headers.get('X-Rvdbg-Secret') or '').encode('utf-8', 'replace')
        if not secret or not hmac.compare_digest(given, secret.encode('utf-8', 'replace')):
            return False, 'missing or wrong X-Rvdbg-Secret'
        if host.rpartition(':')[0] not in LOOPBACK_NAMES:
            return False, 'wrong Host header'
        return True, ''
    hosts = {'127.0.0.1:%d' % port, 'localhost:%d' % port}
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


def from_env(daemon):       # app mode
    """The daemon's viewer server, as the environment sets it up: RVDBG_HTTP_PORT (0 picks a free one; else
    DEFAULT_PORT and the next free ones) and, in app mode, the host's secret (RVDBG_HTTP_SECRET)."""
    return ViewerServer(daemon, port=appmode.http_port(DEFAULT_PORT), secret=appmode.http_secret())


class ViewerServer:
    def __init__(self, daemon, port=DEFAULT_PORT, tries=10, secret=None):
        self.daemon = daemon
        self.started = time.time()          # a tab left open from the last daemon reconnects soon after (op_view)
        self.secret = secret                # app mode: every request must carry it (guard)
        self.httpd = None
        self.port = None
        self._stop = threading.Event()
        for p in ([0] if port == 0 else range(port, port + tries)):     # app mode: 0 picks a free port
            try:
                self.httpd = _Server(('127.0.0.1', p), _Handler)
                break
            except OSError:
                continue
        if not self.httpd:
            raise RuntimeError('no free port for the viewer in %s' % (
                'any port' if port == 0 else '%d..%d' % (port, port + tries - 1)))
        self.port = self.httpd.server_address[1]        # app mode: the port bound, also when 0 was asked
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

    def flags(self):
        """The nation flags for the Players strip (flags.py): from the plugins the running game loaded, else from the
        game folder alone. {'tribes': {index: data URL}, 'names': {name: data URL}, 'source': file or None}."""
        import flags
        import mods
        from common import GAME
        d = self.daemon
        stems = []
        if d.game and d.game.rpc and d.game.alive():
            info = mods.describe(GAME, d.game.mod_paths())
            stems = [Path(p['file']).stem for p in info.get('plugins') or ()]
        return flags.cached(GAME, stems)

    def snapshot(self):
        d = self.daemon
        g = None
        link = self._link(d)
        try:
            if d.game and d.game.rpc and d.game.alive():
                if link:
                    # the game runs but does not answer: its last status, marked, so the window keeps End (which
                    # needs a game) and says why nothing moves; no call, it would fail at once
                    g = dict(getattr(self, '_last_game', None) or {'pid': d.game.pid}, link_dead=True)
                else:
                    g = d.game.status()
                    self._last_game = g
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
        kind = mods_info = None
        import gamekind  # app mode: the kind of game and the mods, for the toolbar (imported here: common
        import mods      # fixes the game folder when imported)
        from common import GAME
        try:
            quick = (getattr(d, 'last_start', None) or {}).get('quick')     # a Random Quick Match's roll
            kind = gamekind.describe(g, online=online, quick=quick) if g else None
        except Exception:
            kind = None
        try:
            mods_info = mods.describe(GAME, d.game.mod_paths()) if g else None
        except Exception:
            mods_info = None
        try:
            # the RoN: Revived switch (docs/revived-switch.md): the setting for the next start, and the running game's
            revived = d.revived_status(g, mods_info) if hasattr(d, 'revived_status') else None
        except Exception:
            revived = None
        try:
            # the multiplayer debug mode (docs/debug-sessions.md): the toolbar's badge
            debug_mode = d.debug_mode(g) if g and hasattr(d, 'debug_mode') else 'single'
        except Exception:
            debug_mode = 'single'
        try:
            # the toolbar's debug status (op_debug_status), with the mode as read above
            debug = d.debug_status(g) if hasattr(d, 'debug_status') else None
            if debug is not None:
                debug['mode'] = debug_mode
        except Exception:
            debug = None
        try:
            # app mode: the agent's Claude Code session, its model and tokens (agentuse.py), the agent pane's head
            agent_usage = d.agent_use.summary() if getattr(d, 'agent_use', None) else None
        except Exception:
            agent_usage = None
        try:
            # the standing orders' line above the feed (planops.py)
            plan = d.plan_status() if hasattr(d, 'plan_status') else None
        except Exception:
            plan = None
        return {'plan': plan, 'game': g, 'capture': cap, 'audio': aud, 'players': players, 'kind': kind, 'mods': mods_info, 'revived': revived, 'debug_mode': debug_mode, 'debug': debug,
                'streams': d.streams, 'audio_streams': getattr(d, 'audio_streams', 0), 'url': self.url,
                't': round(time.time(), 3),
                'link': link,                # the game runs but does not answer the engine (rpclink.py)
                'busy': getattr(d, 'busy', None),
                'can_restart': bool(getattr(d, 'last_start', None)) and not online, 'online': online,
                'play_mode': getattr(d, 'play_mode', 'hybrid'), 'sight': getattr(d, 'sight', 'engine'),
                # the line beside the switches: what the pair means (rules.CAPTIONS)
                'mode_caption': CAPTIONS.get((getattr(d, 'play_mode', 'hybrid'), getattr(d, 'sight', 'engine')), ''),
                # You play: who plays, the game's recording, the Main Menu start's Play lock, the You card
                'player': getattr(d, 'player', 'agent'), 'recording': bool(getattr(d, 'recording', True)),
                'play_locked': self._play_locked(d), 'you': self._you_card(d),
                'page': page_version(), 'agent_usage': agent_usage,
                'unread': len(d.inbox.unread()) if getattr(d, 'inbox', None) else 0}

    @staticmethod
    def _play_locked(d):
        try:
            return bool(d.play_locked()) if hasattr(d, 'play_locked') else False
        except Exception:
            return False

    @staticmethod
    def _you_card(d):
        # every start has a Recorder (docs/debug-sessions.md); the You card is for the person's own game only
        rec = getattr(d, 'recorder', None)
        if rec is None or getattr(d, 'player', 'agent') != 'you':
            return None
        try:
            return rec.card()
        except Exception:
            return None

    @staticmethod
    def _link(d):
        """None while the game answers the engine (or there is none), else {'dead': True, 'silent_s': seconds}."""
        try:
            return d.game.link_state() if d.game and hasattr(d.game, 'link_state') else None
        except Exception:
            return None

    def _status_loop(self):
        while not self._stop.wait(1.0):
            if self.daemon.hub.clients():
                self.daemon.hub.publish({'type': 'status', **self.snapshot()})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class _Handler(BaseHTTPRequestHandler):
    server_version = 'rvdbg'        # app mode
    sys_version = ''

    def log_message(self, fmt, *args):     # quiet: the daemon has no console
        pass

    def _check(self, api):
        v = self.server.viewer
        u = urlsplit(self.path)
        ok, why = guard(self.headers, v.port, v.secret)     # app mode: the host's secret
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
        # a page from an older rondbg, which had an access token, asks for "stream.mjpg&r=N": the part after '&'
        # is its cache-buster, so such a tab keeps working
        path = urlsplit(self.path).path.split('&', 1)[0]
        if old_page(path) and appmode.APP:      # app mode: the window serves the page
            return self._json(404, OLD_PAGE_ERROR)
        found = page_file(path)
        if found:                               # standalone rondbg: its own page
            if self._check(api=False) is None:
                return
            file, ctype = found
            try:
                body = file.read_bytes()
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
        if path == '/api/flags':
            try:
                return self._json(200, self.server.viewer.flags())
            except Exception as e:
                return self._json(200, {'tribes': {}, 'names': {}, 'source': None, 'error': str(e)})
        if path == '/api/aftermatch':       # the last match's after-battle report, or {} before the first end
            return self._json(200, getattr(self.server.viewer.daemon, 'last_after', None) or {})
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
                r = d.op_screenshot(name='viewer', user=True)     # the user's own: Pictures/RoN-RV-Debugger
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
        if path == '/api/plan':             # the standing orders' Hold and Go on, the person's only
            try:
                hold = (json.loads(body.decode('utf-8') or '{}') or {}).get('hold')
            except (ValueError, AttributeError):
                hold = None
            if not isinstance(hold, bool):
                return self._json(400, {'error': 'the request must be JSON {"hold": true | false}'})
            rep = d.handle({'op': 'plan_hold', 'args': {'_source': 'viewer', 'hold': hold}})
            return self._json(200, rep.get('data') if rep.get('ok') else {'error': rep.get('error')})
        if path == '/api/playmode':
            try:
                mode = (json.loads(body.decode('utf-8') or '{}') or {}).get('mode')
            except (ValueError, AttributeError):
                return self._json(400, {'error': 'the request must be JSON {"mode": "wire" | "hybrid" | "lmh"}'})
            try:
                return self._json(200, d.set_play_mode(mode))
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path == '/api/knowledge':        # the Matrix Vision toggle ('engine' on), the person's only
            try:
                sight = (json.loads(body.decode('utf-8') or '{}') or {}).get('sight')
            except (ValueError, AttributeError):
                return self._json(400, {'error': 'the request must be JSON {"sight": "insight" | "engine"}'})
            try:
                return self._json(200, d.set_sight(sight))
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path == '/api/revived':          # the RoN: Revived switch, the person's only (docs/revived-switch.md)
            try:
                req = json.loads(body.decode('utf-8') or '{}')
            except ValueError:
                req = None
            if not isinstance(req, dict) or not isinstance(req.get('on'), bool) or \
                    req.get('action') not in ('write', 'restart') or \
                    not isinstance(req.get('goodbye', ''), (str, type(None))):
                return self._json(400, {'error': 'the request must be JSON {"on": true | false, "action": '
                                                 '"write" | "restart", "goodbye": "..."}'})
            try:
                return self._json(200, d.set_revived(req['on'], req['action'], req.get('goodbye')))
            except Exception as e:
                return self._json(200, {'error': str(e)})
        if path in ('/api/mark', '/api/front'):     # the You card's Mark now and Bring game to front
            op, args = ('mark', {}) if path == '/api/mark' else ('window', {'action': 'front'})
            if path == '/api/mark' and body:        # {"severe": true}: Severe mark (the You card, the debug status)
                try:
                    if (json.loads(body.decode('utf-8') or '{}') or {}).get('severe') is True:
                        args = {'severe': True}
                except (ValueError, AttributeError):
                    return self._json(400, {'error': 'the request must be JSON {"severe": true | false}'})
            rep = d.handle({'op': op, 'args': dict(args, _source='viewer')})
            return self._json(200, rep.get('data') if rep.get('ok') else {'error': rep.get('error')})
        try:
            nation = setup = None
            kw = {}
            if path in STARTS and body:
                try:
                    req = json.loads(body.decode('utf-8') or '{}') or {}
                    nation, setup = req.get('nation'), req.get('setup')
                    player, recording = req.get('player', 'agent'), req.get('recording', True)
                    steam = req.get('steam', True)
                    game_lines = req.get('game_lines', True)
                except (ValueError, AttributeError):
                    return self._json(400, {'error': 'the request must be JSON {"nation": ...}, {"setup": ...}, '
                                                     '{"player": "agent" | "you", "recording": true | false, '
                                                     '"steam": true | false, "game_lines": true | false}'})
                if player not in PLAYERS:
                    return self._json(400, {'error': 'player must be "agent" or "you", not %r' % (player,)})
                if not isinstance(recording, bool):
                    return self._json(400, {'error': 'recording must be true or false'})
                if not isinstance(steam, bool):
                    return self._json(400, {'error': 'steam must be true or false'})
                if not isinstance(game_lines, bool):
                    return self._json(400, {'error': 'game_lines must be true or false'})
                kw = {'player': player, 'recording': recording, 'steam': steam, 'game_lines': game_lines}
                if player == 'you' and path == '/api/ctw':
                    nation = None               # the person chooses at the campaign screen
            return self._json(200, d.viewer_button(path.rsplit('/', 1)[1], nation=nation, setup=setup, **kw))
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
        q, backlog = hub.subscribe()
        try:
            self.wfile.write(b'retry: 2000\n\n')
            self.wfile.write(sse('status', v.snapshot()))
            for ev in backlog:
                self._event(ev)
            # app mode: then every message's state, so answered marks survive a reconnect (the backlog has
            # the reads but not the answers)
            self._event(talk_state(v.daemon))
            self.wfile.flush()
            while not v.stopping():
                try:
                    ev = q.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b': ping\n\n')
                    self.wfile.flush()
                    continue
                self._event(ev)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            hub.unsubscribe(q)

    def _event(self, ev):
        """One hub event as an SSE event named by its type; an unknown type goes out as a log line."""
        kind = ev.get('type', 'log')
        if kind in WHOLE_EVENTS:            # app mode
            data = ev
        elif kind in EVENTS:
            data = {k: val for k, val in ev.items() if k != 'type'}
        else:
            kind = 'log'
            data = {'src': '!', 'text': '%s: %s' % (ev.get('type'), ev.get('text') or ev.get('reason') or ''),
                    'frame': ev.get('frame'), 't': ev.get('t')}
        self.wfile.write(sse(kind, data))


def talk_state(daemon):     # app mode
    """The talk-state event: every kept message's number, kind and state (talk.message_state)."""
    inbox = getattr(daemon, 'inbox', None)
    return {'type': 'talk-state', 'messages': inbox.states() if inbox else []}
