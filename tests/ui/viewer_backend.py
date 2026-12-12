"""The standalone viewer's real server (devtools/rondbg/viewer.py) over a scripted fake daemon, for
tests/ui/viewer-check.mjs.

    python -P -E tests\\ui\\viewer_backend.py --port 5291 [--control-port 5292]

The page is served by the unmodified viewer.py (its routes, guard, CSP and events stream), so the check also
proves those. The daemon behind it is a fake: no game, no engine. Its game (status, players, the picture as
a fixed test card JPEG from fake_backend.py, sound as heartbeats) is set by the check.

A second loopback port (--control-port, default --port + 1) takes the check's commands:
  POST /emit          one hub event, published as it is (action, log, popup, message-read, message-answered);
                      a 'say' action's id is the last message number, as in the inbox
  POST /game          {"status": {...} | null, "players": [...]}: set or clear the fake game
  POST /page-version  {"value": "..." | null}: what viewer.page_version() returns (null: the real one), so an
                      open tab reloads
  POST /clock         {"t": seconds}: the server clock
  POST /reset         no game, no calls, the clock at its start, the hub's recent events and the play mode
                      cleared
  GET  /calls         {"calls": [...]}: what the page asked the daemon for, in order (method and arguments)

The server clock is frozen: every shown time must be the same in every run. The modules the routes reach
that put time.time() into an event or a reply the page shows have their `time` name replaced by CLOCK,
whose time() is the check's clock and whose other attributes (sleep, monotonic, ...) are the real time
module's, so the server's own timing is unchanged:
  actions  ActionLog.record stamps every action ('t')
  viewer   the status snapshot's 't' (and ViewerServer.started)
The other modules the backend loads (appmode, rules, gamekind, mods, common, gamefind, battle) put no time
into what the page shows.
"""
import argparse
import json
import sys
import threading
import time as real_time
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent.parent / 'devtools' / 'rondbg'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ENGINE / 'tests'))
sys.path.insert(0, str(ENGINE))

import _test_state  # noqa: F401,E402  a scratch RVDBG_STATE, set before any engine import; no app mode
import actions  # noqa: E402
import viewer  # noqa: E402
from actions import ActionLog, Hub  # noqa: E402
from fake_backend import NATIONS, battle_options, card_frame  # noqa: E402

START = 1767268800.0            # 2026-01-01T12:00:00Z, the page's clock shim starts at the same time
PLAY_NAMES = {'wire': 'Play-by-Wire', 'hybrid': 'Hybrid', 'lmh': 'Play-by-LMH'}
Frame = namedtuple('Frame', 'seq data')


class Clock:
    """The time module with a frozen time(): the check sets it (POST /clock)."""
    def __init__(self, real):
        self._real = real
        self.now = START

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(self._real, name)


CLOCK = Clock(real_time)
actions.time = CLOCK
viewer.time = CLOCK
REAL_PAGE_VERSION = viewer.page_version


class FakeGame:
    def __init__(self, status):
        self.st = dict(status)
        self.pid = self.st.get('pid', 4120)
        self.rpc = True

    def alive(self):
        return True

    def status(self):
        return dict(self.st)

    def link_state(self):
        return None

    def mod_paths(self):
        return []


class FakeFrames:
    """One fixed picture, sent again every half second: the browser shows a part of a multipart image only once
    the next part's boundary arrives."""
    def latest(self, wait, after=None):
        if after is not None:
            real_time.sleep(min(wait, 0.5))
        return Frame((after or 0) + 1, card_frame(0))


class FakeAudio:
    """Silence: the stream sends only heartbeats, so the page's one sound request stays open."""
    def next_chunk(self, after=None, timeout_s=0.5):
        real_time.sleep(timeout_s)
        return None


