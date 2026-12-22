import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402
import mcp_server  # noqa: E402
import mcp_tools  # noqa: E402


def call(name, arguments=None, rid=7):
    return mcp_server.handle({'jsonrpc': '2.0', 'id': rid, 'method': 'tools/call',
                              'params': {'name': name, 'arguments': arguments or {}}})


class FakeDaemon:
    """Stands in for rondbg.request: records (op, args, timeout), answers from a table."""

    def __init__(self, replies):
        self.replies = replies
        self.sent = []

    def __call__(self, op, args, timeout):
        self.sent.append((op, args, timeout))
        rep = self.replies.get(op, {'ok': False, 'error': 'unknown op %r' % op})
        return rep(args) if callable(rep) else rep


class DaemonCase(unittest.TestCase):
    def patched(self, replies):
        fake = FakeDaemon(replies)
        p1 = mock.patch.object(mcp_server.rondbg, 'request', fake)
        p2 = mock.patch.object(mcp_server.rondbg, 'ensure_daemon', mock.MagicMock())
        p3 = mock.patch.object(mcp_server, '_daemon_checked', False)
        for p in (p1, p2, p3):
            p.start()
            self.addCleanup(p.stop)
        return fake


class McpTest(DaemonCase):
    def setUp(self):
        p = mock.patch.object(mcp_server, 'TOOLSET', 'classic')       # these tests drive the classic tools
        p.start()
        self.addCleanup(p.stop)

    def test_initialize(self):
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                                 'params': {'protocolVersion': '2025-03-26', 'capabilities': {},
                                            'clientInfo': {'name': 't', 'version': '0'}}})
        r = rep['result']
        self.assertEqual(rep['id'], 1)
        self.assertEqual(r['protocolVersion'], '2025-03-26')
        self.assertEqual(r['serverInfo']['name'], 'rvdbg')     # app mode
        self.assertEqual(r['capabilities'], {'tools': {}})
        self.assertIn('look', r['instructions'])
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'initialize', 'params': {}})
        self.assertEqual(rep['result']['protocolVersion'], '2025-06-18')

    def test_tools_list_schemas(self):
        tools = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})['result']['tools']
        names = [t['name'] for t in tools]
        self.assertEqual(len(names), len(set(names)))
        for t in tools:
            s = t['inputSchema']
            self.assertEqual(s['type'], 'object', t['name'])
            self.assertIsInstance(s['properties'], dict)
            self.assertFalse(s['additionalProperties'])
            for k in s['required']:
                self.assertIn(k, s['properties'], t['name'])
            self.assertTrue(t['description'])
            self.assertEqual(set(t), {'name', 'description', 'inputSchema'})
        by = {t['name']: t for t in tools}
        for name in ('set', 'call'):
            self.assertIn('allow_write', by[name]['inputSchema']['required'])
            self.assertEqual(by[name]['inputSchema']['properties']['allow_write']['type'], 'boolean')
        self.assertEqual(by['start']['inputSchema']['properties']['online']['type'], 'boolean')
        for name in ('shutdown', 'restore', 'window'):
            self.assertNotIn(name, by)
        for name in ('start', 'stop', 'screenshot', 'look', 'click', 'key', 'console', 'eval', 'watch', 'atlas'):
            self.assertIn(name, by)
        for t in mcp_tools.TOOLS:
            self.assertGreater(mcp_tools.timeout_for(t, {}), 0)

    def test_call_maps_to_op(self):
        fake = self.patched({'status': {'ok': True, 'data': {'lines': ['daemon pid 5', 'no game']}}})
        rep = call('status')
        self.assertEqual(rep['id'], 7)
        self.assertEqual(rep['result'], {'content': [{'type': 'text', 'text': 'daemon pid 5\nno game'}],
                                         'isError': False})
        self.assertEqual(len(fake.sent), 1)
        op, args, timeout = fake.sent[0]
        self.assertEqual(op, 'status')
        self.assertEqual(args, {'_source': 'mcp'})
        self.assertGreater(timeout, 0)
        mcp_server.rondbg.ensure_daemon.assert_called_once()
        call('status')
        mcp_server.rondbg.ensure_daemon.assert_called_once()      # lazily, once

    def test_start_timeout_follows_deadline(self):
        fake = self.patched({'start': {'ok': True, 'data': {'lines': ['started']}}})
        call('start', {'autostart': True, 'deadline': 40})
        op, args, timeout = fake.sent[0]
        self.assertEqual((op, args['autostart'], args['deadline'], args['_source']), ('start', True, 40, 'mcp'))
        self.assertEqual(timeout, 40 * 8 + 180)

    def test_error_is_iserror(self):
        self.patched({'get': {'ok': False, 'error': 'no game: run "start" or "attach" first'}})
        r = call('get', {'path': 'game.frame'})['result']
        self.assertTrue(r['isError'])
        self.assertIn('no game', r['content'][0]['text'])

    def test_daemon_unreachable_is_iserror(self):
        self.patched({})
        mcp_server.rondbg.ensure_daemon.side_effect = SystemExit('error: the daemon did not start')
        r = call('status')['result']
        self.assertTrue(r['isError'])
        self.assertIn('did not start', r['content'][0]['text'])

    def test_missing_required_arg(self):
        fake = self.patched({'set': {'ok': True, 'data': {'lines': ['written']}}})
        for args in ({'path': 'game.frame', 'value': '1'},          # no allow_write
                     {'path': 'game.frame', 'value': 1, 'allow_write': True},   # wrong type
                     {'path': 'game.frame', 'value': '1', 'allow_write': True, 'bogus': 1}):
            r = call('set', args)['result']
            self.assertTrue(r['isError'], args)
        self.assertEqual(fake.sent, [])
        r = call('key', {'ctrl': True})['result']                    # needs key or command
        self.assertTrue(r['isError'])
        r = call('click', {'x': 10, 'y': 20, 'button': 'middle'})['result']
        self.assertTrue(r['isError'])
        rep = call('no_such_tool')
        self.assertEqual(rep['error']['code'], -32602)

    def test_notification_no_reply(self):
        self.assertIsNone(mcp_server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        self.assertIsNone(mcp_server.handle({'jsonrpc': '2.0', 'method': 'notifications/cancelled',
                                             'params': {'requestId': 3}}))

    def test_unknown_method(self):
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 4, 'method': 'resources/list'})
        self.assertEqual(rep['error']['code'], -32601)
        self.assertEqual(rep['id'], 4)
        self.assertEqual(mcp_server.handle({'jsonrpc': '2.0', 'id': 5, 'method': 'ping'})['result'], {})

    def test_screenshot_has_image(self):
        fake = self.patched({
            'screenshot': {'ok': True, 'data': {'lines': ['saved C:\\run\\shot-1.png (1920x1080, frame 300)'],
                                                'path': 'C:\\run\\shot-1.png', 'width': 1920, 'height': 1080,
                                                'game_frame': 300}},
            'frame': {'ok': True, 'data': {'lines': ['frame'], 'jpeg_b64': 'QUJD', 'width': 1280, 'height': 720,
                                           'game_frame': 300}},
        })
        r = call('screenshot', {'name': 'menu'})['result']
        self.assertFalse(r['isError'])
        self.assertEqual([c['type'] for c in r['content']], ['text', 'image'])
        self.assertIn('shot-1.png', r['content'][0]['text'])
        self.assertEqual(r['content'][1], {'type': 'image', 'mimeType': 'image/jpeg', 'data': 'QUJD'})
        self.assertEqual([s[0] for s in fake.sent], ['screenshot', 'frame'])
        self.assertEqual(fake.sent[0][1], {'name': 'menu', '_source': 'mcp'})
        self.assertEqual(fake.sent[1][1]['max_width'], 1280)

    def test_screenshot_without_frame_keeps_path(self):
        self.patched({
            'screenshot': {'ok': True, 'data': {'lines': ['saved C:\\run\\shot-2.png'], 'path': 'C:\\run\\shot-2.png'}},
            'frame': {'ok': False, 'error': 'no frame yet'},
        })
        r = call('screenshot')['result']
        self.assertFalse(r['isError'])
        self.assertEqual(len(r['content']), 1)
        self.assertIn('shot-2.png', r['content'][0]['text'])
        self.assertIn('no frame yet', r['content'][0]['text'])

    def test_look(self):
        fake = self.patched({'frame': {'ok': True, 'data': {'lines': [], 'jpeg_b64': 'WFla', 'width': 1280,
                                                            'height': 720, 'game_frame': 42}}})
        r = call('look')['result']
        self.assertFalse(r['isError'])
        self.assertEqual(r['content'][0], {'type': 'text', 'text': 'game frame 42, 1280x720'})
        self.assertEqual(r['content'][1]['data'], 'WFla')
        self.assertEqual(fake.sent[0][0], 'frame')

    def test_main_loop(self):
        self.patched({'status': {'ok': True, 'data': {'lines': ['no game']}}})
        lines = [json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}),
                 json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}),
                 '',
                 json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                             'params': {'name': 'status', 'arguments': {}}})]
        out = io.StringIO()
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertEqual(mcp_server.main(io.StringIO('\n'.join(lines) + '\n'), out), 0)
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([r['id'] for r in replies], [1, 2])
        self.assertEqual(replies[1]['result']['content'][0]['text'], 'no game')

    def test_main_parse_error(self):
        out = io.StringIO()
        with mock.patch.object(sys, 'stderr', io.StringIO()):
            mcp_server.main(io.StringIO('{not json\n'), out)
        self.assertEqual(json.loads(out.getvalue())['error']['code'], -32700)


