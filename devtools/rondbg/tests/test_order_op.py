"""The order tool from the daemon to the game (OrderOps.op_order, the army op, the agent's 'order' job under node;
docs/wire-play.md, "Orders"; docs/research/orders.md): orders move only your own units, never touch the selection,
never mark the run altered; army is a short form of order, army with who stays a script order. The plans themselves
are tested in test_orders.py."""
import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
import mcp_tools  # noqa: E402
import orders  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import mode_rule  # noqa: E402
from game import AGENT_SRC  # noqa: E402
from _order_fixtures import ME, FakeGame, daemon, obj, world  # noqa: E402
from _order_harness import BLOCK_BEGIN, BLOCK_END, HARNESS  # noqa: E402


class OpOrderTest(unittest.TestCase):
    """op_order and op_army end to end on FakeGame."""
    def make(self, *a, **kw):
        """daemon() with its patches stopped when the test ends."""
        d = daemon(*a, **kw)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        return d

    def test_nothing_says_the_package_verdict(self):
        g = FakeGame()
        d = self.make(g, sight='engine')
        with mock.patch.object(Daemon, '_order_reads', lambda self, g, me, jobs, before=None:
                               [{'id': 1, 'orders': 0, 'first': None}]):
            rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('nothing', rep['data']['lines'][-1])
        self.assertIn('[package: accepted, grew 27 bytes]', rep['data']['lines'][-1])

    def test_order_not_altered(self):
        g = FakeGame()
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1 2', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(g.altered, [])
        self.assertEqual([k for k, _a in g.jobs], ['order'])
        kind, args = g.jobs[0]
        self.assertEqual((args['who'], args['ids'], args['code']), (ME - 1, [1, 2], 0x07))   # leader index
        data = rep['data']
        self.assertEqual((data['frame'], data['sent']), (901, [1, 2]))
        self.assertIn('move', data['lines'][0])
        self.assertEqual(len(data['lines']), 2)

    def test_order_refusal_is_one_line(self):
        d = self.make(FakeGame(refuse='pay'))
        rep = d.handle({'op': 'order', 'args': {'verb': 'train', 'ids': '2000', 'type': 'Hoplite'}})
        self.assertFalse(rep['ok'])
        self.assertIn('resources', rep['error'])
        self.assertNotIn('\n', rep['error'])

    def test_hidden_target_refused_before_any_job(self):
        g = FakeGame()
        d = self.make(g)
        rep = d.handle({'op': 'order', 'args': {'verb': 'attack', 'ids': '1', 'target': '2:5'}})
        self.assertFalse(rep['ok'])
        self.assertEqual(g.jobs, [])
        rep2 = d.handle({'op': 'order', 'args': {'verb': 'attack', 'ids': '1', 'target': '2:7'}})
        self.assertEqual(rep['error'].replace('2:5', 'T'), rep2['error'].replace('2:7', 'T'))

    def test_order_waits_online(self):
        g = FakeGame(mp=True)
        d = self.make(g)
        d.online = True
        d._mp_match = True
        with mock.patch.object(Daemon, '_order_wait', return_value={'frames': 20, 'ran': 20, 'ms': 600,
                                                                     'stalled': False}) as wait:
            rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        wait.assert_called_once()
        self.assertEqual(g.altered, [])

    def test_lmh_refuses_orders(self):
        g = FakeGame()
        d = self.make(g, play='lmh', sight='engine')
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1', 'x': 10, 'y': 12}})
        self.assertFalse(rep['ok'])
        self.assertIn('Play-by-LMH', rep['error'])
        self.assertEqual(g.jobs, [])

    def test_army_uses_order(self):
        g = FakeGame()
        d = self.make(g)
        follows = []
        d._set_follow = lambda who, ids: follows.append((who, list(ids)))
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 10, 'y': 12}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual([k for k, _a in g.jobs], ['order'])
        self.assertEqual(g.jobs[0][1]['ids'], [1, 2])                # your military units by default
        self.assertEqual(g.altered, [])
        self.assertEqual(follows, [(ME, [1, 2])])                    # the camera follows them, as rondbg's army does
        self.assertIn('camera follows them', ' '.join(rep['data']['lines']))
        d.handle({'op': 'army', 'args': {'order': 'attack-to', 'x': 10, 'y': 12, 'ids': '1'}})
        self.assertEqual(g.jobs[-1][1]['args'][5], 2)                # attack-move (ATTACK_TO)

    def test_explore_leaves_the_camera(self):
        # a scout sent exploring is not followed around the map; --who orders still are
        g = FakeGame()
        d = self.make(g, sight='engine')
        rep = d.handle({'op': 'army', 'args': {'order': 'explore', 'x': 10, 'y': 12, 'ids': '1'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('unit_explore_order(1, 1, 10, 12)', g.jobs[0][1]['line'])
        self.assertNotIn('camera follows', ' '.join(rep['data']['lines']))
        self.assertIsNone(getattr(d, '_follow', None))

    def test_explore_that_no_unit_took_fails(self):
        d = self.make(FakeGame(), sight='engine')
        gone = ['(1, 1,', '(1, 2,']

        def script(line, **kw):
            if any(words in line for words in gone):
                raise RuntimeError('no such unit')
        with mock.patch.object(d, 'op_eval', script):
            rep = d.handle({'op': 'army', 'args': {'order': 'explore', 'x': 10, 'y': 12, 'ids': '1 2'}})
            self.assertFalse(rep['ok'])
            self.assertEqual(rep['error'], 'explore: no unit was ordered: 1 (no such unit), 2 (no such unit)')
            gone.pop(0)
            rep = d.handle({'op': 'army', 'args': {'order': 'explore', 'x': 10, 'y': 12, 'ids': '1 2'}})
        self.assertEqual((rep['data']['ordered'], rep['data']['sent']), (1, [1]))
        self.assertIn('failed: 2 (no such unit)', rep['data']['lines'][0])

    def test_a_game_gone_mid_call_is_one_line(self):
        import daemon

        class InvalidOperationError(Exception):
            pass
        self.assertTrue(daemon.game_gone(InvalidOperationError('script has been destroyed')))
        self.assertFalse(daemon.game_gone(ValueError('bad id')))
        d = self.make(FakeGame(), sight='engine')
        with mock.patch.object(d, 'op_status', side_effect=InvalidOperationError('script has been destroyed')):
            rep = d.handle({'op': 'status', 'args': {}})
        self.assertFalse(rep['ok'])
        self.assertEqual(rep['error'], daemon.GAME_GONE)
        self.assertNotIn('trace', rep)

    def test_army_who_is_script(self):
        g = FakeGame()
        d = self.make(g, sight='engine')
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 10, 'y': 12, 'ids': '5', 'who': 2}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual([k for k, _a in g.jobs], ['console'])
        self.assertIn('unit_move_order(2, 5, 10, 12)', g.jobs[0][1]['line'])
        self.assertEqual(len(g.altered), 1)
        # explore has no command code: a script order too
        self.assertEqual(mode_rule('army', {'order': 'explore'}, 'wire', 'insight'), 'limited')
        self.assertEqual(mode_rule('army', {'order': 'move'}, 'wire', 'insight'), 'run')
        # In sight: script orders still fail closed (their limits are not built)
        d.sight = 'insight'
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 10, 'y': 12, 'ids': '5', 'who': 2}})
        self.assertFalse(rep['ok'])
        # multiplayer: refused, nothing sent
        g2 = FakeGame(mp=True)
        d2 = self.make(g2, sight='engine')
        with self.assertRaises(RuntimeError) as e:
            d2.op_army('move', 10, 12, ids='5', who=2)
        self.assertIn('multiplayer', str(e.exception))
        self.assertEqual(g2.jobs, [])
        self.assertEqual(g2.altered, [])


