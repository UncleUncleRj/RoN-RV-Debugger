import io
import json
import queue
import re
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import codedeps  # noqa: E402
import guides  # noqa: E402
import mcp_server  # noqa: E402
import mcp_tools  # noqa: E402
import orders  # noqa: E402
import ordertargets  # noqa: E402
import plan  # noqa: E402
import planclient  # noqa: E402
import planops  # noqa: E402
import plantool  # noqa: E402
import planwords  # noqa: E402
import rondbg  # noqa: E402
from _order_fixtures import ME, world  # noqa: E402
from orders import VERBS_ALL  # noqa: E402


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
        self.assertEqual(len(names), 71)
        self.assertNotIn('run_code', names)
        self.assertIn('api_reference', names)        # the play guides need no Code Mode

    def test_classic_when_deps_missing(self):
        self.assertEqual(self.toolset({}, deps_ok=False), 'classic')
        self.assertEqual(self.toolset({'RVDBG_TOOLS': 'player'}, deps_ok=False), 'classic')

    def test_instructions_name_every_tool(self):
        with mock.patch.object(mcp_server, 'TOOLSET', 'code'):
            rep = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}})
        text = rep['result']['instructions']
        for name in mcp_tools.CODE_VISIBLE:
            self.assertIn(name, text)
        self.assertNotIn('api_reference first', text)
        for words in ('handshake gives their list', '(name)', '(guide, find)'):
            self.assertIn(words, text)

    def test_the_toolset_of_a_player(self):
        self.assertEqual(self.toolset({'RVDBG_TOOLS': 'player'}), 'player')
        self.assertEqual(self.toolset({'RVDBG_TOOLS': 'zzz'}), 'code')
        with mock.patch.object(mcp_server, 'TOOLSET', 'player'):
            self.assertEqual(list_names(), list(mcp_tools.CODE_VISIBLE))
            r = mcp_server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'})['result']
        self.assertEqual(r['instructions'], mcp_server.PLAYER_INSTRUCTIONS)
        self.assertIn('MESSAGE FROM THE USER', r['instructions'])

    def test_classic_when_deps_probe_raises(self):
        with mock.patch.dict(mcp_server.os.environ, {}, clear=False), \
                mock.patch.object(codedeps, 'status', side_effect=OSError('bad dll')), \
                mock.patch.object(mcp_server, 'log') as log:
            mcp_server.os.environ.pop('RVDBG_TOOLS', None)
            self.assertEqual(mcp_server._toolset(), 'classic')
        self.assertIn('bad dll', log.call_args[0][0])

    def test_listing_size(self):
        others = [t for t in mcp_tools.listing('code') if t['name'] != 'plan']  # plan's description has its own
        self.assertLess(len(json.dumps(others)), 5000)


