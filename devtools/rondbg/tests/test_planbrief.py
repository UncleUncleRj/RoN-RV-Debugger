"""What a `plan` call brings beside orders (planops.py, planbrief.py): the answer to the person, a lesson, the notes for
the next player, and the blocks of a handshake with `intro`. The guides and the API index are the test's own."""
import unittest
from unittest import mock

import test_planops  # first: it sets the path and the tests' own state
import codeapi
import guides
import planbrief
import planops
import planrun
import plantool

INTRO = {'every': 60, 'intro': True}
HALT = {'verb': 'halt', 'ids': [1]}
SECTIONS = {'nation Americans': 'Free Barracks.', 'opening': 'Farms first.'}


class BriefCase(test_planops.Case):
    def setUp(self):
        super().setUp()
        self.folders = []           # the folder each guides call got
        self.sections, self.lessons = dict(SECTIONS), '- one Citizen per Oil Well'

        def section(folder, name, cap=4000):
            self.folders.append(folder)
            return self.sections.get(name)
        self.patch(guides, 'folder', lambda cwd=None: 'own')
        self.patch(guides, 'section', section)
        self.patch(guides, 'lessons', lambda folder: self.lessons)
        self.patch(guides, 'add_lesson', self.add_lesson)
        self.patch(codeapi, 'index', lambda play=False: 'units.roster({city?}): who does what')
        self.kept = []

    def add_lesson(self, folder, text):
        self.kept.append((folder, text))
        return '- ' + text

    def handle(self, **args):
        return self.d.handle({'op': 'plan', 'args': dict(args, slice_s=0, got=self.got, _source='mcp')})

    def say(self, text):
        """A message of the person's that the agent has read."""
        n = self.d.inbox.post(text)['id']
        self.d.inbox.take()
        return n

    def replies(self):
        return [r['args'] for r in list(self.d.hub.recent) if r.get('type') == 'action' and r['op'] == 'reply']

    def new_match(self):
        self.g.rpc.now['matches'] = self.g.rpc.now.get('matches', 0) + 1


class ReplyTest(BriefCase):
    def test_a_reply_in_a_plan_call_answers_as_the_tool_does(self):
        self.shake()
        n = self.say('more farms')
        rep = self.handle(reply='Farms are  on\nthe way', to=str(n), orders=[HALT], now=True)
        self.assertEqual(rep['data']['lines'][0], 'reply shown')
        self.assertTrue(rep['data']['lines'][1].startswith('REPORT '), rep['data']['lines'])
        self.assertEqual(self.d.inbox.pending(), [])
        self.assertNotIn('Please respond', '\n'.join(rep.get('messages') or []))
        self.assertEqual(self.replies(), [{'text': 'Farms are on the way', 'to': [n]}])
        self.assertEqual(len(self.book.orders), 1)

    def test_the_messages_left_are_still_reminded(self):
        self.shake()
        first, second = self.say('one'), self.say('two')
        rep = self.handle(reply='yes', to=[first], now=True)
        self.assertIn('Please respond to message #%d' % second, '\n'.join(rep['messages']))
        self.assertNotIn('#%d' % first, '\n'.join(rep['messages']))

    def test_a_bad_number_refuses_the_whole_call(self):
        self.shake()
        for bad in ({'reply': 'yes', 'to': 'you'}, {'to': '1'}, {'check': True},
                    {'reply': 'yes', 'check': True}):
            rep = self.handle(orders=[HALT], lesson='x', notes='y', **bad)
            self.assertFalse(rep['ok'], bad)
        self.assertEqual((self.book.orders, self.kept, self.d._plan_notes, self.replies()), ([], [], None, []))

    def test_a_bad_sync_time_shows_no_reply(self):
        self.shake()
        self.assertFalse(self.handle(reply='yes', sync={'every': 1})['ok'])
        self.assertEqual(self.replies(), [])

    def test_check_answers_the_play_check(self):
        self.shake()
        n = self.say('hello')
        self.d._play_check_answer = lambda: '3:00'
        self.handle(reply='Merchant sent', check=True, now=True)
        self.assertEqual(self.replies(), [{'text': 'Merchant sent', 'check': '3:00'}])
        self.assertEqual([m['id'] for m in self.d.inbox.pending()], [n])

    def test_a_later_slice_does_not_repeat_it(self):
        self.shake()
        self.assertEqual(self.plan(reply='on it', lesson='a'), 'pending')
        self.assertEqual(self.plan(cont=True), 'pending')
        self.at(60)
        lines = self.plan(cont=True)
        self.assertEqual(lines[:2], ['reply shown', 'lesson kept: - a'])
        self.assertTrue(lines[2].startswith('REPORT '), lines)
        self.got = None
        self.assertEqual(self.plan(cont=True), lines)       # the lost answer once more
        self.assertEqual((len(self.replies()), len(self.kept)), (1, 1))

    def test_a_number_of_no_message_refuses_no_turn(self):
        self.shake()
        self.say('more farms')
        lines = self.plan(reply='Gems found', to='99', orders=[HALT], now=True)
        self.assertEqual(lines[0], 'reply shown without a number: no message #99 from the user')
        self.assertEqual((len(self.replies()), len(self.book.orders)), (1, 1))
        self.assertNotIn('to', self.replies()[0])
        with self.assertRaisesRegex(AssertionError, 'reply needs text|to and check'):
            self.plan(to='99', now=True)

    def test_a_call_that_did_not_go_in_says_what_did(self):
        self.g.rpc.now.update(playing=False)
        self.d.last_start = {'autostart': True}
        self.assertEqual(self.plan(handshake=INTRO, reply='hello'), 'pending')
        self.d.inbox.post('hurry')
        lines = self.plan(cont=True)
        self.assertEqual(lines[0], 'reply shown')
        self.assertIn('Nothing else of this call went in: answer, then send this same handshake again', lines[1])
        self.d.inbox.take()
        self.assertEqual(self.plan(handshake=INTRO, lesson='a'), 'pending')
        old = self.call
        self.assertEqual(self.plan(handshake=INTRO), 'pending')
        self.assertEqual(self.plan(cont=True, call=old), [
            'lesson kept: - a', 'a newer plan call took over; nothing else of this call went in; send it again'])


