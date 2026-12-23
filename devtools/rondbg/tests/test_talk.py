"""Talking with the agent (inbox, viewer routes), the match controls, and the play helpers added with them:
key names, interface changes after input, zoom rectangles, the crop request."""
import io
import json
import os
import sys
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import rondbg  # noqa: E402
import talk  # noqa: E402
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from framebuf import FrameReader  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
from interfaceops import InterfaceOps, key_text  # noqa: E402
from lookops import LookOps  # noqa: E402
from rondbg import format_reply  # noqa: E402
from symbols import Symbols  # noqa: E402
from talk import Inbox, message_lines, reminder_lines  # noqa: E402
from viewer import ViewerServer  # noqa: E402

S = Symbols.load(MAP)
P = PdbTypes.load(PDB)


class InboxTest(unittest.TestCase):
    def test_waiting_takes_no_lock(self):
        box = Inbox()
        self.assertFalse(box.waiting())
        box.post('hello')
        with box.cond:
            t = threading.Thread(target=lambda: got.append(box.waiting()))
            got = []
            t.start()
            t.join(5)
        self.assertEqual(got, [True])
        box.take()
        self.assertFalse(box.waiting())

    def test_post_take_peek(self):
        box = Inbox()
        box.post('  Build   a church ', frame=150)
        self.assertEqual([m['text'] for m in box.unread()], ['Build a church'])
        got = box.take()
        self.assertEqual(got[0]['frame'], 150)
        self.assertEqual(box.take(), [])
        self.assertRaises(ValueError, box.post, '   ')

    def test_wait_wakes_on_a_message(self):
        box = Inbox()
        threading.Timer(0.2, lambda: box.post('Press Esc')).start()
        t0 = time.time()
        got = box.take(wait=5)
        self.assertEqual(got[0]['text'], 'Press Esc')
        self.assertLess(time.time() - t0, 3)
        self.assertEqual(box.take(wait=0.1), [])

    def test_lines(self):
        lines = message_lines([{'kind': 'say', 'text': 'hi', 'frame': 900}, {'kind': 'end', 'text': 'x', 'frame': None}])
        self.assertEqual(lines[0], 'MESSAGE FROM THE USER (viewer, game time 1:00): hi')
        self.assertTrue(lines[1].startswith('THE USER ENDED THE GAME (viewer)'))

    def test_you_and_menu_lines(self):
        lines = message_lines([{'kind': 'you', 'text': 'a', 'frame': None}, {'kind': 'menu', 'text': 'b', 'frame': None}])
        self.assertEqual(lines[0], "THE USER'S OWN GAME (YOU PLAY) (viewer): a")
        self.assertEqual(lines[1], 'THE USER STARTED THE GAME AT ITS MAIN MENU (viewer): b')


    def test_severe_kind_wakes_and_needs_no_answer(self):
        # docs/debug-sessions.md "The agent's guess": a severe problem's line wakes inbox --wait, reaches the agent as
        # it is (no viewer heading) and asks no answer
        text = ('SEVERE PROBLEM #1: error: Out of memory at 03:07; folder C:\\runs\\r\\incidents\\01-03.07-error; '
                'read it with debug.incident({n: 1}), write your guess with debug.incident({n: 1, guess: "..."}) (or as '
                'guess.md there)')
        box = Inbox()
        threading.Timer(0.2, lambda: box.post(text, kind='severe', frame=2805)).start()
        t0 = time.time()
        got = box.take(wait=5)
        self.assertLess(time.time() - t0, 3)
        self.assertEqual([m['kind'] for m in got], ['severe'])
        self.assertEqual(message_lines(got), [text])
        self.assertEqual(box.states(), [{'n': 1, 'kind': 'severe', 'state': 'no-answer-needed'}])
        self.assertEqual(box.pending(), [])
        d = Daemon(sym=S, types=P)
        d.inbox.post(text, kind='severe')
        self.assertEqual(d.handle({'op': 'status'})['messages'], [text])
        self.assertNotIn('messages', d.handle({'op': 'status'}))      # never a "Please respond" reminder


