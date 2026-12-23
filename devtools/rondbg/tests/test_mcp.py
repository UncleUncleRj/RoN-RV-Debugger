import io
import json
import queue
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402
import mcp_server  # noqa: E402
import mcp_tools  # noqa: E402
import plan  # noqa: E402
import planclient  # noqa: E402
import planops  # noqa: E402
import plantool  # noqa: E402
import rondbg  # noqa: E402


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
        self.assertEqual(len(names), 69)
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
        self.assertLess(len(json.dumps(mcp_tools.listing('code'))), 9500)     # plan's description is most of it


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

    def test_instructions_name_every_tool(self):
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})
        text = rep['result']['instructions']
        for name in mcp_tools.CODE_VISIBLE:
            self.assertIn(name, text)
        self.assertIn('api_reference first', text)


def said(*lines, call=1):
    return {'ok': True, 'data': {'lines': list(lines), 'call': call}}


def pending(call=1):
    return {'ok': True, 'data': {'pending': True, 'call': call}}


class Daemon:
    """The daemon's answers to `plan` and run_code in order; what each request held."""

    def __init__(self, *replies):
        self.replies, self.sent, self.timeouts = list(replies), [], []

    def __call__(self, op, args, timeout):
        self.sent.append(dict(args, _op=op))
        self.timeouts.append(timeout)
        rep = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        rep = rep() if callable(rep) else rep
        if isinstance(rep, BaseException):
            raise rep
        return rep


class PlanCase(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.client = planclient.PlanClient(clock=lambda: self.now)
        for p in (mock.patch.object(mcp_server, 'TOOLSET', 'code'), mock.patch.object(mcp_server, 'PLAN', self.client),
                  mock.patch.object(mcp_server.rondbg, 'ensure_daemon', mock.MagicMock())):
            p.start()
            self.addCleanup(p.stop)

    def daemon(self, *replies):
        fake = Daemon(*replies)
        p = mock.patch.object(mcp_server.rondbg, 'request', fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def plan(self, args=None, written=True):
        """The plan tool as main() runs it: its text and isError. written: the answer reached the client."""
        request = mcp_server.Call()
        rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                                 'params': {'name': 'plan', 'arguments': args or {}}}, request)
        if written and request.written:
            request.written()
        r = rep['result']
        return r['content'][0]['text'], r['isError']