class FakeDaemon:
    def __init__(self):
        self.hub = Hub()
        self.actions = ActionLog(self.hub)
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.game = None
            self.game_players = []
            self.streams = 0
            self.audio_streams = 0
            self.source = 'cli'
            self.sight = 'engine'
            self.play_mode = 'hybrid'
            self.last_start = None
            self.next_id = 1
            self.calls = []
            self.reader = FakeFrames()
            self.sound = FakeAudio()
        with self.hub.lock:
            self.hub.recent.clear()

    def call(self, method, **args):
        with self.lock:
            self.calls.append({'call': method, 'args': args})

    def emitted(self, ev):
        """Publishes one event as it is. A message of the person's ('say') takes its number, so the next one the
        page sends gets the number after it, as the inbox numbers them."""
        args = ev.get('args') if isinstance(ev.get('args'), dict) else {}
        if ev.get('type') == 'action' and ev.get('op') == 'say' and isinstance(args.get('id'), int):
            with self.lock:
                self.next_id = max(self.next_id, args['id'] + 1)
        self.hub.publish(ev)

    def set_game(self, status, players):
        with self.lock:
            self.game = FakeGame(status) if status else None
            self.game_players = list(players or [])
            if status:
                self.last_start = {'kind': 'battle'}

    # ---- what viewer.py reads --------------------------------------------------------------------------
    def players(self, game, shared=False):
        return [dict(p) for p in self.game_players]

    def capture_status(self):
        g = self.game
        if not g:
            return None
        return {'ready': True, 'wanted': True, 'seq': 1, 'width': 1280, 'height': 720, 'encode_ms': 6,
                'error': None, 'game_frame': g.st.get('frame')}

    def audio_status(self):
        return {'ready': True, 'state': 'hooked', 'sample_rate': 48000, 'channels': 2, 'callbacks': 1200,
                'active_cbs': 900, 'error': None} if self.game else None

    def frames(self, need=True):
        return self.reader if self.game else None

    def audio(self, need=True):
        return self.sound if self.game else None

    def stream_open(self):
        with self.lock:
            self.streams += 1

    def stream_close(self):
        with self.lock:
            self.streams -= 1

    def audio_open(self):
        with self.lock:
            self.audio_streams += 1

    def audio_close(self):
        with self.lock:
            self.audio_streams -= 1

    # ---- the page's buttons --------------------------------------------------------------------------
    def handle(self, req):
        args = dict(req.get('args') or {})
        self.call('handle', op=req.get('op'), args=args)
        if req.get('op') == 'say':
            text = str(args.get('text') or '').strip()
            if not text:
                return {'ok': False, 'error': 'say needs a text'}
            with self.lock:
                n, self.next_id = self.next_id, self.next_id + 1
            frame = self.game.st.get('frame') if self.game else None
            self.actions.record('viewer', 'say', {'id': n, 'kind': 'say', 'text': text}, {}, 0, frame=frame)
            return {'ok': True, 'data': {'id': n, 'lines': ['message %d kept for the agent' % n]}}
        if req.get('op') == 'mark':
            return {'ok': True, 'data': {'mark': 'button', 'lines': ['marked (Mark now)']}}
        return {'ok': False, 'error': 'unknown op'}

    def viewer_control(self, action):
        self.call('viewer_control', action=action)
        if action not in ('pause', 'resume', 'toggle', 'slower', 'faster'):
            raise ValueError('unknown play control %r' % action)
        g = self.game
        if not g or not g.st.get('playing'):
            raise RuntimeError('no match is playing')
        st = g.st
        if action == 'toggle':
            action = 'resume' if st.get('paused') else 'pause'
        if action in ('pause', 'resume'):
            st['paused'] = action == 'pause'
        else:
            st['speed'] = max(0, min(3, int(st.get('speed') or 0) + (1 if action == 'faster' else -1)))
        return {'done': action, 'paused': st.get('paused'), 'speed': st.get('speed')}

    def set_play_mode(self, mode):
        self.call('set_play_mode', mode=mode)
        if mode not in PLAY_NAMES:
            raise ValueError('play mode must be one of %s' % ', '.join(PLAY_NAMES))
        self.play_mode = mode
        return {'play_mode': mode, 'name': PLAY_NAMES[mode]}

    def set_sight(self, mode):
        self.call('set_sight', mode=mode)
        self.sight = mode
        return {'sight': mode}

    def op_screenshot(self, name=None, user=False):
        self.call('op_screenshot', name=name, user=user)
        if not self.game:
            raise RuntimeError('no game running')
        return {'path': 'C:\\Users\\tester\\Pictures\\RoN-RV-Debugger\\viewer-0001.png', 'width': 1280,
                'height': 720, 'game_frame': self.game.st.get('frame')}

    def viewer_button(self, which, nation=None, setup=None, player='agent', recording=True, steam=True,
                      game_lines=True):
        self.call('viewer_button', which=which, nation=nation, setup=setup, player=player, recording=recording,
                  steam=steam, game_lines=game_lines)
        if which == 'end' and not self.game:
            raise RuntimeError('no game is running')
        return {'started': which}

    def op_battle_options(self):
        return battle_options()

    def op_ctw_nations(self):
        return {'nations': list(NATIONS)}


def control_handler(daemon):
    class Control(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _json(self, code, obj):
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/calls':
                with daemon.lock:
                    return self._json(200, {'calls': list(daemon.calls)})
            self._json(404, {'error': 'not found'})

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            try:
                req = json.loads(self.rfile.read(n).decode('utf-8') or '{}') if n else {}
            except ValueError:
                return self._json(400, {'error': 'the body must be JSON'})
            if self.path == '/emit':
                daemon.emitted(req)
            elif self.path == '/game':
                daemon.set_game(req.get('status'), req.get('players'))
            elif self.path == '/page-version':
                value = req.get('value')
                viewer.page_version = REAL_PAGE_VERSION if value is None else (lambda: value)
            elif self.path == '/clock':
                CLOCK.now = float(req['t'])
            elif self.path == '/reset':
                daemon.reset()
                CLOCK.now = START
                viewer.page_version = REAL_PAGE_VERSION
            else:
                return self._json(404, {'error': 'not found'})
            self._json(200, {'ok': True})
    return Control


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--port', type=int, required=True)
    ap.add_argument('--control-port', type=int, default=0, help='default: --port + 1')
    args = ap.parse_args()
    daemon = FakeDaemon()
    server = viewer.ViewerServer(daemon, port=args.port, tries=1).start()
    control = ThreadingHTTPServer(('127.0.0.1', args.control_port or args.port + 1), control_handler(daemon))
    control.daemon_threads = True
    print('viewer %s control http://127.0.0.1:%d' % (server.url, control.server_address[1]), flush=True)
    try:
        control.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()


if __name__ == '__main__':
    main()