class PlayerListingTest(unittest.TestCase):
    """The short listing of a stand-alone player, which reads it again on every reply."""

    def test_its_size(self):
        size = sum(len(t['description']) + len(json.dumps(t['inputSchema'], ensure_ascii=False))
                   for t in mcp_tools.listing('player'))
        self.assertLessEqual(size, 5500)
        self.assertLessEqual(len(mcp_server.PLAYER_INSTRUCTIONS), 300)

    def test_it_takes_the_same_calls(self):
        def calls(toolset):
            return {t['name']: dict(t['inputSchema'], properties={
                name: {k: v for k, v in spec.items() if k != 'description'}
                for name, spec in t['inputSchema']['properties'].items()}) for t in mcp_tools.listing(toolset)}
        self.assertEqual(calls('player'), calls('code'))

    def test_every_short_text_has_its_place(self):
        for name, (_description, texts) in mcp_tools.PLAYER_TEXT.items():
            self.assertIn(name, mcp_tools.CODE_VISIBLE)
            self.assertLessEqual(set(texts), set(mcp_tools.BY_NAME[name]['inputSchema']['properties']), name)

    def test_the_other_listings_keep_the_long_texts(self):
        mcp_tools.listing('player')
        look = next(t for t in mcp_tools.listing('code') if t['name'] == 'look')
        self.assertIn('Tokens follow pixels', look['inputSchema']['properties']['width']['description'])

    def test_the_rules_are_left_to_api_reference(self):
        import codeops
        short = next(t['description'] for t in mcp_tools.listing('player') if t['name'] == 'plan')
        self.assertIn('api_reference({name: "plan"})', short)
        for deps in ((True, ''), (False, 'no V8')):         # the classic tools answer it too
            with mock.patch.object(codedeps, 'status', return_value=deps):
                full, = codeops.CodeOps().op_api_reference(name='plan')['lines']
        for name in planops.plan_rules():
            self.assertNotRegex(short, r'(?m)^- %s\b' % re.escape(name))
            self.assertRegex(full, r'(?m)^- %s\b' % re.escape(name))
        self.assertNotIn('Rarer verbs', short)
        self.assertIn('Rarer verbs', full)

    def test_the_short_text_keeps_the_rest_of_the_full_one(self):
        short = plantool.description(short=True).split('\n')
        full = plantool.description().split('\n')
        self.assertEqual([line for line in short if line not in full], [plantool._SHORT_RULES])
        for start in plantool.GROUP_NAMES + ('Answers', 'Army', 'On any order', 'take', 'Refused on Play-by-LMH.'):
            self.assertTrue(any(line.startswith(start) for line in short), start)


class CodeModeCallTest(DaemonCase):
    TOOLSET = 'code'

    def setUp(self):
        p = mock.patch.object(mcp_server, 'TOOLSET', self.TOOLSET)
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
        fake = self.patched({'api_reference': {'ok': True, 'data': {'lines': ['game.start()']}}})
        with mock.patch.object(guides, 'folder', return_value='C:/agent'):
            call('api_reference')
            call('api_reference', {'name': 'units.roster', 'guide': 'keys', 'find': 'oil'})
        self.assertEqual([(op, args) for op, args, _ in fake.sent], [
            ('api_reference', {'guides': 'C:/agent', '_source': 'mcp'}),
            ('api_reference', {'name': 'units.roster', 'guide': 'keys', 'find': 'oil', 'guides': 'C:/agent',
                               '_source': 'mcp'})])

    def test_the_guides_folder_is_not_the_agents(self):
        fake = self.patched({})
        for name in ('api_reference', 'plan'):
            r = call(name, {'guides': 'C:/other'})['result']
            self.assertTrue(r['isError'])
            self.assertIn('unknown argument: guides', r['content'][0]['text'])
        self.assertEqual(fake.sent, [])

    def test_other_tools_get_no_guides_folder(self):
        fake = self.patched({'status': {'ok': True, 'data': {'lines': ['daemon']}}})
        call('status')
        self.assertNotIn('guides', fake.sent[0][1])

    def test_api_reference_costs_little_in_the_listing(self):
        tool = mcp_tools.BY_NAME['api_reference']
        self.assertLess(len(tool['description']), 400)
        self.assertEqual(set(tool['inputSchema']['properties']), {'name', 'guide', 'find'})

    def test_code_mode_refuses_hidden_tool(self):
        rep = call('click', {'x': 1, 'y': 2})
        self.assertEqual(rep['error']['message'], 'unknown tool: click')

    def test_visible_tools_still_callable(self):
        self.patched({'status': {'ok': True, 'data': {'lines': ['daemon']}}})
        self.assertFalse(call('status')['result']['isError'])


def said(*lines, call=1):
    return {'ok': True, 'data': {'lines': list(lines), 'call': call}}


def pending(call=1):
    return {'ok': True, 'data': {'pending': True, 'call': call}}


