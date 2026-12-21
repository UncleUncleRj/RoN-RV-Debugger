"""The command line and the MCP server read and write UTF-8 whatever the console or pipe: Python writes a pipe
in the ANSI code page (cp1252 here), which would lose every non-ASCII letter of the person's Talk text in
`rvdbg.cmd inbox --wait` (and inbox marks the messages read). Each test runs the real entry point as a
child process with pipes, against a stand-in engine on a local TCP port named by a temporary port file."""
import json
import os
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import

TEXT = 'Zoë привет 你好'      # "Zoë привет 你好"
TOKEN = 'a' * 32


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        req = json.loads(self.rfile.readline().decode('utf-8'))
        self.server.requests.append(req)
        if req.get('token') != TOKEN:
            rep = {'ok': False, 'error': 'bad token'}
        elif req['op'] == 'inbox':
            rep = {'ok': True, 'data': {'lines': ['MESSAGE FROM THE USER #1: ' + TEXT]}}
        else:
            rep = {'ok': True, 'data': {'lines': ['%s: %s' % (req['op'], req['args'].get('text', ''))]}}
        self.wfile.write((json.dumps(rep) + '\n').encode('utf-8'))


class Utf8PipeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'state'
        self.state.mkdir()
        srv = socketserver.ThreadingTCPServer(('127.0.0.1', 0), _Handler)
        srv.daemon_threads = True
        srv.requests = []
        threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.srv = srv
        (self.state / 'port.json').write_text(json.dumps(
            {'port': srv.server_address[1], 'http_port': 0, 'pid': os.getpid(), 'version': '0', 'token': TOKEN}),
            encoding='utf-8')
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('RVDBG_', 'PYTHON'))}
        self.env.update(RVDBG_APP='1', RVDBG_STATE=str(self.state), RVDBG_USER_SHOTS=str(Path(tmp.name) / 'Pics'),
                        RVDBG_TOOLS='classic')       # the test calls inbox, a classic tool

    def run_engine(self, script, args=(), stdin=b''):
        """The entry point as a child process with every stream a pipe -> (exit code, stdout, stderr) as bytes."""
        p = subprocess.run([sys.executable, '-P', '-E', str(ENGINE / script)] + list(args), input=stdin,
                           capture_output=True, env=self.env, cwd=str(self.state), timeout=60)
        return p.returncode, p.stdout, p.stderr

    def test_cli_inbox_through_a_pipe(self):
        code, out, err = self.run_engine('rondbg.py', ['inbox', '--wait', '1'])
        self.assertEqual(code, 0, err)
        self.assertEqual(out.decode('utf-8').splitlines(), ['MESSAGE FROM THE USER #1: ' + TEXT])

    def test_cli_argument_reaches_the_engine(self):
        code, out, err = self.run_engine('rondbg.py', ['reply', TEXT])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.srv.requests[-1]['args']['text'], TEXT)
        self.assertEqual(out.decode('utf-8').splitlines(), ['reply: ' + TEXT])

    def test_cli_stderr_through_a_pipe(self):
        code, _out, err = self.run_engine('rondbg.py', [TEXT])       # not a command: argparse names it on stderr
        self.assertEqual(code, 2)
        self.assertIn(TEXT, err.decode('utf-8'))
        self.assertEqual(self.srv.requests, [])

    def test_mcp_server_through_pipes(self):
        lines = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'reply',
                                                                          'arguments': {'text': TEXT}}},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'inbox', 'arguments': {}}},
        ]
        data = b''.join(json.dumps(m, ensure_ascii=False).encode('utf-8') + b'\n' for m in lines)
        data += b'{"jsonrpc": "2.0", "id": 4, "method": "no such \xff method"}\n'       # a byte that is not UTF-8
        data += json.dumps({'jsonrpc': '2.0', 'id': 5, 'method': 'ping'}).encode('utf-8') + b'\n'
        code, out, err = self.run_engine('mcp_server.py', stdin=data)
        self.assertEqual(code, 0, err)
        err.decode('utf-8')
        replies = {r['id']: r for r in map(json.loads, out.decode('utf-8').splitlines())}
        self.assertEqual(sorted(replies), [1, 2, 3, 4, 5])           # the bad byte ends nothing
        self.assertEqual(self.srv.requests[0]['args']['text'], TEXT)
        self.assertEqual(replies[2]['result']['content'][0]['text'], 'reply: ' + TEXT)
        self.assertEqual(replies[3]['result']['content'][0]['text'], 'MESSAGE FROM THE USER #1: ' + TEXT)
        self.assertEqual(replies[4]['error']['code'], -32601)


if __name__ == '__main__':
    unittest.main()