class SevereMarkTest(unittest.TestCase):
    """The severe mark (op mark with severe) and the agent's message about a severe problem (IncidentOps._tell_severe),
    through a real Recorder of the session."""

    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp(prefix='severe-'))
        self.run = self.tmp / 'runs' / '2026-12-08-001'
        self.run.mkdir(parents=True)
        self.d = Daemon(sym=S, types=P)
        self.rec = None

    def tearDown(self):
        import shutil
        if self.rec is not None and self.rec.ended is None:
            self.rec.finish('test over')
        shutil.rmtree(self.tmp, ignore_errors=True)

    def recorder(self, **kw):
        import commands
        import youplay
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from _recorder_fixtures import Clock, FakeShots
        args = dict(clock=Clock(), shots=FakeShots(), say=lambda t: None, decoder=commands.Decoder(), type_name=str,
                    plugin_logs={}, crash_dir=None, status_line=lambda: None, background=False, player='agent',
                    on_severe=self.d._on_severe, match_text=lambda: 'Match: Quick Battle\r\n',
                    installed_text=lambda: 'Plugins\r\n', free_bytes=lambda p: 100 * 2 ** 30)
        args.update(kw)
        self.rec = youplay.Recorder(self.run, **args)
        self.rec.start('a test match')
        self.rec.on_event({'type': 'you', 'kind': 'match', 'frame': 45, 'on': True})
        self.d.recorder = self.rec
        return self.rec

    def test_mark_severe_opens_incident(self):
        rec = self.recorder()
        rep = self.d.handle({'op': 'mark', 'args': {'severe': True}})        # the agent's tool, when the person asks
        self.assertTrue(rep['ok'], rep.get('error'))
        inc = rec.book.incidents[0]
        self.assertEqual((inc.n, inc.kind, inc.text), (1, 'mark', 'severe mark: marked by the agent'))
        self.assertIn('saved in ' + inc.folder, rep['data']['lines'])
        text = (inc.path / 'incident.txt').read_text(encoding='utf-8')
        self.assertRegex(text, r'dump\.txt +not made \(the game had ended\)')        # the dump came first
        self.assertIn('Guess: no agent guess yet', text)
        # the agent's message: after the files and the dump, in the reply that made it
        self.assertIn('SEVERE PROBLEM #1: mark: severe mark: marked by the agent at 00:03; folder %s; read it with '
                      'debug.incident({n: 1}), write your guess with debug.incident({n: 1, guess: "..."}) (or as '
                      'guess.md there)' % inc.path, rep['messages'])
        self.assertEqual(self.d.inbox.pending(), [])
        # the person's Severe mark button and the severe mark key; an ordinary mark stays ordinary
        self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'severe': True}})
        self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'via': 'key', 'severe': True}})
        self.d.handle({'op': 'mark', 'args': {'_source': 'viewer'}})
        self.assertEqual([i.text for i in rec.book.incidents],
                         ['severe mark: marked by the agent', 'severe mark: marked by the person (button)',
                          'severe mark: marked by the person (key)'])
        # guess.md written: the Recorder's tick turns incident.txt's guess line
        (inc.path / 'guess.md').write_text('# What happened\r\n', encoding='utf-8')
        rec.tick()
        self.assertIn('Guess: written (guess.md)', (inc.path / 'incident.txt').read_text(encoding='utf-8'))
        # the MCP tool takes severe
        import mcp_tools
        tool = next(t for t in mcp_tools.TOOLS if t['name'] == 'mark')
        self.assertEqual(tool['inputSchema']['properties']['severe']['type'], 'boolean')
        import rules
        self.assertIsNone(rules.you_refusal('mark', {'severe': True}))       # allowed in a You game too

    def test_no_agent_message_past_the_cap(self):
        # past the session's incident cap the folder holds incident.txt only, the agent is not messaged
        rec = self.recorder()
        rec.book.max_incidents = 1
        self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'severe': True}})
        rep = self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'severe': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        first, second = rec.book.incidents
        told = [m['text'] for m in self.d.inbox.unread()]
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0].startswith('SEVERE PROBLEM #1: mark: '), told)
        self.assertIn('Guess: no agent guess (limit)', (second.path / 'incident.txt').read_text(encoding='utf-8'))
        self.assertIn('Guess: no agent guess yet', (first.path / 'incident.txt').read_text(encoding='utf-8'))
        self.assertEqual(sorted(p.name for p in second.path.iterdir()), ['incident.txt'])

    def test_agent_told_under_the_cap_when_the_dump_limit_skipped_it(self):
        # the dump-size limit (or low disk) leaves incident 1 with incident.txt only; it is under the 20-incident
        # cap, so the agent is told all the same (it keys on the incident count, not on the dump)
        rec = self.recorder()
        rec.book.add_dump_bytes(rec.book.max_dump_bytes)
        rep = self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'severe': True}})
        self.assertTrue(rep['ok'], rep.get('error'))
        inc = rec.book.incidents[0]
        self.assertEqual(inc.capped, 'limit')
        told = [m['text'] for m in self.d.inbox.unread()]
        self.assertEqual(len(told), 1)
        self.assertTrue(told[0].startswith('SEVERE PROBLEM #1: mark: '), told)
        self.assertIn('Guess: no agent guess yet', (inc.path / 'incident.txt').read_text(encoding='utf-8'))


    def test_debug_status(self):
        # docs/debug-sessions.md "The window": the toolbar's debug status, from the session's Recorder (no game call)
        rep = self.d.handle({'op': 'debug_status'})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data'], {'mode': 'single', 'problems': 0, 'recent': [], 'severe': 0, 'last': None,
                                       'folder': ''})
        rec = self.recorder()
        self.d.handle({'op': 'mark', 'args': {'_source': 'viewer', 'severe': True}})
        rec.mp = True
        got = self.d.handle({'op': 'debug_status'})['data']
        inc = rec.book.incidents[0]
        self.assertEqual((got['mode'], got['severe'], got['folder']), ('multiplayer', 1, str(self.run)))
        self.assertGreaterEqual(got['problems'], 1)
        # the problem lines behind the count reach the window too (the severe one among them), each with its time
        self.assertTrue(got['recent'] and len(got['recent']) <= got['problems'], got['recent'])
        self.assertEqual(got['recent'][-1]['kind'], 'severe')
        self.assertEqual(set(got['recent'][-1]), {'at', 'kind', 'text', 'n'})
        self.assertEqual(got['last'], {'kind': 'mark', 'text': 'severe mark: marked by the person (button)',
                                       'folder': str(inc.path), 'at': '00:03'})
        import rules
        self.assertIsNone(rules.you_refusal('debug_status'))


