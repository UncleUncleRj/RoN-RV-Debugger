"""agentuse.py: the agent session's model and tokens, read from Claude Code's transcripts as they grow."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agentuse  # noqa: E402


def reply(mid, model='claude-opus-5-5', inp=10, cw=100, cr=1000, out=5):
    return {'type': 'assistant', 'uuid': 'u-' + mid, 'message': {
        'id': mid, 'model': model, 'role': 'assistant',
        'usage': {'input_tokens': inp, 'cache_creation_input_tokens': cw, 'cache_read_input_tokens': cr,
                  'output_tokens': out}}}


class NameTest(unittest.TestCase):
    def test_model_names(self):
        self.assertEqual(agentuse.model_name('claude-opus-5-5'), 'Opus 5.5')
        self.assertEqual(agentuse.model_name('claude-opus-5-5[1m]'), 'Opus 5.5')
        self.assertEqual(agentuse.model_name('claude-fable-5-2'), 'Fable 5.2')
        self.assertEqual(agentuse.model_name('claude-haiku-4-5-20251001'), 'Haiku 4.5')
        self.assertEqual(agentuse.model_name('claude-sonnet-4-20250514'), 'Sonnet 4')
        self.assertEqual(agentuse.model_name('claude-3-5-sonnet-20241022'), 'Sonnet 3.5')
        self.assertEqual(agentuse.model_name('some-model'), 'some-model')
        self.assertIsNone(agentuse.model_name(None))

    def test_reply_of(self):
        self.assertEqual(agentuse.reply_of(reply('m1')),
                         ('m1', 'claude-opus-5-5', {'input': 10, 'cache_write': 100, 'cache_read': 1000, 'output': 5}))
        self.assertIsNone(agentuse.reply_of({'type': 'user', 'message': {'content': 'hi'}}))
        self.assertIsNone(agentuse.reply_of(reply('m2', model='<synthetic>')))     # Claude Code's own notice
        self.assertIsNone(agentuse.reply_of({'type': 'assistant', 'message': {'id': 'm3', 'model': 'x'}}))


class MeterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='agentuse-'))
        self.main = self.tmp / 'proj' / 'sess1.jsonl'
        self.main.parent.mkdir(parents=True)
        self.state = self.tmp / 'agent-session.json'
        self.m = agentuse.Meter(self.state, clock=lambda: 1000.0)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, path, *objs, end='\n'):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'ab') as fh:
            fh.write(('\n'.join(json.dumps(o) for o in objs) + end).encode('utf-8'))

    def test_nothing_before_a_session(self):
        self.assertIsNone(self.m.summary())
        self.m.poll()
        self.assertFalse(self.m.set('C:\\x\\not-a-transcript.txt'))
        self.assertIsNone(self.m.summary())

    def test_a_reply_counts_once_and_helpers_apart(self):
        self.write(self.main, {'type': 'user', 'message': {'content': 'go'}},
                   reply('m1', out=2), reply('m1', out=40),             # one reply in two parts: the last usage
                   reply('m2', inp=3, cw=0, cr=2000, out=7),
                   reply('n1', model='<synthetic>'))
        self.write(self.main.with_suffix('') / 'subagents' / 'agent-a1.jsonl',
                   reply('h1', model='claude-haiku-4-5-20251001', inp=1, cw=50, cr=0, out=9))
        self.assertTrue(self.m.set(str(self.main), 'sess1'))
        self.m.poll()
        s = self.m.summary()
        self.assertEqual((s['input'], s['cache_write'], s['cache_read'], s['output']), (14, 150, 3000, 56))
        self.assertEqual(s['total'], 14 + 150 + 3000 + 56)
        self.assertEqual((s['replies'], s['model'], s['model_name'], s['session']), (3, 'claude-opus-5-5', 'Opus 5.5',
                                                                                      'sess1'))
        self.assertEqual(s['helpers'], {'total': 60, 'replies': 1, 'models': ['Haiku 4.5']})
        self.assertEqual(s['updated'], 1000.0)

    def test_reads_as_it_grows_and_a_half_line_waits(self):
        self.m.set(str(self.main))
        self.write(self.main, reply('m1'))
        line = json.dumps(reply('m2', model='claude-fable-5-2'))
        with open(self.main, 'ab') as fh:
            fh.write(line[:30].encode('utf-8'))                     # Claude Code is still writing it
        self.m.poll()
        self.assertEqual(self.m.summary()['replies'], 1)
        with open(self.main, 'ab') as fh:
            fh.write((line[30:] + '\n').encode('utf-8'))
        self.m.poll()
        s = self.m.summary()
        self.assertEqual((s['replies'], s['model_name']), (2, 'Fable 5.2'))    # the latest reply's model

    def test_a_new_session_starts_again_and_the_state_file_keeps_it(self):
        self.write(self.main, reply('m1'))
        self.m.set(str(self.main), 'sess1')
        self.m.poll()
        self.assertFalse(self.m.set(str(self.main), 'sess1'))        # the same session: the count goes on
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8'))['transcript'], str(self.main))
        other = self.tmp / 'proj' / 'sess2.jsonl'
        self.write(other, reply('x1', inp=1, cw=0, cr=0, out=1))
        self.assertTrue(self.m.set(str(other), 'sess2'))              # /clear: the window counts the new one
        self.m.poll()
        self.assertEqual(self.m.summary()['total'], 2)
        again = agentuse.Meter(self.state)                            # a restarted engine
        again.load()
        again.poll()
        self.assertEqual((again.summary()['session'], again.summary()['total']), ('sess2', 2))

    def test_only_replies_since_the_program_started_count(self):
        def at(obj, ts):
            return dict(obj, timestamp=ts)
        started = 1796976000.0                                         # 2026-12-11T08:00:00Z
        m = agentuse.Meter(self.state, since=started)
        self.write(self.main, at(reply('old', inp=500, cw=0, cr=90000, out=70), '2026-12-11T07:59:59.900Z'),
                   at(reply('new', inp=1, cw=10, cr=100, out=2, model='claude-fable-5-2'), '2026-12-11T08:00:00.500Z'),
                   reply('no-time', inp=1, cw=0, cr=0, out=1, model='claude-fable-5-2'))  # no timestamp: counted
        self.write(self.main.with_suffix('') / 'subagents' / 'agent-a1.jsonl',
                   at(reply('h-old', out=999), '2026-12-11T07:00:00Z'),
                   at(reply('h-new', inp=0, cw=0, cr=0, out=4), '2026-12-11T09:00:00+00:00'))
        m.set(str(self.main))
        m.poll()
        s = m.summary()
        self.assertEqual((s['replies'], s['total'], s['model_name'], s['since']), (3, 113 + 2 + 4, 'Fable 5.2', started))
        self.assertEqual(s['helpers']['replies'], 1)
        self.m.set(str(self.main))                                     # no start given: the whole session
        self.m.poll()
        self.assertEqual((self.m.summary()['since'], self.m.summary()['replies']), (None, 5))

    def test_a_missing_or_broken_file_is_no_error(self):
        self.m.set(str(self.tmp / 'gone.jsonl'))
        self.m.poll()
        self.assertEqual(self.m.summary()['total'], 0)
        self.write(self.main, reply('m1'))
        with open(self.main, 'ab') as fh:
            fh.write(b'{"type": "assistant", not json\n')
        self.m.set(str(self.main))
        self.m.poll()
        self.assertEqual(self.m.summary()['replies'], 1)
        self.state.write_text('not json', encoding='utf-8')
        agentuse.Meter(self.state).load()                            # ignored

    def sub(self, name, kind, *objs):
        d = self.main.with_suffix('') / 'subagents'
        if kind is not None:
            d.mkdir(parents=True, exist_ok=True)
            (d / (name + '.meta.json')).write_text(json.dumps({'agentType': kind}), encoding='utf-8')
        self.write(d / (name + '.jsonl'), *objs)

    def test_a_player_past_the_limit_is_asked_to_hand_over_once_then_again_as_it_grows(self):
        self.m.set(str(self.main))
        self.write(self.main, reply('m1', cr=90000))                   # the main agent's context never counts
        self.sub('agent-e', 'ron-eyes', reply('e1', cr=80000))          # nor another helper's
        self.sub('agent-p1', 'ron-player', reply('p1', inp=5, cw=1000, cr=30000))
        self.m.poll()
        self.assertEqual(self.m.player().context, 31005)
        self.assertIsNone(self.m.handover_due(limit=50000, again=10000))
        self.sub('agent-p1', 'ron-player', reply('p2', inp=5, cw=1000, cr=50000))
        self.m.poll()
        self.assertEqual(self.m.handover_due(limit=50000, again=10000), 51005)
        self.assertIsNone(self.m.handover_due(limit=50000, again=10000))          # asked once
        self.sub('agent-p1', 'ron-player', reply('p3', cr=58000))
        self.m.poll()
        self.assertIsNone(self.m.handover_due(limit=50000, again=10000))          # grown less than 10k
        self.sub('agent-p1', 'ron-player', reply('p4', cr=61000))
        self.m.poll()
        self.assertEqual(self.m.handover_due(limit=50000, again=10000), 61110)    # asked again

    def test_the_handover_limits(self):
        self.m.set(str(self.main))
        self.write(self.main, reply('m1'))
        asked = []
        for n, context in enumerate((14000, 27800, 28000, 33800, 34000)):
            self.sub('agent-p1', 'ron-player', reply('p%d' % n, inp=0, cw=0, cr=context))
            self.m.poll()
            asked.append(self.m.handover_due())
        self.assertEqual(asked, [None, None, 28000, None, 34000])

    def play(self, main_model, player_model, kind='ron-player', name='agent-p1'):
        self.m.set(str(self.main))
        self.write(self.main, reply('m-' + name, model=main_model))
        self.sub(name, kind, reply(name, model=player_model))
        self.m.poll()

    def test_mismatch_told_once(self):
        self.play('claude-haiku-5-5', 'claude-sonnet-5-6')
        self.assertEqual(self.m.model_mismatch(), ('Sonnet 5.6', 'Haiku 5.5'))
        self.assertIsNone(self.m.model_mismatch())
        self.sub('agent-p1', 'ron-player', reply('later', model='claude-sonnet-5-6'))
        self.m.poll()
        self.assertIsNone(self.m.model_mismatch())                     # the same player: told already
        self.play('claude-haiku-5-5', 'claude-opus-5-6', name='agent-p2')
        self.assertEqual(self.m.model_mismatch(), ('Opus 5.6', 'Haiku 5.5'))   # a fresh one is told anew

    def test_same_family_is_fine(self):
        self.play('claude-haiku-5-5', 'claude-haiku-4-5-20251001')
        self.assertIsNone(self.m.model_mismatch())

    def test_other_helpers_do_not_count(self):
        self.play('claude-haiku-5-5', 'claude-sonnet-5-6', kind='ron-eyes')
        self.assertIsNone(self.m.model_mismatch())

    def test_the_fresh_player_is_the_one_measured(self):
        self.m.set(str(self.main))
        self.sub('agent-p1', 'ron-player', reply('p1', cr=70000))
        self.m.poll()
        self.assertEqual(self.m.handover_due(limit=50000), 70110)
        self.sub('agent-p2', 'ron-player', reply('q1', cr=25000))      # the new player replied last
        self.m.poll()
        self.assertEqual(self.m.player().path.stem, 'agent-p2')
        self.assertIsNone(self.m.handover_due(limit=50000))
        self.sub('agent-p3', None, reply('r1', cr=99000))              # no meta file (yet): not a player
        self.m.poll()
        self.assertEqual(self.m.player().path.stem, 'agent-p2')


if __name__ == '__main__':
    unittest.main()