def list_names():
    rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
    return [t['name'] for t in rep['result']['tools']]


class ToolsetTest(unittest.TestCase):
    def toolset(self, env, deps_ok=True):
        with mock.patch.dict(mcp_server.os.environ, env, clear=False), \
                mock.patch.object(codedeps, 'status', return_value=(deps_ok, '' if deps_ok else 'missing')):
            if 'RVDBG_TOOLS' not in env:
                mcp_server.os.environ.pop('RVDBG_TOOLS', None)
            return mcp_server._toolset()

    def test_code_mode_lists_five(self):
        self.assertEqual(self.toolset({}), 'code')
        with mock.patch.object(mcp_server, 'TOOLSET', 'code'):
            self.assertEqual(list_names(), list(mcp_tools.CODE_VISIBLE))

    def test_classic_lists_all(self):
        self.assertEqual(self.toolset({'RVDBG_TOOLS': 'classic'}), 'classic')
        with mock.patch.object(mcp_server, 'TOOLSET', 'classic'):
            names = list_names()
        self.assertEqual(len(names), 68)
        self.assertNotIn('run_code', names)
        self.assertNotIn('api_reference', names)

    def test_classic_when_deps_missing(self):
        self.assertEqual(self.toolset({}, deps_ok=False), 'classic')

    def test_classic_when_deps_probe_raises(self):
        with mock.patch.dict(mcp_server.os.environ, {}, clear=False), \
                mock.patch.object(codedeps, 'status', side_effect=OSError('bad dll')), \
                mock.patch.object(mcp_server, 'log') as log:
            mcp_server.os.environ.pop('RVDBG_TOOLS', None)
            self.assertEqual(mcp_server._toolset(), 'classic')
        self.assertIn('bad dll', log.call_args[0][0])

    def test_listing_size(self):
        self.assertLess(len(json.dumps(mcp_tools.listing('code'))), 5000)