class PlanSliceTest(PlanCase):
    def test_slices_until_report(self):
        fake = self.daemon(pending(4), pending(4),
                           dict(said('REPORT 2, 1:00 to 2:00', call=4), messages=['MESSAGE FROM THE USER: hi']))
        text, error = self.plan({'orders': [{'verb': 'halt', 'ids': [1]}]})
        self.assertEqual((text, error), ('REPORT 2, 1:00 to 2:00\nMESSAGE FROM THE USER: hi', False))
        first, second, third = fake.sent
        self.assertEqual((first['_op'], first['_source'], first['orders']), ('plan', 'mcp', [{'verb': 'halt',
                                                                                             'ids': [1]}]))
        self.assertNotIn('got', first)
        self.assertEqual(second, third)
        self.assertEqual((second['cont'], second['call'], 'orders' in second), (True, 4, False))
        self.assertTrue(0 < first['slice_s'] <= 5)
        self.assertEqual(set(fake.timeouts), {10.0})
        self.plan()
        self.assertEqual(fake.sent[-1]['got'], 4)

    def test_got_only_when_the_answer_arrived(self):
        fake = self.daemon(said('one', call=1), said('two', call=2), said('HANDSHAKE ENDED: the engine started again'),
                           said('three', call=3))
        self.plan(written=False)
        self.plan()
        self.assertNotIn('got', fake.sent[1])
        fake.replies[0] = {'ok': True, 'data': {'lines': ['HANDSHAKE ENDED: the engine started again']}}
        self.plan()                                         # an answer without a call: got starts over
        self.plan()
        self.assertEqual(fake.sent[2]['got'], 2)
        self.assertNotIn('got', fake.sent[3])

    def test_engine_silent_gives_out_of_sync(self):
        self.daemon(said('REPORT 14, 3:11 to 3:41, early: x\n3:41 Classical Age', call=1), pending(2),
                    planclient.NoReply('error: no reply within 10 s'))
        self.plan()
        text, error = self.plan()
        self.assertEqual(text, 'OUT OF SYNC: the engine does not answer; the last report here is 14, 3:11 to 3:41; '
                               'call plan({resync: true})')
        self.assertFalse(error)
        self.assertEqual(self.client.got, 1)

    def test_engine_gone_in_mid_sleep_is_out_of_sync_too(self):
        self.daemon(pending(1), planclient.Unanswered(ok=False, error='the daemon closed the connection'))
        self.assertEqual(self.plan(), ('OUT OF SYNC: the engine does not answer; no report has come here yet; '
                                       'call plan({resync: true})', False))

    def test_a_refusal_stays_an_error(self):
        self.daemon({'ok': False, 'error': 'sync every 10 to 300'})
        self.assertEqual(self.plan({'sync': {'every': 999}}), ('error: sync every 10 to 300', True))

    def test_the_engine_is_not_running(self):
        self.daemon(planclient.Unanswered(ok=False, error=rondbg.NOT_RUNNING))
        self.assertEqual(self.plan(), (rondbg.NOT_RUNNING, True))

    def test_ends_after_300_wall_seconds(self):
        def tick():
            self.now += 5
            return pending(1)
        fake = self.daemon(tick)
        text, error = self.plan()
        self.assertEqual((text, error), ('no report yet: the match is slow or paused, none was due; call plan({}) '
                                         'again', False))
        self.assertTrue(60 <= len(fake.sent) <= 62, len(fake.sent))
        self.assertIsNone(self.client.got)

    def test_a_silent_socket_raises_no_reply(self):
        """rondbg.request itself: the engine takes the request and says nothing."""
        import socket
        listener = socket.socket()
        self.addCleanup(listener.close)
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        info = {'port': listener.getsockname()[1]}
        with mock.patch.object(rondbg.appmode, 'APP', True), \
                mock.patch.object(rondbg, '_read_port_file', lambda: info):
            with self.assertRaises(planclient.NoReply):
                rondbg.request('plan', {}, 0.05)

    def test_run_code_carries_got(self):
        fake = self.daemon(said('one', call=3), {'ok': True, 'data': {'lines': ['42'], 'plan_got': 5}},
                           said('two', call=6))
        self.plan()
        request = mcp_server.Call()
        mcp_server.handle({'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call',
                           'params': {'name': 'run_code', 'arguments': {'code': 'return 1'}}}, request)
        self.assertEqual((fake.sent[1]['_op'], fake.sent[1]['got']), ('run_code', 3))
        self.assertEqual(self.client.got, 3)
        request.written()
        self.assertEqual(self.client.got, 5)


class Feed:
    """A client's stdin the test writes line by line."""

    def __init__(self):
        self.lines = queue.Queue()

    def send(self, **msg):
        self.lines.put(json.dumps(dict(msg, jsonrpc='2.0')) + '\n')

    def call(self, rid, name, arguments=None):
        self.send(id=rid, method='tools/call', params={'name': name, 'arguments': arguments or {}})

    def cancel(self, rid):
        self.send(method='notifications/cancelled', params={'requestId': rid})

    def close(self):
        self.lines.put(None)

    def __iter__(self):
        return iter(self.lines.get, None)


class Out:
    """The client's stdout: what was written, to wait for."""

    def __init__(self):
        self.replies = queue.Queue()

    def write(self, text):
        self.replies.put(json.loads(text))

    def flush(self):
        pass

    def next(self):
        return self.replies.get(timeout=5)