class PlayerModeCallTest(CodeModeCallTest):
    """The same calls with a player's listing."""
    TOOLSET = 'player'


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
    def test_every_slice_names_the_guides_folder(self):
        fake = self.daemon(pending(4), said('REPORT 2, 1:00 to 2:00', call=4), said('ok', call=5))
        with mock.patch.object(guides, 'folder', return_value='C:/agent'):
            self.plan({'now': True})
            self.plan()
        self.assertEqual([r['guides'] for r in fake.sent], ['C:/agent'] * 3)
        self.assertEqual((fake.sent[1]['cont'], fake.sent[1]['call'], fake.sent[2]['got']), (True, 4, 4))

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

    def test_cancelled_before_it_began_sends_nothing(self):
        """Cancelled while it waited its turn: its orders must not go in."""
        fake = self.daemon(said('one', call=1))
        self.assertIsNone(self.client.call(lambda a, t: fake('plan', a, t), {'hold': True}, stopped=lambda: True))
        self.assertEqual(fake.sent, [])

    def test_parallel_first_calls_start_one_daemon(self):
        import time
        started, go = [], threading.Event()

        def ensure():
            started.append(1)
            go.wait(1)
            time.sleep(0.05)
            return mock.MagicMock()
        with mock.patch.object(mcp_server.rondbg, 'ensure_daemon', ensure), \
                mock.patch.object(mcp_server, '_daemon_checked', False):
            threads = [threading.Thread(target=mcp_server._ensure_daemon) for _ in range(3)]
            for th in threads:
                th.start()
            go.set()
            for th in threads:
                th.join(5)
        self.assertEqual(len(started), 1)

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
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line
            self.lines.task_done()          # the reader has dealt with it once it asks for the next

    def read(self):
        """Waits until the server's reader has dealt with every line sent."""
        self.lines.join()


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
        feed.read()                                 # the call itself runs on main(): no ping would be answered
        go.set()
        feed.call(2, 'plan')
        while out.next()['id'] != 2:
            pass
        self.assertNotIn('got', fake.sent[1])