class DaemonTalkTest(unittest.TestCase):
    def test_messages_reach_the_agent_once(self):
        d = Daemon(sym=S, types=P)
        rep = d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'Build a church'}})
        self.assertTrue(rep['ok'])
        self.assertNotIn('messages', rep)               # the viewer's own request does not take it
        rep = d.handle({'op': 'status'})
        self.assertEqual(rep['messages'], ['MESSAGE FROM THE USER #1 (viewer): Build a church'])
        # delivered once; until the agent replies, a reminder names it by number, with the text only the first time
        # (a stopped background wait may have taken it and printed it to nobody)
        self.assertEqual(d.handle({'op': 'status'})['messages'],
                         ['Please respond to message #1 (reply --to 1)', 'Message #1 said: Build a church'])
        self.assertEqual(d.handle({'op': 'status'})['messages'], ['Please respond to message #1 (reply --to 1)'])
        self.assertNotIn('messages', d.handle({'op': 'reply', 'args': {'text': 'On it'}}))
        self.assertNotIn('messages', d.handle({'op': 'status'}))
        out = format_reply({'ok': False, 'error': 'boom', 'messages': ['M']})
        self.assertEqual(out, ['error: boom', 'M'])

    def test_buttons_need_no_answer(self):
        d = Daemon(sym=S, types=P)
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'kind': 'pause', 'text': 'Pressed Pause'}})
        self.assertEqual(len(d.handle({'op': 'status'})['messages']), 1)
        self.assertNotIn('messages', d.handle({'op': 'status'}))

    def test_reply_to_one_message(self):
        d = Daemon(sym=S, types=P)
        for t in ('Scout the east', 'Build a farm'):
            d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': t}})
        d.handle({'op': 'status'})                       # both delivered
        self.assertIn('messages #1, #2', d.handle({'op': 'status'})['messages'][0])
        rep = d.handle({'op': 'reply', 'args': {'text': 'Scouting', 'to': '#1'}})
        self.assertEqual(rep['data']['answered'], [1])
        self.assertIn('still to answer: #2', rep['data']['lines'])
        self.assertEqual(d.handle({'op': 'status'})['messages'], ['Please respond to message #2 (reply --to 2)'])
        self.assertFalse(d.handle({'op': 'reply', 'args': {'text': 'x', 'to': '7'}})['ok'])
        d.handle({'op': 'reply', 'args': {'text': 'Farm going up', 'to': [2]}})
        self.assertEqual(d.inbox.pending(), [])

    def test_reply_to_the_play_check(self):
        import playcheck
        d = Daemon(sym=S, types=P)
        rep = d.handle({'op': 'reply', 'args': {'text': 'Sending a Merchant', 'check': True}})
        self.assertFalse(rep['ok'])                      # no game, no check yet
        self.assertIn('no play check', rep['error'])
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'Scout the east'}})
        d.handle({'op': 'inbox'})                        # #1 read, not answered
        tr = playcheck.Tracker()
        tr.block(120, [{'rule': 'C4', 'key': ('C4',), 'once': False, 'short': '1 idle Citizen', 'text': 'x'}])
        game = types.SimpleNamespace(rpc=types.SimpleNamespace(status=lambda: {'playing': True, 'frame': 1800}),
                                     alive=lambda: True)
        with mock.patch.object(d, 'game', game, create=True), \
                mock.patch.object(d, '_match_key', lambda g: ('k',)):
            d._playcheck = (('k',), tr)
            msgs = d.handle({'op': 'inbox', 'args': {'peek': True}})['messages']
            self.assertIn('Please answer the play check at 2:00', msgs[-1])
            rep = d.handle({'op': 'reply', 'args': {'text': 'Sending a Merchant', 'check': True}})
            self.assertTrue(rep['ok'], rep)
            self.assertIn('answers the play check at 2:00', rep['data']['lines'])
            self.assertEqual(d.actions.last['args'], {'text': 'Sending a Merchant', 'check': '2:00'})
            self.assertEqual([m['id'] for m in d.inbox.pending()], [1])     # the message still waits
            msgs = d.handle({'op': 'inbox', 'args': {'peek': True}})['messages']
            self.assertFalse(any('play check' in m for m in msgs))

    def test_inbox_takes_without_an_echo(self):
        d = Daemon(sym=S, types=P)
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'Scout the east'}})
        rep = d.handle({'op': 'inbox'})                  # delivered here: no reminder in the same reply
        self.assertEqual(len(rep['data']['messages']), 1)
        self.assertNotIn('messages', rep)
        self.assertIn('Please respond to message #1', d.handle({'op': 'inbox'})['messages'][0])
        self.assertEqual(len(d.inbox.pending()), 1)
        d.handle({'op': 'reply', 'args': {'text': 'Sending the Scout'}})
        self.assertEqual(d.inbox.pending(), [])

    def test_a_wait_whose_shell_is_gone_takes_nothing(self):
        import subprocess
        import winproc
        self.assertEqual(winproc.ancestors(os.getpid(), 1), [os.getppid()])
        d = Daemon(sym=S, types=P)
        shell = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        try:
            threading.Timer(0.3, shell.kill).start()
            threading.Timer(0.8, lambda: d.inbox.post('learn: queue buildings')).start()
            t0 = time.time()
            rep = d.handle({'op': 'inbox', 'args': {'wait': 10, 'watch': [shell.pid]}})
            self.assertLess(time.time() - t0, 5)
            self.assertEqual(rep['data']['messages'], [])
        finally:
            shell.kill()
            shell.wait()
        time.sleep(0.8)
        self.assertEqual([m['text'] for m in d.inbox.unread()], ['learn: queue buildings'])     # still unread
        # a live shell: the wait takes the message
        rep = d.handle({'op': 'inbox', 'args': {'wait': 5, 'watch': [os.getpid()]}})
        self.assertEqual(len(rep['data']['messages']), 1)
        # a pid that is gone before the wait starts: nothing taken
        d.inbox.post('second')
        rep = d.handle({'op': 'inbox', 'args': {'wait': 5, 'watch': [shell.pid]}})
        self.assertEqual(rep['data']['messages'], [])

    def test_cli_wait_sends_its_shells(self):
        ns = rondbg.build_parser().parse_args(['inbox', '--wait', '60'])
        op, args, _ = rondbg.to_request(ns)
        self.assertEqual(args['watch'][0], os.getppid())
        ns = rondbg.build_parser().parse_args(['inbox'])
        self.assertNotIn('watch', rondbg.to_request(ns)[1])

    def test_inbox_op_and_reply(self):
        d = Daemon(sym=S, types=P)
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'Press Esc'}})
        rep = d.handle({'op': 'inbox', 'args': {'peek': True}})
        self.assertEqual(len(rep['data']['messages']), 1)
        rep = d.handle({'op': 'inbox'})
        self.assertIn('Press Esc', rep['data']['lines'][0])
        self.assertEqual(d.handle({'op': 'inbox'})['data']['messages'], [])
        rep = d.handle({'op': 'reply', 'args': {'text': 'On it'}})
        self.assertTrue(rep['ok'])
        self.assertEqual(d.actions.last['op'], 'reply')

    def test_restart_and_buttons_need_a_game(self):
        d = Daemon(sym=S, types=P)
        rep = d.handle({'op': 'restart'})
        self.assertFalse(rep['ok'])
        self.assertIn('nothing to restart', rep['error'])
        self.assertRaises(RuntimeError, d.viewer_button, 'end')
        self.assertRaises(ValueError, d.viewer_button, 'nope')


