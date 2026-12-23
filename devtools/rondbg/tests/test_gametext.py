"""Game text: notices folded and handed out once, chat lines, the chat op's checks, the hooks' map names."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import gametext  # noqa: E402
from common import MAP  # noqa: E402
from gametext import Notices, audience, chat_check, chat_text, notice_lines, report_tells  # noqa: E402
from symbols import Symbols  # noqa: E402
from talk import Inbox, message_lines, message_state  # noqa: E402

POP = 'POPULATION LIMIT REACHED! Research Military at the Library.'


class NoticesTest(unittest.TestCase):
    def test_repeats_fold_within_the_window(self):
        n = Notices()
        for t in (0, 5, 29):
            n.add('feedback', POP, frame=900, now=1000 + t)
        out = n.drain()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['count'], 3)
        self.assertEqual(notice_lines(out), ['GAME NOTICE (game time 1:00): %s (x3 in 29 s)' % POP])

    def test_after_the_window_a_new_entry(self):
        n = Notices()
        n.add('feedback', POP, now=1000)
        n.add('feedback', POP, now=1031)
        self.assertEqual([e['count'] for e in n.drain()], [1, 1])

    def test_kinds_and_texts_apart(self):
        n = Notices()
        n.add('feedback', POP, now=1)
        n.add('log', POP, now=2)
        n.add('feedback', 'Not enough resources.', now=3)
        self.assertEqual(len(n.drain()), 3)

    def test_drained_once_and_again_when_it_grows(self):
        n = Notices()
        n.add('feedback', POP, now=1)
        self.assertEqual(len(n.drain()), 1)
        self.assertEqual(n.drain(), [])
        n.add('feedback', POP, now=2)
        again = n.drain()
        self.assertEqual(again[0]['count'], 2)
        self.assertEqual(len(n.recent(5)), 1)

    def test_empty_text_ignored(self):
        n = Notices()
        self.assertIsNone(n.add('log', '   '))
        self.assertEqual(n.drain(), [])

    def test_line_without_frame(self):
        self.assertEqual(notice_lines([{'text': 'x', 'count': 1}]), ['GAME NOTICE: x'])


class ReportTellsTest(unittest.TestCase):
    TOLD = ('Scholar created.', 'The Senator created.', 'Anti-tank Rifle created.', 'University completed.',
            "Woodcutter's Camp completed.", 'University: +25 Knowledge', "Woodcutter's Camp: +50 Timber",
            'Science Level 1 (Written Word) research complete.', 'Military Level 2 (The Art of War) research complete.',
            'Civic Level 6 (Pacts and Alliances) research complete.', 'Classical Age research complete.',
            'Taxation research complete.', 'Our city of Washington is under attack by Emperor Huayna Capac!')
    KEPT = (POP, 'EXPLORATION: +50 Food', 'Plunder: +100 Wealth', 'Ransom: +20 Wealth',
            'City of Kiowa captured. Plunder: +30 Timber', 'Caravan arrives at Washington: +12 Wealth',
            'Hanging Gardens completed!', 'Xerxes (Persians) has completed a wonder: Pyramids!',
            'Newly created units will go to the indicated spot.', 'Our city of Washington is being raided by Xerxes!',
            'Our CAPITAL is under ATTACK by Xerxes!', 'We are under ATTACK by Xerxes!',
            'Allied City of Bonn is under attack by Xerxes!', 'Allied Capital under attack by Xerxes!',
            'Government changed to Republic.', 'Computer has reached the Classical Age',
            'Scholar created. Then more', 'Library completed. Citizen created.')

    def test_what_a_report_tells(self):
        for text in self.TOLD:
            for kind in ('log', 'notice'):
                self.assertTrue(report_tells({'kind': kind, 'text': text}), text)

    def test_every_other_notice_stays(self):
        for text in self.KEPT:
            self.assertFalse(report_tells({'kind': 'log', 'text': text}), text)

    def test_a_scenarios_or_a_warnings_line_stays(self):
        for kind in ('scenario', 'instructions', 'feedback', 'setup', None):
            self.assertFalse(report_tells({'kind': kind, 'text': 'University completed.'}), kind)


class ChatTest(unittest.TestCase):
    def test_audience(self):
        self.assertEqual(audience(-1, 0, 1), 'to everyone')
        self.assertEqual(audience(0xFFFFFFFF, 0, 1), 'to everyone')
        self.assertEqual(audience(0b11, 0, 1), 'to you')          # sender and you
        self.assertEqual(audience(0b1, 0, 1), 'to you')
        self.assertEqual(audience(0b1101, 0, 1), 'to 3 players')

    def test_chat_text(self):
        m = {'text': 'gg', 'frame': 1800, 'chat': {'from': 1, 'name': 'Bob', 'bits': -1, 'me': 0}}
        self.assertEqual(chat_text(m), 'CHAT FROM Bob (to everyone, game time 2:00): gg')
        m = {'text': 'ready?', 'frame': None, 'chat': {'room': 'setup', 'name': 'Bob'}}
        self.assertEqual(chat_text(m), 'CHAT FROM Bob (setup room): ready?')
        m = {'text': 'hi', 'frame': None, 'chat': {'from': 2, 'bits': 0b101, 'me': 0}}
        self.assertEqual(chat_text(m), 'CHAT FROM player 3 (to you): hi')

    def test_chat_check(self):
        self.assertEqual(chat_check('  hello   there ', None), ('hello there', 'all'))
        self.assertEqual(chat_check('x', 'Allies'), ('x', 'allies'))
        with self.assertRaises(ValueError):
            chat_check('   ', 'all')
        with self.assertRaises(ValueError):
            chat_check('x' * 129, 'all')
        chat_check('x' * 128, 'all')
        with self.assertRaises(ValueError):
            chat_check('x', 'bob')

    def test_inbox_chat_wakes_and_asks_no_answer(self):
        box = Inbox()
        box.post('gg', kind='chat', frame=30, extra={'chat': {'from': 1, 'name': 'Bob', 'bits': -1, 'me': 0}})
        got = box.take(wait=0.5)
        self.assertEqual(len(got), 1)
        self.assertEqual(message_state(got[0]), 'no-answer-needed')
        self.assertEqual(box.pending(), [])
        self.assertEqual(message_lines(got), ['CHAT FROM Bob (to everyone, game time 0:02): gg'])


class DaemonTest(unittest.TestCase):
    def setUp(self):
        from daemon import Daemon
        from pdbtypes import PdbTypes
        from common import PDB
        self.d = Daemon(sym=Symbols.load(MAP), types=PdbTypes.load(PDB))

    def test_notices_come_with_the_next_reply_once(self):
        d = self.d
        for _ in range(3):
            d._on_gametext({'type': 'gametext', 'kind': 'feedback', 'text': POP, 'frame': 450})
        rep = d.handle({'op': 'status'})
        self.assertEqual(len(rep['messages']), 1)
        self.assertTrue(rep['messages'][0].startswith('GAME NOTICE (game time 0:30): ' + POP + ' (x3 in '))
        self.assertNotIn('messages', d.handle({'op': 'status'}))
        self.assertEqual(len(d.handle({'op': 'notices'})['data']['notices']), 1)

    def test_notices_never_wake_the_inbox(self):
        self.d._on_gametext({'kind': 'log', 'text': 'Bob has entered the Classical Age', 'frame': 9})
        self.assertEqual(self.d.inbox.take(wait=0.2), [])

    def test_debugger_lines_not_notices(self):
        d = self.d
        d._on_gametext({'type': 'gametext', 'kind': 'log', 'text': '[Debugger] warning: Safe to Ignore', 'frame': 9})
        d._on_gametext({'type': 'gametext', 'kind': 'log', 'text': '[Debugger] severe problem saved (error)'})
        self.assertEqual(d.notices.recent(5), [])
        self.assertNotIn('messages', d.handle({'op': 'status'}))
        self.assertIsNone(Notices().add('log', '[Debugger] box: Rise of Nations: x'))
        d._on_gametext({'kind': 'log', 'text': 'Bob says [Debugger] is a word', 'frame': 9})   # only at the start
        self.assertEqual(len(d.notices.recent(5)), 1)

    def test_unknown_kind_and_empty_text_dropped(self):
        self.d._on_gametext({'kind': 'feedback', 'text': '  '})
        self.d._on_gametext({'kind': 'bogus', 'text': 'x'})
        self.assertEqual(self.d.notices.recent(5), [])

    def test_chat_wakes_and_reads_as_chat(self):
        d = self.d
        d._on_gametext({'kind': 'chat', 'text': 'gg', 'frame': 30, 'from': 1, 'me': 0, 'bits': -1})
        got = d.inbox.take(wait=0.5)
        self.assertEqual(message_lines(got), ['CHAT FROM player 2 (to everyone, game time 0:02): gg'])

    def test_setup_room_echo_of_own_line_dropped(self):
        d = self.d
        d._gt_sent.append((__import__('time').time(), 'ready when you are'))
        d._on_gametext({'kind': 'chat', 'text': 'ready when you are', 'room': 'setup', 'name': 'Me'})
        d._on_gametext({'kind': 'chat', 'text': 'go', 'room': 'setup', 'name': 'Bob'})
        self.assertEqual(message_lines(d.inbox.take()), ['CHAT FROM Bob (setup room): go'])

    def _keys(self, playing):
        from unittest import mock
        d = self.d
        calls = []
        d.play_mode = 'lmh'
        with mock.patch.object(type(d), '_game', lambda self: object()),                 mock.patch.object(type(d), '_in_match', lambda self: {'playing': True} if playing else None),                 mock.patch.object(type(d), '_frame_now', lambda self: 5),                 mock.patch.object(type(d), 'op_key', lambda self, **k: calls.append(('key', k))),                 mock.patch.object(type(d), 'op_type', lambda self, text: calls.append(('type', text))):
            res = d.op_chat(';hello', to='allies')
        return res, calls

    def test_lmh_chat_is_the_hotkey_the_text_and_enter(self):
        res, calls = self._keys(True)
        self.assertEqual(res['how'], 'keys')
        self.assertEqual(calls, [('key', {'command': 'CHAT_ALLIES'}), ('type', ' ;hello'), ('key', {'key': 'Enter'})])

    def test_setup_room_chat_is_typed_and_its_echo_kept_out(self):
        res, calls = self._keys(False)
        self.assertEqual(calls, [('type', ' ;hello'), ('key', {'key': 'Enter'})])
        self.d._on_gametext({'kind': 'chat', 'text': ';hello', 'room': 'setup', 'name': 'Me'})
        self.assertEqual(self.d.inbox.take(), [])

    def test_chat_refusals_before_the_game(self):
        for args in ({'text': ''}, {'text': 'x' * 129}, {'text': 'hi', 'to': 'bob'}):
            rep = self.d.handle({'op': 'chat', 'args': args})
            self.assertFalse(rep['ok'], args)


class SymbolsTest(unittest.TestCase):
    def test_every_hook_name_is_in_the_map(self):
        s = Symbols.load(MAP)
        cfg = gametext.agent_config(s)
        self.assertEqual(set(cfg['fns']), set(gametext.SYMBOLS))
        self.assertEqual(cfg['fns']['add_feedback'], 0x007E9AB0)
        self.assertEqual(cfg['fns']['receive_chat'], 0x006B8AB0)
        self.assertEqual(cfg['fns']['setup_add_chat'], 0x005C8C40)
        self.assertEqual(cfg['fns']['do_notice'], 0x0080D8C0)
        self.assertEqual(cfg['fns']['issue_chat'], 0x006D2C50)


if __name__ == '__main__':
    unittest.main()