class PlanToolTest(unittest.TestCase):
    def test_plan_in_both_toolsets(self):
        for toolset in ('classic', 'code'):
            tools = {t['name']: t for t in mcp_tools.listing(toolset)}
            props = tools['plan']['inputSchema']['properties']
            self.assertEqual(set(props), {'rules', 'orders', 'drop', 'undo', 'first', 'hold', 'handshake', 'sync',
                                          'now', 'resync', 'reply', 'to', 'check', 'lesson', 'notes'}, toolset)

    ANSWERS = ('refused:', 'went in:', 'no report yet', 'NO HANDSHAKE', 'HANDSHAKE ENDED', 'a message for you',
               'OUT OF SYNC')

    # the pack of the design (docs/standing-orders.md, "The pack") with its settings; budget comes on top
    SETTINGS = {'citizens': {'to': 30}, 'work': {'share': {'food': 3, 'timber': 3, 'metal': 2}, 'farms': 5,
                                                 'camps': 2},
                'scholars': {'per': 7}, 'caravans': {}, 'merchants': {},
                'trade': {'sell_above': None, 'buy_below': None}, 'buildings': {'types': None, 'cities': None},
                'towers': {'per': 1}, 'repair': {},
                'research': {'order': ['science', 'commerce', 'civic', 'military'], 'ages': True},
                'upgrades': {'skip': None}, 'pop-cap': {'margin': 8},
                'army': {'mix': None, 'to': None, 'rally': None, 'group': None}, 'scout': {}}

    def fake_pack(self):
        class Rule:
            def __init__(self, name, settings):
                self.settings, self.required = settings, ('mix',) if name == 'army' else ()

                def fn(view, ask, cfg, memo):
                    pass
                fn.__doc__ = 'Sends idle Citizens to free places, by share.'.ljust(60, '.')
                self.fn = fn
        return {name: Rule(name, values) for name, values in self.SETTINGS.items()}

    def test_plan_description_length(self):
        bare = plantool.description({})
        self.assertLessEqual(len(bare), 3100)
        self.assertIn('no other rules yet', bare)
        full = plantool.description(self.fake_pack())                   # 15 rules with budget
        self.assertLessEqual(len(full), 4800)
        self.assertLessEqual(len(plantool.description()), 5000)        # 20 rules with budget
        self.assertNotIn('no other rules yet', full)
        for name in self.SETTINGS:
            self.assertRegex(full, '\n- %s[ :]' % re.escape(name))
        self.assertIn('mix (must be set)', full)
        self.assertIn('Sends idle Citizens', full)
        self.assertIn(plantool.description(), [t['description'] for t in mcp_tools.listing('code')])

    def test_each_rule_is_told_in_whole_sentences(self):
        lines = plantool.description().split('\n')
        start_at = lines.index('Rules:') + 1
        rules = [line for line in lines[start_at:] if line.startswith('- ')]
        self.assertEqual(len(rules), len(planops.plan_rules()) + 2)       # and budget and custom
        self.assertEqual([line for line in rules if not line.endswith('.')], [])
        for constant in ('REPAIRERS', 'QUEUED'):                    # names of the code mean nothing to the agent
            self.assertNotIn(constant, '\n'.join(rules))

    def test_it_says_how_long_an_order_waits(self):
        line, = [ln for ln in plantool.description({}).split('\n') if 'within (' in ln]
        self.assertIn('waits up to 600 s for its price, %d s for anything else' % planwords.WITHIN_S, line)

    def test_it_says_that_a_missing_price_is_collected(self):
        text = plantool.description({})
        self.assertIn('The engine collects what its price lacks', text)
        self.assertIn('collect {amounts: {metal: 300}} (until the stock holds +10%, kept for the order after it)',
                      text)

    def test_it_says_what_each_answer_asks_of_the_agent(self):
        lines = plantool.description({}).split('\n')
        start_at = lines.index('Answers:') + 1
        answers = lines[start_at:lines.index('', start_at)]
        for start in self.ANSWERS:
            self.assertTrue(any(start in line for line in answers), start)
        self.assertIn('once per player and match', plantool.description({}).lower())

    def test_it_says_when_plan_answers_at_once(self):
        text = plantool.description({})
        went, = [line for line in text.split('\n') if 'went in:' in line]
        self.assertIn('at once', went)
        self.assertIn('plan({}) to sleep', went)

    def test_it_says_who_builds(self):
        group, = [line for line in plantool.description({}).split('\n') if line.startswith("Citizens' work")]
        self.assertIn('no ids needed', group)
        self.assertIn('{target} (joins that site)', group)

    def shown(self):
        """The description's order lines: {verb: the field sets it names}."""
        out = {}
        for line in plantool.description({}).split('\n'):
            group, _, items = line.partition(': ')
            if group not in plantool.GROUP_NAMES:
                continue
            for item in items.split(' | '):
                verb, _, rest = item.partition(' ')
                out[verb] = [frozenset(f.split(':')[0].strip() for f in found.split(', '))
                             for found in re.findall(r'\{([^}]*)\}', re.sub(r'\([^)]*\)', '', rest))] or [frozenset()]
        return out

    def test_every_verb_is_named_once(self):
        lines = plantool.description({}).split('\n')
        rare, = [line for line in lines if line.startswith('Rarer verbs')]
        self.assertIn('api_reference', rare)
        named = rare.rpartition(': ')[2].rstrip('.').split(', ')
        self.assertEqual(sorted(named + list(self.shown())), sorted((*VERBS_ALL, *planwords.SITE_VERBS, planwords.COLLECT)))
        for verb in ('move', 'attack', 'gather', 'build', 'repair', 'train', 'research', 'use', 'garrison'):
            self.assertIn(verb, self.shown())
        for verb in ('rename', 'signal', 'rotate', 'about-face', 'formation'):
            self.assertIn(verb, named)

    def test_the_fields_shown_are_what_the_engine_takes(self):
        """Each verb with the fields the description gives it is an order the engine plans; without them it is not."""
        values = {'x': 30, 'y': 30, 'type': None, 'target': None, 'count': 2, 'slot': 0, 'stance': 'hold-fire',
                  'button': 'upgrade Phalanx', 'city': 'Boston'}
        ids = {'move': [1], 'attack': [1], 'patrol': [1], 'guard': [1], 'garrison': [1], 'halt': [1], 'stance': [1],
               'gather': [3], 'build': [3], 'repair': [3], 'train': [2000], 'research': [2000], 'rally': [2000],
               'eject': [2000], 'unqueue': [2000], 'use': [2000], 'disband': [1], 'come-out': [1]}
        own = {'guard': 2, 'garrison': 2000, 'gather': 2001, 'repair': 2002, 'build': 2002}
        shown = self.shown()
        for verb in planwords.SITE_VERBS:       # the list's own: no order of the game's
            self.assertEqual(shown.pop(verb), [{'target'}])
            self.assertEqual(planwords.read_entry({'verb': verb, 'target': 2002})[3], '')
            self.assertNotEqual(planwords.read_entry({'verb': verb})[3], '')
        self.assertEqual(shown.pop(planwords.COLLECT), [{'amounts'}])       # and so is this one
        self.assertEqual(planwords.read_entry({'verb': 'collect', 'amounts': {'metal': 300}})[3], '')
        self.assertEqual(set(shown), set(ids))
        for verb, field_sets in shown.items():
            for fields in field_sets:
                self.assertLessEqual(fields, planwords.ORDER_KEYS, verb)
                order = {'verb': verb, 'ids': ids[verb]}
                for name in fields:
                    order[name] = 20 if verb == 'gather' and name in ('x', 'y') else values[name]    # the Farm
                if 'target' in fields:
                    order['target'] = '2:5' if verb == 'attack' else own[verb]
                if 'type' in fields:
                    order['type'] = {'train': 'Hoplite', 'research': 'Bronze Working'}.get(verb, 'Barracks')
                args, _after, _within, why = planwords.read_entry(order)
                self.assertEqual(why, '', order)
                if verb in ('use', 'come-out', 'disband'):
                    continue                    # a button's plan, and reads of the object: test_wire_units
                if 'city' in args:              # the list turns a city into a site
                    args = dict(args, x=30, y=30)
                    del args['city']
                w = world(seen={(2, 5)})
                if verb == 'build' and 'target' in args:
                    w.objects[(ME, 2002)] = dict(w.objects[(ME, 2002)], built=False)
                self.assertTrue(orders.plan(verb, ME, args, w), order)
                bare = {'verb': verb, 'ids': ids[verb]}
                if fields:
                    with self.assertRaises(ValueError, msg=(verb, fields)):
                        if verb == 'unqueue':
                            raise ValueError('a slot defaults to the front')
                        orders.plan(verb, ME, bare, world())

    def test_ids_as_the_report_shows_them(self):
        args, _after, _within, why = planwords.read_entry({'verb': 'attack', 'ids': ['#1', '#2'], 'target': '2:#5'})
        self.assertEqual((why, args['ids'], args['target']), ('', ['1', '2'], '2:5'))
        self.assertEqual(planwords.ids_of(args), [1, 2])
        args = planwords.read_entry({'verb': 'halt', 'ids': '#1, #3'})[0]
        self.assertEqual(planwords.ids_of(args), [1, 3])
        self.assertEqual(ordertargets.refs('#1 2:#5', ME), [(ME, 1), (2, 5)])
        self.assertEqual(ordertargets.target_of({'target': '#2001'}, ME), (ME, 2001))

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

    def test_got_is_saved_once_the_lines_are_printed(self):
        rondbg.PLAN_GOT.unlink(missing_ok=True)

        class Broken(io.StringIO):
            def write(self, text):
                raise OSError('the pipe is gone')
        with mock.patch.object(rondbg, 'request', Daemon(said('one', call=1))), \
                mock.patch.object(rondbg, 'utf8_stdio'), mock.patch.object(sys, 'stdout', Broken()):
            with self.assertRaises(OSError):
                rondbg.main(['plan'])
        self.assertFalse(rondbg.PLAN_GOT.exists())

    def test_plan_cli_refuses_what_is_no_argument(self):
        for bad in ('not json', '[1]', '{"got": 1}'):
            with self.assertRaises(SystemExit, msg=bad) as e:
                self.run_cli(['plan', '--json', bad], replies=[said('ok')])
            self.assertTrue(str(e.exception.code).startswith('error: '), bad)


if __name__ == '__main__':
    unittest.main()