class TalkFixesTest(unittest.TestCase):
    """The window's Talk fixes: typed newlines are kept, button messages need no answer, and Claude Code's hook
    events reach the window without taking the agent's messages."""

    def test_say_keeps_newlines(self):
        d = Daemon(sym=S, types=P)
        self.assertTrue(d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'a\r\nb'}})['ok'])
        self.assertEqual(d.inbox.unread()[0]['text'], 'a\nb')
        self.assertEqual(d.actions.last['args']['text'], 'a\nb')          # the feed's copy too
        self.assertEqual(d.handle({'op': 'status'})['messages'], ['MESSAGE FROM THE USER #1 (viewer): a\nb'])
        box = Inbox()
        box.post('  first   line \r\n\r\nsecond\rthird\n\n')
        self.assertEqual(box.unread()[0]['text'], 'first line\n\nsecond\nthird')
        box.post('x' * 2500)
        self.assertEqual(len(box.unread()[-1]['text']), 2000)
        self.assertRaises(ValueError, box.post, ' \r\n \n')

    def test_button_messages_need_no_answer(self):
        box = Inbox()
        # what viewer_button('end') posts (through op_say) when the window's End game (/api/end) is pressed
        box.post('Pressed End game: the game is stopped and closed (run 2026-12-01-001). Do not start another '
                 'unless asked.', kind='end')
        taken = box.take()
        self.assertEqual([m['kind'] for m in taken], ['end'])
        self.assertEqual(talk.message_state(taken[0]), 'no-answer-needed')
        self.assertEqual(box.states(), [{'n': 1, 'kind': 'end', 'state': 'no-answer-needed'}])
        self.assertEqual(reminder_lines(box.pending()), [])
        box.post('Build a farm')                         # a typed message: unread, read, answered
        self.assertEqual(box.states()[-1], {'n': 2, 'kind': 'say', 'state': 'unread'})
        box.take()
        self.assertEqual(box.states()[-1]['state'], 'read')
        box.answer([2])
        self.assertEqual(box.states()[-1]['state'], 'answered')

    def test_agent_event_pushes_hub_event(self):
        d = Daemon(sym=S, types=P)
        d.handle({'op': 'say', 'args': {'_source': 'viewer', 'text': 'Build a church'}})
        seen = []
        publish = d.hub.publish
        d.hub.publish = lambda ev: (seen.append(ev), publish(ev))
        rep = d.handle({'op': 'agent_event', 'args': {'_source': 'hook', 'kind': 'permission_prompt',
                                                       'message': 'Claude needs your permission to use Bash'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertNotIn('messages', rep)                  # a hook is not the agent: it takes no message
        agent = [ev for ev in seen if ev.get('type') == 'agent']
        self.assertEqual(len(agent), 1, seen)
        self.assertEqual(set(agent[0]), {'type', 'kind', 'message', 't'})
        self.assertEqual((agent[0]['kind'], agent[0]['message']),
                         ('permission_prompt', 'Claude needs your permission to use Bash'))
        self.assertLess(abs(agent[0]['t'] - time.time()), 60)
        self.assertEqual([m['text'] for m in d.inbox.unread()], ['Build a church'])
        # Play-by-LMH limits the agent during a match, not the hook
        d.play_mode = 'lmh'
        d.game = types.SimpleNamespace(rpc=types.SimpleNamespace(status=lambda: {'mp': False, 'playing': True,
                                                                                 'frame': 5}),
                                       alive=lambda: True)
        rep = d.handle({'op': 'agent_event', 'args': {'_source': 'hook', 'kind': 'idle_prompt', 'message': ''}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(len(d.inbox.unread()), 1)

    def test_agent_event_cli(self):
        parse = rondbg.build_parser().parse_args
        op, args, timeout = rondbg.to_request(parse(['agent-event', '--kind', 'idle_prompt',
                                                     '--message', 'Waiting for you']))
        self.assertEqual((op, args), ('agent_event', {'kind': 'idle_prompt', 'message': 'Waiting for you',
                                                      '_source': 'hook'}))
        self.assertLessEqual(timeout, 30)
        # the Notification hook: Claude Code's event as JSON on stdin (read as UTF-8 whatever the code page)
        hook = {'session_id': 's', 'transcript_path': 't', 'cwd': 'c', 'hook_event_name': 'Notification',
                'message': 'Claude needs your permission to use Bash', 'notification_type': 'permission_prompt'}
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(hook).encode('utf-8')), encoding='cp1252')
        with mock.patch.object(sys, 'stdin', stdin):
            op, args, _t = rondbg.to_request(parse(['agent-event', '--stdin']))
        # every hook names its session: the window's model and tokens are read from that transcript (agentuse.py)
        self.assertEqual((op, args), ('agent_event', {'kind': 'permission_prompt', '_source': 'hook',
                                                      'message': 'Claude needs your permission to use Bash',
                                                      'transcript': 't', 'session': 's'}))
        self.assertEqual(rondbg.hook_session(b'{"transcript_path": 5, "session_id": " "}'), {})
        self.assertEqual(rondbg.hook_session(b'[1]'), {})
        self.assertEqual(rondbg.hook_session(b'not json'), {})
        raw = json.dumps({'hook_event_name': 'Notification', 'message': 'Zoë waits'}, ensure_ascii=False)
        self.assertEqual(rondbg.hook_event(raw.encode('utf-8')), ('Notification', 'Zoë waits'))
        with self.assertRaises(SystemExit):
            rondbg.hook_event(b'not json')


    def test_agent_event_names_the_session_and_prints_nothing(self):
        d = Daemon(sym=S, types=P)
        seen = []
        d.agent_use = mock.Mock(set=lambda t, s=None: seen.append((t, s)))
        rep = d.handle({'op': 'agent_event', 'args': {'_source': 'hook', 'kind': 'SessionStart', 'message': '',
                                                      'transcript': 'C:\\x\\s1.jsonl', 'session': 's1'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(seen, [('C:\\x\\s1.jsonl', 's1')])
        # the SessionStart hook adds whatever it prints to the agent's context: it prints nothing
        out = io.StringIO()
        with mock.patch.object(rondbg, 'request', return_value={'ok': True, 'data': {}}), \
                mock.patch.object(sys, 'stdout', out):
            self.assertEqual(rondbg.main(['agent-event', '--kind', 'SessionStart']), 0)
        with mock.patch.object(rondbg, 'request', return_value={'ok': False, 'error': 'the engine is not running'}), \
                mock.patch.object(sys, 'stdout', out):
            self.assertEqual(rondbg.main(['agent-event', '--kind', 'idle_prompt']), 0)     # no hook error either
        self.assertEqual(out.getvalue(), '')


class ViewerRoutesTest(unittest.TestCase):
    def setUp(self):
        self.d = Daemon(sym=S, types=P)
        self.v = ViewerServer(self.d, port=5300).start()

    def tearDown(self):
        self.v.stop()

    def post(self, path, body=b'', headers=None):
        url = 'http://127.0.0.1:%d%s' % (self.v.port, path)
        req = urllib.request.Request(url, data=body, method='POST',
                                     headers=dict({'Content-Type': 'application/json'}, **(headers or {})))
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b'null')
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read()

    def test_say(self):
        code, d = self.post('/api/say', json.dumps({'text': 'Build a church'}).encode())
        self.assertEqual((code, d['id']), (200, 1))
        self.assertEqual(self.d.inbox.unread()[0]['text'], 'Build a church')
        self.assertEqual(self.d.actions.last['op'], 'say')
        code, d = self.post('/api/say', json.dumps({'text': ''}).encode())
        self.assertIn('error', d)

    def test_refusals(self):
        self.assertEqual(self.post('/api/say', b'{}', {'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.post('/api/say', b'x' * 9000)[0], 413)
        self.assertEqual(self.post('/api/say', b'not json')[0], 400)
        code, d = self.post('/api/end')
        self.assertEqual(code, 200)
        self.assertIn('no game', d['error'])
        self.assertEqual(self.post('/api/other')[0], 404)

    def test_play_mode_switch(self):
        self.assertEqual(self.v.snapshot()['play_mode'], 'hybrid')
        self.assertEqual(self.v.snapshot()['mode_caption'], 'Gives orders, uses the mouse when it must; sees everything')
        code, d = self.post('/api/playmode', json.dumps({'mode': 'wire'}).encode())
        self.assertEqual((code, d['play_mode']), (200, 'wire'))
        code, d = self.post('/api/playmode', json.dumps({'mode': 'lmh'}).encode())
        self.assertEqual((code, d['play_mode']), (200, 'lmh'))
        self.assertEqual(self.v.snapshot()['play_mode'], 'lmh')
        self.assertEqual(self.d.inbox.unread()[0]['kind'], 'playmode')
        code, d = self.post('/api/playmode', json.dumps({'mode': 'turbo'}).encode())
        self.assertIn('error', d)
        self.assertEqual(self.post('/api/playmode', b'not json')[0], 400)
        self.assertEqual(self.post('/api/playmode', b'{}', {'Origin': 'https://evil.example'})[0], 403)

    def test_status_says_what_the_buttons_can_do(self):
        snap = self.v.snapshot()
        self.assertFalse(snap['can_restart'])
        self.assertIsNone(snap['busy'])
        self.assertEqual(snap['unread'], 0)


class PlayHelpersTest(unittest.TestCase):
    def test_key_text(self):
        self.assertEqual(key_text(0x46), 'F')
        self.assertEqual(key_text(0x10000 | 0xBE), 'Shift+.')
        self.assertEqual(key_text(0x20000 | 0x40000 | 0x2D), 'Ctrl+Alt+Insert')
        self.assertEqual(key_text(0x79), 'F10')
        self.assertEqual(key_text(0, 1), 'Wheel Up')
        self.assertEqual(key_text(0), '-')

    def test_ui_changes(self):
        base = {'mode': 0, 'selected': 1, 'ids': [5], 'camera': (100, 100), 'placing': None}
        said, nothing = InterfaceOps.ui_changes('click', {'button': 'left'}, base, dict(base))
        self.assertEqual(said, [])
        self.assertIn('no change seen', nothing)
        said, nothing = InterfaceOps.ui_changes('click', {'button': 'right'}, base, dict(base))
        self.assertIsNone(nothing)                       # an order changes none of these
        after = dict(base, mode=1, selected=3, ids=[5, 6, 7], camera=(400, 100), placing=0x1A1,
                     placing_name='Farm')
        said, nothing = InterfaceOps.ui_changes('key', {}, base, after)
        text = ' | '.join(said)
        for part in ('build menu', '1 -> 3', 'CAMERA MOVED', 'placing: Farm'):
            self.assertIn(part, text)
        self.assertEqual(InterfaceOps.ui_changes('click', {}, {'error': 'x'}, base), ([], None))

    def test_still_placing_is_not_no_change(self):
        # a Shift-click places a building and placement goes on: not "no change seen"
        base = {'mode': 1, 'selected': 2, 'ids': [5, 6], 'camera': (100, 100), 'placing': 0x1A1}
        after = dict(base, placing_name='Farm')
        said, nothing = InterfaceOps.ui_changes('click', {'button': 'left', 'shift': True}, base, after)
        self.assertEqual(said, [])
        self.assertNotIn('no change seen', nothing)
        self.assertIn('still placing Farm', nothing)

    def test_zoom_rect(self):
        p = LookOps()
        self.assertEqual(p._zoom_rect('minimap', 1920, 1080), (316, 890, 340, 190))
        self.assertEqual(p._zoom_rect('selection', 1920, 1080), (650, 910, 1270, 170))
        self.assertEqual(p._zoom_rect('10, 20, 30, 40', 1920, 1080), (10, 20, 30, 40))
        self.assertRaises(ValueError, p._zoom_rect, 'map', 1920, 1080)
        self.assertRaises(ValueError, p._zoom_rect, '1,2,0,4', 1920, 1080)

    def test_crop_request_fields(self):
        r = FrameReader(name='Local\\rondbg-test-crop-%d' % time.time_ns())
        try:
            with self.assertRaises(TimeoutError):
                r.request_png(0.05, crop=(316, 890, 340, 190))
            h = r.header()
            self.assertEqual((h['crop_x'], h['crop_y'], h['crop_w'], h['crop_h']), (316, 890, 340, 190))
            with self.assertRaises(TimeoutError):
                r.request_png(0.05)
            self.assertEqual(r.header()['crop_w'], 0)    # a whole-picture screenshot clears it
        finally:
            r.close()


class UserShotsTest(unittest.TestCase):
    """The person's screenshots (the viewer's Save screenshot) go to their own folder; the agent's stay in the run."""

    def make(self, tmp):
        import types
        d = Daemon(sym=S, types=P)
        run = Path(tmp) / 'runs' / '2026-11-30-050'
        run.mkdir(parents=True)
        g = types.SimpleNamespace(run=run, rpc=True, alive=lambda: True, info={})
        d.game = g
        d._game = lambda: g
        shot = types.SimpleNamespace(data=b'\x89PNG fake', game_frame=1234, width=1920, height=1080)
        d.frames = lambda: types.SimpleNamespace(request_png=lambda t: shot)
        d._need_capture = lambda r: None
        return d, run

    def test_viewer_shot_goes_to_user_folder(self):
        import os
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            d, run = self.make(tmp)
            user = Path(tmp) / 'Pictures' / 'rondbg'
            with mock.patch.dict(os.environ, {'RVDBG_USER_SHOTS': str(user)}):     # app mode
                r = d.op_screenshot(name='viewer', user=True)
            p = Path(r['path'])
            self.assertEqual(p.parent, user)
            self.assertTrue(p.name.endswith('run 050 frame 1234.png'), p.name)
            self.assertEqual(p.read_bytes(), b'\x89PNG fake')
            self.assertFalse((run / 'shots').exists())          # nothing of it in the run folder

    def test_agent_shot_stays_in_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d, run = self.make(tmp)
            r = d.op_screenshot(name='menu')
            self.assertEqual(Path(r['path']).parent, run / 'shots')


if __name__ == '__main__':
    unittest.main()