class LessonTest(BriefCase):
    def test_a_lesson_is_kept_in_the_folder_the_call_names(self):
        self.shake()
        self.assertEqual(self.plan(lesson='build more', now=True)[0], 'lesson kept: - build more')
        self.plan(lesson='b', guides='D:/agent', now=True)
        self.assertEqual(self.kept, [('own', 'build more'), ('D:/agent', 'b')])

    def test_a_lesson_that_cannot_be_kept_stops_nothing(self):
        self.shake()
        with mock.patch.object(guides, 'add_lesson', side_effect=ValueError('no ronplay.md found')):
            lines = self.plan(lesson='x', orders=[HALT], now=True)
        self.assertEqual(lines[0], 'lesson not kept: no ronplay.md found')
        self.assertEqual(len(self.book.orders), 1)


class NotesTest(BriefCase):
    HEAD = 'NOTES from the player before you:'

    def test_notes_alone_are_a_turn(self):
        self.shake()
        self.assertEqual(self.plan(notes='@army holds Boston'), 'pending')
        self.assertIn('@army holds Boston', self.plan(handshake=INTRO))

    def test_notes_alone_are_answered_at_once_when_asked_to_hand_over(self):
        self.shake()
        self.d.agent_use = mock.Mock(**{'handover_asked.return_value': True})
        self.assertEqual(self.plan(notes='@army holds Boston'), ['notes kept'])
        self.assertEqual(self.plan(notes='x', rules=[], orders=[]), ['notes kept'])
        self.assertEqual(self.plan(notes='x', orders=[HALT]), 'pending')
        self.assertEqual(self.plan(notes='x', sync={'every': 30}), 'pending')
        self.assertEqual(self.plan(notes='x', reply='on it'), 'pending')
        self.assertEqual(self.plan(notes='  '), 'pending')
        self.d.agent_use.handover_asked.side_effect = OSError('no transcript')
        self.assertEqual(self.plan(notes='x'), 'pending')

    def test_the_next_player_gets_them(self):
        self.shake()
        self.plan(notes='old')
        self.plan(notes='n' * 900)
        lines = self.plan(handshake=INTRO, notes='mine')
        self.assertEqual(lines[lines.index(self.HEAD) + 1], 'n' * 800)
        self.d._plan.end(planrun.GONE)                      # another runner of the same match
        lines = self.plan(handshake=INTRO)
        self.assertEqual(lines[lines.index(self.HEAD) + 1], 'mine')

    def test_a_new_match_has_none(self):
        self.shake()
        self.plan(notes='old')
        self.new_match()
        self.assertNotIn(self.HEAD, self.plan(handshake=INTRO))

    def test_notes_with_a_handshake_that_waits_belong_to_its_match(self):
        self.g.rpc.now.update(playing=False)
        self.d.last_start = {'autostart': True}
        self.assertEqual(self.plan(handshake=INTRO, notes='boom'), 'pending')
        self.new_match()
        self.g.rpc.now.update(playing=True)
        self.assertEqual(self.plan(cont=True)[0], 'notes kept')
        self.assertIn('boom', self.plan(handshake=INTRO))

    def test_without_a_game(self):
        self.d.game = None
        self.assertEqual(self.plan(notes='x')[0], 'notes not kept: there is no game')


