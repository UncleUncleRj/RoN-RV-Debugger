"""soloplayerops.py: the op player_event, from the stand-alone players' runner and the command tell."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import _test_state  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from daemon import Daemon  # noqa: E402

SESSION = '0f8fad5b-d9cb-469f-a165-70867728950e'


class PlayerEventTest(unittest.TestCase):
    def setUp(self):
        self.d = Daemon(sym=mock.Mock(), types=mock.Mock())

    def send(self, **args):
        return self.d.handle({'op': 'player_event', 'args': dict(args, _source='hook')})

    def test_started_names_the_session_to_the_token_meter(self):
        self.assertTrue(self.send(kind='started', session=SESSION)['ok'])
        self.assertEqual(self.d.agent_use.players, [SESSION])
        for session in (None, '', '..\\x'):
            self.assertIn('a UUID', self.send(kind='started', session=session)['error'])

    def test_tell_is_a_message_of_the_persons(self):
        said = []
        self.d.actions.record = lambda source, op, args, *a, **k: said.append((source, op, args.get('text')))
        rep = self.send(kind='tell', text='Build a farm')
        self.assertEqual(rep['data']['lines'], ['message 1 kept for the player'])
        self.assertEqual([(m['kind'], m['text']) for m in self.d.inbox.unread()], [('say', 'Build a farm')])
        self.assertEqual(said, [('viewer', 'say', 'Build a farm')])     # the feed shows it as the Talk box's
        self.assertNotIn('messages', rep)                               # the runner is not the agent: it takes none
        self.assertEqual(self.send(kind='tell', text=' ')['error'], 'an empty message')

    def test_overdue_is_the_meters_word_on_that_player(self):
        asked = []
        self.d.agent_use.handover_overdue = lambda session: asked.append(session) or True
        self.assertEqual(self.send(kind='overdue', session=SESSION)['data'], {'overdue': True})
        self.assertEqual(asked, [SESSION])

    def test_another_kind_is_refused(self):
        self.assertIn('not \'gone\'', self.send(kind='gone')['error'])

    def test_neither_you_play_nor_the_switches_limit_it(self):
        self.d.player = 'you'
        self.d.play_mode = 'lmh'
        self.d.game = types.SimpleNamespace(alive=lambda: True, needs_stop=lambda: True, rpc=types.SimpleNamespace(
            status=lambda: {'mp': False, 'playing': True, 'frame': 5}))
        self.assertTrue(self.send(kind='tell', text='go on')['ok'])
        self.assertIn('You play', self.d.handle({'op': 'click', 'args': {'x': 1, 'y': 1, '_source': 'hook'}})['error'])


if __name__ == '__main__':
    unittest.main()