class PlanServerTest(PlanCase):
    def serve(self):
        feed, out = Feed(), Out()
        thread = threading.Thread(target=mcp_server.main, args=(feed, out), daemon=True)
        thread.start()

        def stop():
            feed.close()
            thread.join(10)
            self.assertFalse(thread.is_alive())
        self.addCleanup(stop)
        return feed, out

    def held(self, reply):
        """A daemon reply that waits until the test lets it go: (the reply, asked, go)."""
        asked, go = threading.Event(), threading.Event()

        def wait():
            asked.set()
            self.assertTrue(go.wait(5))
            return reply
        return wait, asked, go

    def test_other_calls_are_served_while_plan_sleeps(self):
        wait, asked, go = self.held(said('REPORT 1, 0:00 to 1:00', call=1))
        self.daemon(wait, {'ok': True, 'data': {'lines': ['daemon']}})
        feed, out = self.serve()
        feed.call(1, 'plan')
        self.assertTrue(asked.wait(5))
        feed.call(2, 'status')
        self.assertEqual(out.next()['id'], 2)
        go.set()
        self.assertEqual(out.next()['id'], 1)
        feed.send(id=3, method='ping')
        self.assertEqual(out.next()['id'], 3)
        self.assertEqual(self.client.got, 1)

    def test_a_cancelled_plan_stops_and_leaves_got(self):
        wait, asked, go = self.held(pending(1))
        fake = self.daemon(wait, said('again', call=2))
        feed, out = self.serve()
        feed.call(1, 'plan')
        self.assertTrue(asked.wait(5))
        feed.cancel(1)
        feed.send(id=2, method='ping')
        self.assertEqual(out.next()['id'], 2)          # the cancellation is read by now
        go.set()
        feed.call(3, 'plan')
        self.assertEqual(out.next()['id'], 3)          # nothing for the cancelled one
        self.assertEqual([('cont' in a, 'got' in a) for a in fake.sent], [(False, False), (False, False)])

    def test_an_answer_that_crossed_the_cancellation_is_not_counted(self):
        wait, asked, go = self.held(said('lost', call=1))
        fake = self.daemon(wait, said('again', call=2))
        feed, out = self.serve()
        feed.call(1, 'plan')
        self.assertTrue(asked.wait(5))
        feed.cancel(1)
        feed.send(id=2, method='ping')
        self.assertEqual(out.next()['id'], 2)
        go.set()
        feed.call(3, 'plan')
        self.assertEqual(out.next()['id'], 3)
        self.assertNotIn('got', fake.sent[1])

    def test_a_cancelled_run_code_leaves_got(self):
        wait, asked, go = self.held({'ok': True, 'data': {'lines': ['42'], 'plan_got': 5}})
        fake = self.daemon(wait, said('two', call=6))
        feed, out = self.serve()
        feed.call(1, 'run_code', {'code': 'return 1'})
        self.assertTrue(asked.wait(5))
        feed.cancel(1)
        go.set()
        feed.call(2, 'plan')
        while out.next()['id'] != 2:
            pass
        self.assertNotIn('got', fake.sent[1])