class CodeModeCallTest(DaemonCase):
    def setUp(self):
        p = mock.patch.object(mcp_server, 'TOOLSET', 'code')
        p.start()
        self.addCleanup(p.stop)

    def test_run_code_forwards(self):
        fake = self.patched({'run_code': {'ok': True, 'data': {'lines': ['42']}}})
        rep = call('run_code', {'code': 'return 42', 'timeout_ms': 60000})['result']
        self.assertFalse(rep['isError'])
        op, args, timeout = fake.sent[0]
        self.assertEqual((op, args['code'], args['timeout_ms'], timeout), ('run_code', 'return 42', 60000, 90))

    def test_run_code_default_timeout(self):
        fake = self.patched({'run_code': {'ok': True, 'data': {'lines': ['1']}}})
        call('run_code', {'code': 'return 1'})
        self.assertEqual(fake.sent[0][2], 90)

    def test_api_reference_forwards(self):
        fake = self.patched({'api_reference': {'ok': True, 'data': {'lines': ['declare namespace game {}']}}})
        call('api_reference')
        self.assertEqual(fake.sent[0][0], 'api_reference')

    def test_code_mode_refuses_hidden_tool(self):
        rep = call('click', {'x': 1, 'y': 2})
        self.assertEqual(rep['error']['message'], 'unknown tool: click')

    def test_visible_tools_still_callable(self):
        self.patched({'status': {'ok': True, 'data': {'lines': ['daemon']}}})
        self.assertFalse(call('status')['result']['isError'])

    def test_instructions_name_five_tools(self):
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})
        text = rep['result']['instructions']
        for name in mcp_tools.CODE_VISIBLE:
            self.assertIn(name, text)
        self.assertIn('api_reference first', text)


if __name__ == '__main__':
    unittest.main()
