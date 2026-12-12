"""A stand-in for the engine's daemon in app mode, for the host's tests.

It reads the app-mode environment, listens on a TCP JSON-line port and an HTTP port on loopback, and then
writes <RVDBG_STATE>/port.json. TCP ops: status and shutdown, each with the token. HTTP (every request
needs X-Rvdbg-Secret): an endless chunked /stream.mjpg, an endless /events stream, /api/echo (what
the request carried) and /api/streams (how many MJPEG streams are open).

Knobs for the tests, also from the environment:
  FAKE_ENGINE_IGNORE_SHUTDOWN=1  answer shutdown but keep running
  FAKE_ENGINE_GAME=1             status reports a running game
  FAKE_ENGINE_PART_MS=200        time between MJPEG parts
It also writes <RVDBG_STATE>/fake_env.json: the app-mode variables it got and its Python flags, and
<RVDBG_STATE>/fake_shutdown.json: the arguments of the last shutdown.
"""
import json
import os
import secrets
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_MODE_VARIABLES = ('RVDBG_APP', 'RVDBG_STATE', 'RON_DIR', 'RVDBG_HTTP_PORT', 'RVDBG_HTTP_SECRET', 'RVDBG_AUTO_PLAY',
                      'RVDBG_TAKE_OVER', 'RVDBG_ATLAS', 'RVDBG_USER_SHOTS', 'RVDBG_VERSION',
                      'RVDBG_PROGRAM_STARTED', 'TEMP', 'TMP')

STATE = os.environ['RVDBG_STATE']
SECRET = os.environ.get('RVDBG_HTTP_SECRET', '')
TOKEN = secrets.token_hex(16)
IGNORE_SHUTDOWN = os.environ.get('FAKE_ENGINE_IGNORE_SHUTDOWN') == '1'
GAME = os.environ.get('FAKE_ENGINE_GAME') == '1'
PART_S = int(os.environ.get('FAKE_ENGINE_PART_MS', '200')) / 1000.0
PORT_FILE = os.path.join(STATE, 'port.json')
JPEG = b'\xff\xd8FAKE-JPEG-PART\xff\xd9'
STREAMS = {'open': 0}
STREAMS_LOCK = threading.Lock()


def remove_port_file():
    try:
        with open(PORT_FILE, encoding='utf-8') as f:
            if json.load(f).get('pid') != os.getpid():
                return
        os.remove(PORT_FILE)
    except (OSError, ValueError):
        pass


def exit_soon():
    time.sleep(0.3)
    remove_port_file()
    os._exit(0)


class Tcp(socketserver.StreamRequestHandler):
    def handle(self):
        for raw in self.rfile:
            try:
                req = json.loads(raw.decode('utf-8'))
            except ValueError:
                rep = {'ok': False, 'error': 'bad request'}
            else:
                rep = self.answer(req)
            self.wfile.write((json.dumps(rep) + '\n').encode('utf-8'))
            self.wfile.flush()

    @staticmethod
    def answer(req):
        rid = req.get('id')
        if req.get('token') != TOKEN:
            return {'id': rid, 'ok': False, 'error': 'bad token'}
        op = req.get('op')
        args = req.get('args') or {}
        if op == 'status':
            game = {'pid': 4242, 'run': 'fake-run', 'playing': True} if GAME else None
            return {'id': rid, 'ok': True,
                    'data': {'game': game, 'source': args.get('_source'), 'lines': ['fake status']}}
        if op == 'shutdown':
            with open(os.path.join(STATE, 'fake_shutdown.json'), 'w', encoding='utf-8') as f:
                json.dump({k: v for k, v in args.items() if not k.startswith('_')}, f)
            if not IGNORE_SHUTDOWN:
                threading.Thread(target=exit_soon, daemon=True).start()
            return {'id': rid, 'ok': True, 'data': {'lines': ['daemon exiting']}}
        return {'id': rid, 'ok': False, 'error': 'unknown op %r' % op}


class TcpServer(socketserver.ThreadingTCPServer):
    daemon_threads = True


class Http(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def refused(self):
        if self.headers.get('X-Rvdbg-Secret') == SECRET and SECRET:
            return False
        body = b'{"error": "missing or wrong X-Rvdbg-Secret"}'
        self.send_response(403)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return True

    def chunk(self, data):
        self.wfile.write(b'%x\r\n%s\r\n' % (len(data), data))

    def do_GET(self):
        self.route()

    def do_POST(self):
        self.route()

    def route(self):
        if self.refused():
            return
        path = self.path.split('?', 1)[0]
        try:
            if path == '/stream.mjpg':
                self.mjpeg()
            elif path == '/events':
                self.events()
            elif path.startswith('/api/echo'):
                self.echo()
            elif path == '/api/streams':
                self.json(200, {'open': STREAMS['open']})
            else:
                self.json(404, {'error': 'not found'})
        except (ConnectionError, OSError):
            pass

    def json(self, status, value):
        body = json.dumps(value).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def mjpeg(self):
        self.send_response(200)
        self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
        self.send_header('Transfer-Encoding', 'chunked')
        self.end_headers()
        with STREAMS_LOCK:
            STREAMS['open'] += 1
        try:
            while True:
                self.chunk(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n' % (len(JPEG), JPEG))
                time.sleep(PART_S)
        finally:
            with STREAMS_LOCK:
                STREAMS['open'] -= 1

    def events(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Transfer-Encoding', 'chunked')
        self.end_headers()
        self.chunk(b'data: {"type": "hello"}\n\n')
        while True:
            time.sleep(1.0)
            self.chunk(b': keepalive\n\n')

    def echo(self):
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length).decode('utf-8') if length else ''
        out = json.dumps({'method': self.command, 'path': self.path, 'body': body,
                          'headers': {k.lower(): v for k, v in self.headers.items()}}).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(out)))
        self.send_header('X-Fake-Engine', 'yes')
        self.end_headers()
        self.wfile.write(out)


class HttpServer(ThreadingHTTPServer):
    daemon_threads = True


def main():
    with open(os.path.join(STATE, 'fake_env.json'), 'w', encoding='utf-8') as f:
        json.dump({'env': {name: os.environ.get(name) for name in APP_MODE_VARIABLES}, 'cwd': os.getcwd(),
                   'safe_path': sys.flags.safe_path, 'ignore_environment': sys.flags.ignore_environment}, f)
    tcp = TcpServer(('127.0.0.1', 0), Tcp)
    http = HttpServer(('127.0.0.1', int(os.environ.get('RVDBG_HTTP_PORT') or 0)), Http)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    tmp = PORT_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'port': tcp.server_address[1], 'http_port': http.server_address[1], 'pid': os.getpid(),
                   'version': os.environ.get('RVDBG_VERSION'), 'token': TOKEN}, f)
    os.replace(tmp, PORT_FILE)
    try:
        tcp.serve_forever()
    finally:
        remove_port_file()


if __name__ == '__main__':
    main()