class PlanToolTest(unittest.TestCase):
    PACK = ('citizens work scholars caravans merchants trade buildings towers repair research upgrades pop-cap army '
            'scout').split()

    def test_plan_in_both_toolsets(self):
        for toolset in ('classic', 'code'):
            tools = {t['name']: t for t in mcp_tools.listing(toolset)}
            props = tools['plan']['inputSchema']['properties']
            self.assertEqual(set(props), {'rules', 'orders', 'drop', 'undo', 'first', 'hold', 'handshake', 'sync',
                                          'now', 'resync'}, toolset)

    def test_plan_description_within_3500(self):
        class Rule:
            required = ('mix',)

            def __init__(self, fn):
                self.fn, self.settings = fn, {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'mix': None}

        def fill(view, ask, cfg, memo):
            """Sends each idle Citizen to a free place at a farm, camp or mine, by share."""

        real = plantool.description()
        self.assertLessEqual(len(real), 3500)
        self.assertIn('budget', real)
        self.assertIn(real, [t['description'] for t in mcp_tools.listing('code')])
        for part in ('handshake', 'plan({})', 'resync', 'OUT OF SYNC', 'after', 'within', 'take', 'count, job, city, '
                     'type, near', 'army'):
            self.assertIn(part, real)
        for verb in ('move', 'build', 'train', 'research', 'use'):
            self.assertIn(verb, real)
        self.assertIn('no other rules yet', plantool.description({}))
        full = plantool.description({name: Rule(fill) for name in self.PACK})
        for name in self.PACK:
            self.assertIn('\n- %s (' % name, full)
        self.assertIn('mix (must be set)', full)
        self.assertIn('Sends each idle Citizen', full)
        self.assertNotIn('no other rules yet', full)

    def test_a_full_pack_still_fits(self):
        """The spec's pack with its settings and a line of 50 characters each stays within the limit."""
        settings = {'citizens': {'to': 30}, 'work': {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'farms': 5,
                                                     'camps': 2},
                    'scholars': {'per': 7}, 'caravans': {}, 'merchants': {}, 'trade': {'sell_above': None,
                                                                                       'buy_below': None},
                    'buildings': {'types': None, 'cities': None}, 'towers': {'per': 1}, 'repair': {},
                    'research': {'order': ['science', 'commerce', 'civic', 'military'], 'ages': True},
                    'upgrades': {'skip': None}, 'pop-cap': {'margin': 8},
                    'army': {'mix': None, 'to': 20, 'rally': None, 'group': None}, 'scout': {}}

        class Rule:
            required = ()

            def __init__(self, values):
                self.settings = values

                def fn():
                    pass
                fn.__doc__ = 'x' * 50
                self.fn = fn
        self.assertEqual(list(settings), self.PACK)
        self.assertLessEqual(len(plantool.description({n: Rule(v) for n, v in settings.items()})), 3500)

    def test_the_description_follows_the_pack(self):
        with mock.patch.object(planops, 'plan_rules', lambda: {'caravans': None}):
            self.assertIn('\n- caravans', plantool.description())

    def test_hidden_arguments_are_not_the_agents(self):
        r = call('plan', {'got': 3})['result']
        self.assertTrue(r['isError'])
        self.assertIn('unknown argument: got', r['content'][0]['text'])


class PlanCliTest(unittest.TestCase):
    def run_cli(self, argv, stdin='', replies=()):
        fake, out = Daemon(*replies), io.StringIO()
        with mock.patch.object(rondbg, 'request', fake), mock.patch.object(rondbg, 'utf8_stdio'), \
                mock.patch.object(sys, 'stdin', io.StringIO(stdin)), mock.patch.object(sys, 'stdout', out):
            code = rondbg.main(argv)
        return code, out.getvalue().splitlines(), fake

    def test_plan_cli_json(self):
        rondbg.PLAN_GOT.unlink(missing_ok=True)
        self.addCleanup(rondbg.PLAN_GOT.unlink, missing_ok=True)
        lines = ['line %d' % i for i in range(40)]
        code, out, fake = self.run_cli(['plan', '--json', '{"now": true}'], replies=[pending(1),
                                                                                    said(*lines, call=1)])
        self.assertEqual((code, out), (0, lines))                   # no cut at --max
        self.assertEqual((fake.sent[0]['now'], fake.sent[1]['cont']), (True, True))
        self.assertNotIn('_source', fake.sent[0])
        code, out, fake = self.run_cli(['plan', '--json', '-'], '\ufeff{"drop": ["orders", 4]}',
                                       [said('ok', call=2)])
        self.assertEqual((fake.sent[0]['drop'], fake.sent[0]['got']), (['orders', 4], 1))   # the last run's answer
        code, out, fake = self.run_cli(['plan'], replies=[said('ok', call=3)])
        self.assertEqual((code, fake.sent[0]['got']), (0, 2))

    def test_plan_cli_refuses_what_is_no_argument(self):
        for bad in ('not json', '[1]', '{"got": 1}'):
            with self.assertRaises(SystemExit, msg=bad) as e:
                self.run_cli(['plan', '--json', bad], replies=[said('ok')])
            self.assertTrue(str(e.exception.code).startswith('error: '), bad)


if __name__ == '__main__':
    unittest.main()