class TakeOpTest(unittest.TestCase):
    """Direct orders with `take`: the engine reads the units and picks them."""
    def make(self, units, held=()):
        g = FakeGame()
        d = daemon(g, sight='engine')
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        view = types.SimpleNamespace(t=60.0, me=ME, units=units, buildings=[], enemies=[],
                                     cities=[{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 20, 'radius': 12}],
                                     treasury={'food': 1})
        self.read = mock.patch.object(Daemon, '_take_view', return_value=view).start()
        mock.patch.object(Daemon, '_plan_holds', lambda self: (set(held), set())).start()
        self.addCleanup(mock.patch.stopall)
        return g, d

    @staticmethod
    def soldier(oid, x):
        return {'id': oid, 'type': 'Hoplite', 'type_index': 0x60, 'x': x, 'y': 10, 'military': True, 'idle': True,
                'job': 'idle', 'at': None, 'gathers': None, 'builds': None, 'inside': False}

    def test_direct_order_with_take(self):
        g, d = self.make([self.soldier(1, 90), self.soldier(2, 12), self.soldier(5, 11)], held={5})
        rep = d.handle({'op': 'order', 'args': {'verb': 'move', 'x': 10, 'y': 10, 'take': {'count': 1}}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['took'], [2])
        self.assertEqual(rep['data']['lines'][0], 'took #2 (idle)')
        self.assertEqual(g.jobs[0][1]['ids'], [2])

    def test_army_with_take(self):
        g, d = self.make([self.soldier(1, 90), self.soldier(2, 12)])
        rep = d.handle({'op': 'army', 'args': {'order': 'move', 'x': 10, 'y': 10, 'take': {'type': 'Hoplite'}}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['took'], [2, 1])
        self.assertEqual(rep['data']['lines'][0], 'took #1 2 (idle)')

    def test_direct_refusals(self):
        g, d = self.make([])
        for args, words in (({'take': {}}, 'no unit fits'),
                            ({'take': {'type': 'Dragons'}}, "no unit type 'Dragons'")):
            rep = d.handle({'op': 'order', 'args': dict({'verb': 'move', 'x': 1, 'y': 1}, **args)})
            self.assertIn(words, rep['error'])
        self.assertEqual(g.jobs, [])

    def test_ids_and_take_together_are_refused(self):
        g, d = self.make([])
        for op, args in (('order', {'verb': 'move', 'x': 1, 'y': 1, 'ids': '1', 'take': {}}),
                         ('order', {'verb': 'train', 'type': 'Citizen', 'take': {}}),
                         ('army', {'order': 'move', 'x': 1, 'y': 1, 'ids': '1', 'take': {}})):
            rep = d.handle({'op': op, 'args': args})
            self.assertFalse(rep['ok'])
            self.assertEqual(len(rep['error'].splitlines()), 1)
        self.assertEqual((g.jobs, self.read.call_count), ([], 0))

    def test_an_order_by_ids_reads_no_more(self):
        g, d = self.make([])
        d.handle({'op': 'order', 'args': {'verb': 'move', 'ids': '1', 'x': 1, 'y': 1}})
        self.assertEqual(self.read.call_count, 0)

    def test_mcp_has_take(self):
        for name in ('order', 'army'):
            self.assertIn('No count', mcp_tools.BY_NAME[name]['inputSchema']['properties']['take']['description'])


class CancelTest(unittest.TestCase):
    def test_the_undo_of_a_build_passes_unfinished_on(self):
        g = FakeGame()
        d = daemon(g)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        with self.assertRaises(ValueError) as e:
            d.op_order('disband', ids='2000', unfinished=True)         # finished: a disband would raze it
        self.assertIn('is finished', str(e.exception))
        self.assertEqual(g.jobs, [])


class InterfaceTest(unittest.TestCase):
    """The order and army tools' MCP schema and CLI arguments."""
    def test_mcp_and_cli(self):
        t = mcp_tools.BY_NAME['order']
        self.assertEqual(t['op'], 'order')
        self.assertEqual(t['inputSchema']['properties']['verb']['enum'], list(orders.VERBS_ALL))
        self.assertIn('who', mcp_tools.BY_NAME['army']['inputSchema']['properties'])
        op, args, _t = to_request(build_parser().parse_args(['order', 'move', '10', '12', '--ids', '1 2']))
        self.assertEqual((op, args), ('order', {'verb': 'move', 'x': 10, 'y': 12, 'ids': '1 2'}))
        op, args, _t = to_request(build_parser().parse_args(['order', 'train', '--ids', '2000', '--type', 'Citizen',
                                                             '--count', '5']))
        self.assertEqual(args, {'verb': 'train', 'ids': '2000', 'type': 'Citizen', 'count': 5})
        op, args, _t = to_request(build_parser().parse_args(['order', 'attack', '--ids', '1', '--target', '2:5',
                                                             '--queue']))
        self.assertEqual(args, {'verb': 'attack', 'ids': '1', 'target': '2:5', 'queue': True})
        op, args, _t = to_request(build_parser().parse_args(['army', 'move', '3', '4', '--who', '2']))
        self.assertEqual(args['who'], 2)
        # ids space-separated as several words, with commas, or one quoted word: every id kept
        for words in (['1', '2'], ['1,2'], ['1 2'], ['1,', '2']):
            op, args, _t = to_request(build_parser().parse_args(['order', 'stance', '--ids'] + words +
                                                                ['--stance', 'hold-fire']))
            self.assertEqual(args, {'verb': 'stance', 'ids': '1 2', 'stance': 'hold-fire'}, words)
            op, args, _t = to_request(build_parser().parse_args(['army', 'move', '3', '4', '--ids'] + words))
            self.assertEqual(args['ids'], '1 2', words)
        op, args, _t = to_request(build_parser().parse_args(['order', 'move', '--ids', '1', '2', '3', '--', '10', '12']))
        self.assertEqual((args['ids'], args['x'], args['y']), ('1 2 3', 10, 12))


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentOrderTest(unittest.TestCase):
    """The agent's Orders block run under node on fake memory (_order_harness.py)."""
    def test_order_job(self):
        src = AGENT_SRC
        begin, end = src.index(BLOCK_BEGIN), src.index(BLOCK_END)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'order_harness.js'
            script.write_text(HARNESS.replace('/*BLOCK*/', src[begin:end]), encoding='utf-8')
            w = world(seen={(3, 33)})
            w.objects[(3, 33)] = obj(3, 33)
            attack = orders.plan('attack', ME, {'ids': '1', 'target': '3:33'}, w)[0]
            self.assertEqual(attack['fn'], 0x009415E0)
            out = subprocess.run(['node', str(script), json.dumps(attack['args'])], capture_output=True, text=True,
                                 timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # the group: captains 1 and 2 (2 once), dead 4, another owner's 6 and 12 (past unit_mark) dropped
        self.assertTrue(r['move']['accepted'], r['move'])
        self.assertEqual(r['move']['sent'], [1, 2])
        self.assertEqual(sorted(d[0] for d in r['move']['dropped']), [4, 6, 12])
        self.assertEqual(r['move']['frame'], 77)
        call = r['moveCalls'][-1]
        # this = command_manager; group +0x0C count, +0x4A who, +0x8CC ids, +0x00 Group::vftable; then the args
        self.assertEqual(call[:6], ['move', 0xE8FF60, 2, 0, [1, 2], 0xB47C34])
        self.assertEqual(call[6:], [2016, 2400, 2, 0, 0, 1, -1, -1, 0])
        self.assertEqual(r['moveCalls'][0], ['accept', 0xE8FF60])
        # soldiers: unit 3's captain is 1 (get_captain, the named function), sent once with 1 itself; unit 5's
        # captain cannot be found: dropped
        self.assertEqual(r['soldier']['sent'], [1])
        self.assertEqual([d[0] for d in r['soldier']['dropped']], [5])
        self.assertIn(['captain', 0x5300], r['soldierCalls'])
        self.assertEqual(r['notAccepted']['refused'], 'not_accepted')
        self.assertEqual(r['full']['refused'], 'package_full')
        self.assertTrue(r['train']['accepted'], r['train'])
        self.assertIn(['pay', 0x7800, 0, -1, -1, 1], r['trainCalls'])
        self.assertIn(['can_queue', 0x6000, 0x40], r['trainCalls'])
        self.assertEqual(r['trainCalls'][-1], ['queue_up', 2, 0x40, 2])
        self.assertEqual(r['poor']['refused'], 'pay')
        # a 'pay' refusal carries the cost (get_cost(r, who, -1, -1, 0, 1, -1), as can_pay_cost asks) and the stock
        self.assertEqual(r['poor']['cost'], [135, 0, 0, 0, 0, 0])
        self.assertEqual(r['poor']['stock'], [120, 300, 0, 0, 0, 0])
        self.assertIn(['cost', 0x7900, 0, 0, -1, -1, 0, 1, -1], r['poorCalls'])
        self.assertIn('short 15f', orders.refusal('pay', 'Citizen', None, r['poor']))
        # an undone build's cancel: sent on a construction site, never on a finished building
        self.assertTrue(r['cancelSite']['accepted'], r['cancelSite'])
        self.assertEqual(r['cancelDone']['refused'], 'finished')
        self.assertIn('finished', orders.refusal('finished'))
        # the city limit, as Options::picked_spot checks it: a city type at the limit is refused; the exempt type
        # (the Forbidden City) and a type whose +0x64 is not is_city are not checked; under the limit it passes
        self.assertEqual(r['city']['refused'], 'city_limit')
        self.assertIn(['at_city_limit', 0xE3A390], r['cityCalls'])
        self.assertTrue(r['cityExempt']['accepted'], r['cityExempt'])
        self.assertTrue(r['cityRoom']['accepted'], r['cityRoom'])
        self.assertTrue(r['notCity']['accepted'], r['notCity'])
        self.assertEqual(r['researched']['refused'], 'researched')
        self.assertIn(['has_tech', 0xE3A390, 0x231], r['researchedCalls'])
        self.assertNotIn('avail', [c[0] for c in r['researchedCalls']])
        self.assertTrue(r['research']['accepted'], r['research'])
        asked = [c[0] for c in r['researchCalls'] if c[0] in ('has_tech', 'avail', 'researching')]
        self.assertEqual(asked, ['has_tech', 'avail', 'researching'])
        self.assertEqual(orders.refusal('researched', 'General Staff (Military 1, The Art of War)'),
                         'refused: General Staff (Military 1, The Art of War) is already researched')
        self.assertEqual(orders.queue_why({'researched': True, 'avail': 4}), 'already researched')
        self.assertEqual(orders.queue_why({'researching': True, 'avail': 4}), 'being researched')
        self.assertEqual(r['cannot']['refused'], 'can_queue')
        # each building's reason: unknown without the is_active slot and queue_fail (the generic line stays)
        self.assertEqual(r['cannot']['buildings'], [{'building': True, 'active': None, 'fail': None}])
        self.assertEqual(orders.refusal('can_queue', 'Musketeer', None, r['cannot']),
                         'refused: ' + orders.REFUSED['can_queue'].format(t='Musketeer'))
        # a construction site is named as one; a finished building gives can_queue's reason (queue_fail 2)
        self.assertEqual(r['why']['buildings'], [{'building': True, 'active': False, 'fail': 2},
                                                 {'building': True, 'active': True, 'fail': 2}])
        self.assertEqual(orders.refusal('can_queue', 'Supply Wagon', None, r['why']),
                         'refused: none of these buildings can queue Supply Wagon now: #2001 is still being built (a '
                         'construction site trains and researches nothing until it is finished); #2002 has a full '
                         'queue (a University: at most 7 Scholars inside and queued)')
        # too few resources, and the building is a construction site anyway: both said
        self.assertEqual(r['whyPoor']['refused'], 'pay')
        self.assertTrue(orders.refusal('pay', 'Catapult', None, r['whyPoor']).endswith(
            '(short 15f); and #2001 is still being built (a construction site trains and researches nothing until '
            'it is finished)'), orders.refusal('pay', 'Catapult', None, r['whyPoor']))
        self.assertEqual(r['gatherFull']['refused'], 'full')
        self.assertIn(['gatherers', 0x6100, 0, 0], r['gatherCalls'])
        self.assertTrue(r['unqueue']['accepted'], r['unqueue'])
        self.assertEqual(r['unqueueCalls'][-1], ['unqueue', 0x6000, 1])
        self.assertEqual(r['unqueueForeign']['refused'], 'no_valid')
        self.assertEqual(r['strayWrites'], 0)
        # the package's growth against the layouts: a group alone is 'dropped' even when it is longer than the
        # command (halt: 3 + 4 >= 1 + 3); padding only online; a repeated group (3 bytes) is accepted
        self.assertEqual(r['halt']['refused'], 'dropped')
        self.assertFalse(r['halt']['accepted'])
        self.assertEqual(r['guardSolo']['refused'], 'size_mismatch')
        self.assertTrue(r['guardMp']['accepted'], r['guardMp'])
        self.assertTrue(r['patrolRepeat']['accepted'], r['patrolRepeat'])
        # attack 3:33 as plan() makes it: cmd 04, +1 ox 33, +5 whom 2 (player 3's leader index), +9 exclude 0,
        # +0xD QueuePos 2 (what process_attack hands to Group::action_attack(ox, whom, 1, q, exclude))
        self.assertTrue(r['attack']['accepted'], r['attack'])
        self.assertEqual(r['attackCalls'][-1], ['attack', '04' + '21000000' + '02000000' + '00000000' + '02000000'])
        # order use sell: the leader (leaders_va + who * leader_bytes) as the first argument, nothing sent by id
        self.assertTrue(r['sell']['accepted'], r['sell'])
        self.assertEqual(r['sell']['sent'], [])
        self.assertEqual(r['sellCalls'][-1], ['sell', 0xE3A390, 1, 0])
        self.assertTrue(r['cast']['accepted'], r['cast'])
        self.assertEqual(r['badCast']['refused'], 'spell_invalid')
        self.assertIn(['validate', 1, 0x281, -1, -1], r['castCalls'])
        self.assertNotIn(['spell', 0x282, 5, 1], r['castCalls'])        # refused: never sent


class CapLineTest(unittest.TestCase):
    """leaderdata.cap_line: the line the train order's reply adds at the population cap. It sits with the op tests
    because only OrderOps.op_order's reply uses it."""
    def test_cap_line(self):
        from leaderdata import cap_line
        self.assertIsNone(cap_line(30, 35, 200))
        self.assertIsNone(cap_line(30, 0, 200))
        self.assertIn('Military research at the Library', cap_line(35, 35, 200))
        self.assertIn('35 of 35', cap_line(35, 35, None))
        self.assertIn("the game's population limit", cap_line(200, 200, 200))


if __name__ == '__main__':
    unittest.main()