class IntroTest(BriefCase):
    HEADS = ('NOTES from the player before you:', "LESSONS (the person's rules, above yours):",
             'GUIDE nation Americans:', 'GUIDE opening:', planbrief.API_HEAD)

    def heads(self, lines):
        return [line for line in lines if line in self.HEADS]

    def test_the_blocks_come_between_the_handshake_and_the_report(self):
        self.shake()
        self.plan(notes='hold Boston')
        self.d.recorder = mock.Mock()
        lines = self.plan(handshake=INTRO, orders=[HALT, {'verb': 'dance'}], guides='D:/agent')
        start = lines.index('went in: order 1: halt') + 1
        self.assertTrue(lines[0].startswith('HANDSHAKE: ready'))
        self.assertEqual(lines[start:start + 10], [
            self.HEADS[0], 'hold Boston', self.HEADS[1], '- one Citizen per Oil Well', self.HEADS[2], 'Free Barracks.',
            self.HEADS[3], 'Farms first.', self.HEADS[4], 'units.roster({city?}): who does what'])
        self.assertTrue(lines[start + 10].startswith('FULL REPORT '), lines)
        self.assertEqual(set(self.folders), {'D:/agent'})
        told = [c.args[0] for c in self.d.recorder.handed_over.call_args_list]
        self.assertEqual((len(told), told[0][:12]), (1, 'FULL REPORT '))

    def test_long_blocks_come_whole(self):
        self.lessons = '\n'.join('- lesson %d %s' % (i, 'x' * 90) for i in range(60))
        self.patch(codeapi, 'index', lambda play=False: '\n'.join('f%d(): %s' % (i, 'y' * 90) for i in range(70)))
        text = '\n'.join(self.plan(handshake=INTRO))
        self.assertIn(self.lessons, text)
        self.assertIn(codeapi.index(play=True), text)

    def test_what_is_empty_or_fails_is_left_out(self):
        self.lessons, self.sections = '', {}
        self.patch(planbrief, '_log', lambda text: None)
        with mock.patch.object(codeapi, 'index', side_effect=RuntimeError('broken')):
            lines = self.plan(handshake=INTRO)
        self.assertEqual(self.heads(lines), [])
        self.assertTrue(lines[3].startswith('FULL REPORT '), lines)

    def test_the_opening_only_in_the_first_five_minutes(self):
        self.g.rpc.now['frame'] = 299 * 15
        self.assertIn('GUIDE opening:', self.plan(handshake=INTRO))
        self.g.rpc.now['frame'] = 300 * 15
        self.assertEqual(self.heads(self.plan(handshake=INTRO)), [self.HEADS[1], self.HEADS[2], self.HEADS[4]])

    def test_without_intro_it_answers_as_before(self):
        for shake in ({'every': 60}, {'every': 60, 'intro': False}, True):
            self.assertEqual(self.heads(self.plan(handshake=shake)), [], shake)

    def test_a_bad_intro_is_refused(self):
        for bad in ({'intro': 'yes'}, {'every': 60, 'guide': True}):
            self.assertIn('handshake is {every: game seconds, intro: true}', self.handle(handshake=bad)['error'])
        self.assertIn('sync is {every: game seconds}', self.handle(sync=INTRO)['error'])


class ToolTextTest(unittest.TestCase):
    def test_the_agent_can_give_them(self):
        props = plantool.schema()['properties']
        self.assertLessEqual({'reply', 'to', 'check', 'lesson', 'notes'}, set(props))
        self.assertNotIn('guides', props)
        self.assertIn('intro: true', props['handshake']['description'])
        self.assertIn('(reply, to)', plantool.description({}))

    def test_the_description_stays_short(self):
        self.assertLessEqual(len(plantool.description()), 4500)     # the agent reads it again each turn


if __name__ == '__main__':
    unittest.main()
