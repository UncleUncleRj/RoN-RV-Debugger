"""The order tool's plans (orders.py): the game's own player commands from code, planned before anything is sent
(docs/wire-play.md, "Orders"; docs/research/orders.md). The verbs and the functions they name, the checks a click
would make, and the outcome lines. Orders move only your own units and buildings; on In sight a target you do not
see is refused exactly like one that is not there. The daemon op, army and the agent's 'order' job are tested in
test_order_op.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from daemon import Daemon  # noqa: E402
import orders  # noqa: E402
import orderwords  # noqa: E402
from _order_fixtures import ME, P, S, FakeWorld, obj, world  # noqa: E402


class VerbsTest(unittest.TestCase):
    """The verbs and the game's functions and addresses they name, against the shipped symbols."""
    def test_verbs_cover_spec(self):
        first = {'move', 'attack', 'patrol', 'guard', 'halt', 'stance', 'gather', 'build', 'repair', 'train',
                 'research', 'unqueue', 'rally', 'garrison', 'eject'}
        self.assertEqual(set(orders.VERBS) - set(orders.MORE_VERBS), first)     # the rest: test_wire_units
        self.assertEqual(len(orders.VERBS), 15 + len(orders.MORE_VERBS))
        # every verb names a CommandManager::issue_* function in the game's symbols
        for verb in orders.VERBS:
            va = orders.SPECS[verb]['fn']
            self.assertTrue(S.name_at(va).startswith('CommandManager::issue_'), (verb, S.name_at(va)))

    def test_addresses_are_the_named_ones(self):
        self.assertEqual(S.name_at(orders.CHECK_ACCEPT), 'CommandManager::check_accept_issue')
        self.assertEqual(S.name_at(orders.COMMAND_MANAGER), 'command_manager')
        self.assertEqual(S.name_at(orders.PACKAGE_SIZE), 'command_manager+0x38')     # CommandPackage::size
        self.assertEqual(S.name_at(orders.GROUP_VTABLE), "Group::`vftable'")
        self.assertEqual(S.name_at(orders.UNIT_MARK_VA), 'objects+0x15C')
        self.assertEqual(S.name_at(orders.FN['researching']), 'LeaderData::researching')
        self.assertEqual(S.name_at(orders.FN['has_tech']), 'LeaderData::has_tech')
        self.assertEqual(S.name_at(orders.FN['type_avail']), 'LeaderData::type_avail')
        self.assertEqual(S.name_at(orders.FN['can_queue']), 'BuildData::can_queue')
        self.assertEqual(S.name_at(orders.FN['num_gatherers']), 'BuildData::num_gatherers')
        self.assertEqual([S.name_at(v) for v in orders.PAY_FNS], ['TypeData::can_pay_cost'])
        self.assertEqual(sorted(S.name_at(v) for v in orders.CAPTAIN_FNS),
                         ['ObjectData::get_captain', 'UnitData::get_captain'])


class SiteTest(unittest.TestCase):
    """Citizens to a site already there: what a click on the building sends."""
    def sites(self, **kw):
        w = world(**kw)
        for oid in (2002, 2004):
            w.objects[(ME, oid)] = dict(w.objects[(ME, oid)], built=oid == 2004)
        w.objects[(2, 2003)] = dict(w.objects[(2, 2003)], built=False)
        return w

    def test_build_at_a_site_sends_order_6(self):
        j, = orders.plan('build', ME, {'ids': '1 3', 'target': 2002}, self.sites())
        # CommandManager::issue_swarm_around(ox, whom, QUEUE_NEW, BUILD_AT), the Citizens only
        self.assertEqual((j['fn'], j['code'], j['len'], j['args']), (0x009416B0, 0x06, 0x11, [2002, ME - 1, 2, 6]))
        self.assertEqual((j['ids'], j['verb'], j['target']), ([3], 'build', (ME, 2002)))
        self.assertIn('not Citizens', j['notes'][0])

    def test_build_at_an_allys_site_only(self):
        j, = orders.plan('build', ME, {'ids': '3', 'target': '2:2003'}, self.sites(friends={2}, seen={(2, 2003)}))
        self.assertEqual(j['args'], [2003, 1, 2, 6])
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '3', 'target': '2:2003'}, self.sites(seen={(2, 2003)}))
        self.assertIn('ally', str(e.exception))

    def test_repair_on_an_unfinished_site_does_the_same(self):
        j, = orders.plan('repair', ME, {'ids': '3', 'target': 2002}, self.sites())
        self.assertEqual((j['code'], j['args']), (0x06, [2002, ME - 1, 2, 6]))
        with self.assertRaises(ValueError) as e:
            orders.plan('repair', ME, {'ids': '1', 'target': 2002}, self.sites())
        self.assertIn('only Citizens', str(e.exception))

    def test_repair_on_a_finished_building_stays_13(self):
        j, = orders.plan('repair', ME, {'ids': '3', 'target': 2004}, self.sites())
        self.assertEqual((j['code'], j['args']), (0x06, [2004, ME - 1, 2, 13]))

    def test_build_target_finished_is_refused(self):
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '3', 'target': 2004}, self.sites())
        self.assertIn('use repair', str(e.exception))

    def test_build_target_takes_no_type_or_tile_and_a_building(self):
        for args in ({'type': 'Farm'}, {'x': 1, 'y': 1}):
            with self.assertRaises(ValueError) as e:
                orders.plan('build', ME, dict(args, ids='3', target=2002), self.sites())
            self.assertIn('not both', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '3', 'target': 1}, self.sites())
        self.assertIn('building', str(e.exception))


    def test_an_unread_alliance_is_not_a_refusal_of_it(self):
        w = self.sites(seen={(2, 2003)})
        w.is_ally = lambda who: None
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '3', 'target': '2:2003'}, w)
        self.assertIn('is your ally ' + orderwords.UNREAD, str(e.exception))
        self.assertNotIn('not your ally', str(e.exception))

    def test_an_undos_disband_never_razes(self):
        jobs = orders.plan('disband', ME, {'ids': '2002', 'unfinished': True}, self.sites())
        self.assertEqual(jobs[0]['checks'], [{'check': 'unfinished', 'id': 2002}])
        w = self.sites()
        for built, words in ((True, 'is finished'), (None, orderwords.UNREAD)):
            w.built = lambda who, oid: built
            with self.assertRaises(ValueError) as e:
                orders.plan('disband', ME, {'ids': '2002', 'unfinished': True}, w)
            self.assertIn(words, str(e.exception))
        # your own disband razes as before
        self.assertEqual(orders.plan('disband', ME, {'ids': '2004'}, self.sites())[0]['checks'], [])


class PlanTest(unittest.TestCase):
    """orders.plan(): the job layouts, and the refusals a click in the game would make."""
    def test_move_layout(self):
        jobs = orders.plan('move', ME, {'ids': '1 2', 'x': 10, 'y': 12}, world())
        self.assertEqual(len(jobs), 1)
        j = jobs[0]
        self.assertEqual((j['code'], j['len'], j['ids'], j['group']), (0x07, 0x16, [1, 2], True))
        self.assertEqual(j['fn'], 0x00941720)
        # x, y as world units (tile * 192 + 96), QUEUE_NEW, a = b = 0, MOVE_TO, no formation, e = 0
        self.assertEqual(j['args'], [10 * 192 + 96, 12 * 192 + 96, 2, 0, 0, 1, -1, -1, 0])
        self.assertEqual(orders.plan('move', ME, {'ids': [1], 'x': 3, 'y': 4, 'queue': True}, world())[0]['args'][2], 1)

    def test_attack_object_and_tile(self):
        w = world(seen={(2, 5)})
        j = orders.plan('attack', ME, {'ids': '1', 'target': '2:5'}, w)[0]
        self.assertEqual((j['code'], j['fn'], j['args']), (0x04, 0x009415E0, [5, 1, 0, 2]))   # whom = leader index
        j = orders.plan('attack', ME, {'ids': '1', 'x': 7, 'y': 8}, w)[0]
        self.assertEqual((j['code'], j['args'][5]), (0x07, 2))                                 # ATTACK_TO
        j = orders.plan('attack', ME, {'ids': '1', 'target': '2:5', 'siege': True}, w)[0]
        self.assertEqual((j['code'], j['fn'], j['args']), (0x05, 0x00941650, [5, 1, 2]))

    def test_order_refuses_foreign_unit(self):
        with self.assertRaises(ValueError) as e:
            orders.plan('move', ME, {'ids': '1 2:5', 'x': 10, 'y': 12}, world())
        self.assertIn('not your unit', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('train', ME, {'ids': '2:2003', 'type': 'Hoplite'}, world())
        self.assertIn('not your unit', str(e.exception))

    def test_order_hidden_and_missing_refuse_alike(self):
        w = world(seen=())                    # enemy unit 5 is alive but not in sight; 2:7 does not exist
        msgs = []
        for target in ('2:7', '2:5'):
            with self.assertRaises(ValueError) as e:
                orders.plan('attack', ME, {'ids': '1', 'target': target}, w)
            msgs.append(str(e.exception).replace(target, 'T'))
        self.assertEqual(msgs[0], msgs[1])
        # on Engine an unseen target may be named (guard), but the game attacks only what you see: an explicit
        # refusal there; a missing one is refused with the same words as on In sight
        jobs = orders.plan('guard', ME, {'ids': '1', 'target': '2:5'}, world(insight=False))
        self.assertEqual(jobs[0]['target'], (2, 5))
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2:5'}, world(insight=False))
        self.assertIn('not in sight of your player', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2:7'}, world(insight=False))
        self.assertEqual(str(e.exception).replace('2:7', 'T'), msgs[0])

    def test_attack_checks_like_the_interface(self):
        # Console::execute_at_cursor sends an attack only on an enemy's object your player sees; the command itself
        # checks neither: an attack the interface would not allow is still sent, and no unit keeps an order
        w = world(seen={(2, 5)}, friends={2})
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2:5'}, w)
        self.assertIn('not at war', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2:5', 'siege': True}, w)
        self.assertIn('not at war', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2'}, w)                      # your own unit 2
        self.assertIn('your own', str(e.exception))
        # an ally's unit you do not see: In sight still says only "nothing there that you can see"
        with self.assertRaises(ValueError) as e:
            orders.plan('attack', ME, {'ids': '1', 'target': '2:5'}, world(seen=(), friends={2}))
        self.assertEqual(str(e.exception), orders.HIDDEN % '2:5')
        # attack-move to a tile is not limited by either
        self.assertEqual(orders.plan('attack', ME, {'ids': '1', 'x': 30, 'y': 30}, w)[0]['code'], 0x07)

    def test_is_enemy_reads_both_diplos(self):
        mem = {}

        class G:
            base = 0x400000

            def read(self, addr, n):
                return mem.get(addr, 1).to_bytes(4, 'little', signed=True)[:n]
        gw = orders.GameWorld(None, G(), 4, True)          # you: player 4 (leader 3)
        lead = lambda a, b: orders.LEADERS_VA + a * orders.LEADER_BYTES + 0x74 + 4 * b    # noqa: E731
        mem[lead(3, 2)], mem[lead(2, 3)] = 2, 2             # player 3: allied both ways
        mem[lead(3, 0)], mem[lead(0, 3)] = 1, 0             # player 1: at war on their side
        self.assertFalse(gw.is_enemy(3))
        self.assertTrue(gw.is_enemy(1))
        self.assertFalse(gw.is_enemy(2))                    # peace both ways (1)
        self.assertFalse(gw.is_enemy(4))                    # yourself
        self.assertEqual([gw.is_ally(w) for w in (3, 1, 2, 4)], [True, False, False, False])
        G.read = lambda self, addr, n: (_ for _ in ()).throw(MemoryError('unread'))
        self.assertEqual((gw.is_ally(3), gw.is_enemy(3)), (None, False))

    def test_own_only_targets_ask_no_sight(self):
        w = world()
        for verb in ('gather', 'repair', 'garrison'):
            with self.assertRaises(ValueError) as e:
                orders.plan(verb, ME, {'ids': '3', 'target': '2:2003'}, w)
            self.assertIn('your own', str(e.exception))
        self.assertEqual(w.asked, [])            # no sight test, no lookup: nothing about player 2 is told

    def test_order_splits_large_groups(self):
        many = [obj(ME, i) for i in range(10, 138)]
        w = FakeWorld(many)
        jobs = orders.plan('move', ME, {'ids': [u['id'] for u in many], 'x': 5, 'y': 5}, w)
        self.assertGreaterEqual(len(jobs), 2)
        sent = [i for j in jobs for i in j['ids']]
        self.assertEqual(sorted(sent), list(range(10, 138)))
        self.assertEqual(len(sent), len(set(sent)))
        for j in jobs:
            # what this job may add to the package: the group (3 + 2n, up to 2 padding) and the command (+ 2)
            self.assertEqual(j['budget'], 3 + 2 * len(j['ids']) + 2 + j['len'] + 2)
            self.assertLessEqual(j['budget'], orders.PACKAGE_MAX // 2)

    def test_dead_ids_are_left_out(self):
        # a unit that died since the last read is left out (named in the sent line), as a selection loses it; the
        # order is refused only when none of the ids is there
        jobs = orders.plan('move', ME, {'ids': '1 11 2', 'x': 10, 'y': 12}, world())
        self.assertEqual(jobs[0]['ids'], [1, 2])
        self.assertEqual(jobs[0]['missing'], [11])
        line = orders.sent_line(jobs[0], {'sent': [1, 2], 'frame': 5})
        self.assertIn('left out: 11 (not there: dead)', line)
        with self.assertRaises(ValueError) as e:
            orders.plan('move', ME, {'ids': '11 12', 'x': 10, 'y': 12}, world())
        self.assertIn('not there', str(e.exception))
        self.assertIn('none of the 2', str(e.exception))

    def test_squads_are_named(self):
        # 6 soldiers sent as 2 squad captains: the line says so instead of looking like 4 lost ids
        job = {'verb': 'move', 'code': 0x07, 'kind': 'unit', 'group': True, 'ids': [29, 30, 31, 32, 33, 34],
               'tile': (10, 12), 'target': None, 'type': None, 'object': None, 'missing': []}
        line = orders.sent_line(job, {'sent': [29, 32], 'frame': 5})
        self.assertIn('6 units in 2 squads', line)
        self.assertNotIn('squads', orders.sent_line(dict(job, ids=[29, 32]), {'sent': [29, 32], 'frame': 5}))

    def test_build_checks_the_city_limit(self):
        jobs = orders.plan('build', ME, {'ids': '3', 'type': 'Farm', 'x': 10, 'y': 12}, world())
        self.assertEqual([c['check'] for c in jobs[0]['checks']], ['avail', 'city', 'pay'])
        a = orders.job_args(jobs[0], 0)
        self.assertEqual((a['fn']['at_city_limit'], a['city_fns'], a['city_exempt']),
                         (0x006E0D30, [0x00472BC0], 0x213))
        self.assertIn('city limit', orders.refusal('city_limit', 'Small City'))

    def test_build_refuses_blocked_site(self):
        w = world(blocked=(31, 'BLOCKED_OUTSIDE_RADIUS'))
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '3', 'type': 'Barracks', 'x': 12, 'y': 14}, w)
        self.assertIn('BLOCKED_OUTSIDE_RADIUS', str(e.exception))
        j = orders.plan('build', ME, {'ids': '3', 'type': 'Barracks', 'x': 12, 'y': 14}, world())[0]
        x, y = 12 * 192 + 96, 14 * 192 + 96
        self.assertEqual((j['code'], j['len'], j['args']), (0x19, 0x19, [x, y, x, y, 0x1A0, 2]))
        self.assertEqual([c['check'] for c in j['checks']], ['avail', 'city', 'pay'])

    def test_build_is_for_citizens(self):
        # Group::action_swarm_around only moves units other than Citizens to the site: refused, or left out
        with self.assertRaises(ValueError) as e:
            orders.plan('build', ME, {'ids': '1', 'type': 'Farm', 'x': 10, 'y': 12}, world())
        self.assertIn('only Citizens build', str(e.exception))
        j = orders.plan('build', ME, {'ids': '1 3', 'type': 'Farm', 'x': 10, 'y': 12}, world())[0]
        self.assertEqual(j['ids'], [3])
        self.assertIn('not Citizens, left out (they cannot build): 1', j['notes'])

    def test_types_must_fit_the_verb(self):
        with self.assertRaises(ValueError):
            orders.plan('build', ME, {'ids': '3', 'type': 'Hoplite', 'x': 1, 'y': 1}, world())
        with self.assertRaises(ValueError):
            orders.plan('research', ME, {'ids': '2000', 'type': 'Hoplite'}, world())
        with self.assertRaises(ValueError) as e:
            orders.plan('train', ME, {'ids': '1', 'type': 'Hoplite'}, world())
        self.assertIn('building', str(e.exception))
        with self.assertRaises(ValueError) as e:
            orders.plan('move', ME, {'ids': '2000', 'x': 1, 'y': 1}, world())
        self.assertIn('unit', str(e.exception))

    def test_train_research_checks(self):
        j = orders.plan('train', ME, {'ids': '2000', 'type': 'Hoplite', 'count': 5}, world())[0]
        self.assertEqual((j['code'], j['len'], j['args']), (0x18, 9, [0x40, 5]))
        self.assertEqual([c['check'] for c in j['checks']], ['pay', 'can_queue'])
        j = orders.plan('research', ME, {'ids': '2000', 'type': 'Bronze Working'}, world())[0]
        self.assertEqual(j['args'], [0x230, 1])
        self.assertEqual([c['check'] for c in j['checks']], ['researched', 'avail', 'researching', 'pay', 'can_queue'])

    def test_gather_checks_full_and_takes_a_tile(self):
        j = orders.plan('gather', ME, {'ids': '3', 'target': '2001'}, world())[0]
        self.assertEqual((j['code'], j['args']), (0x13, [2001, 2]))
        self.assertEqual(j['checks'], [{'check': 'full', 'target': 2001}])
        j = orders.plan('gather', ME, {'ids': '3', 'x': 20, 'y': 21}, world())[0]
        self.assertEqual(j['args'][0], 2001)
        # the house at (19, 21) is on the tile but takes no gatherers: the farm one tile away is chosen
        j = orders.plan('gather', ME, {'ids': '3', 'x': 19, 'y': 21}, world())[0]
        self.assertEqual(j['args'][0], 2001)
        for x, y in ((60, 60), (20 + orders.GATHER_RADIUS + 1, 20)):     # only a house; the farm too far
            with self.assertRaises(ValueError) as e:
                orders.plan('gather', ME, {'ids': '3', 'x': x, 'y': y}, world())
            self.assertIn('takes gatherers', str(e.exception))

    def test_other_verbs(self):
        w = world(seen={(2, 5)})
        self.assertEqual(orders.plan('halt', ME, {'ids': '1'}, w)[0]['args'], [])
        self.assertEqual(orders.plan('stance', ME, {'ids': '1', 'stance': 'hold-fire'}, w)[0]['args'], [5])
        self.assertEqual(orders.plan('stance', ME, {'ids': '3', 'stance': 'build'}, w)[0]['args'], [2])
        self.assertEqual(orders.plan('patrol', ME, {'ids': '1', 'x': 2, 'y': 3}, w)[0]['args'],
                         [2 * 192 + 96, 3 * 192 + 96, 2])
        self.assertEqual(orders.plan('guard', ME, {'ids': '1', 'target': '2'}, w)[0]['args'], [2, 0, 2])
        j = orders.plan('repair', ME, {'ids': '3', 'target': '2000'}, w)[0]
        self.assertEqual((j['code'], j['fn'], j['args']), (0x06, 0x009416B0, [2000, 0, 2, 13]))
        self.assertEqual(orders.plan('garrison', ME, {'ids': '1', 'target': '2000'}, w)[0]['args'], [2000, 0, 2])
        self.assertEqual(orders.plan('rally', ME, {'ids': '2000', 'x': 4, 'y': 5}, w)[0]['args'],
                         [4 * 192 + 96, 5 * 192 + 96, 0, 0])
        self.assertEqual(orders.plan('eject', ME, {'ids': '2000'}, w)[0]['args'], [0, -1, -1, -1])
        j = orders.plan('unqueue', ME, {'ids': '2000', 'slot': 1}, w)[0]
        self.assertEqual((j['group'], j['object'], j['args'], j['len'], j['budget']), (False, 2000, [1], 0xF, 0x11))
        with self.assertRaises(ValueError):
            orders.plan('unqueue', ME, {'ids': '2000 2001'}, w)
        with self.assertRaises(ValueError):
            orders.plan('move', ME, {'ids': '1', 'x': 100, 'y': 3}, w)                     # off the map
        with self.assertRaises(ValueError):
            orders.plan('dance', ME, {'ids': '1'}, w)


class OutcomeTest(unittest.TestCase):
    """The refusal text and the outcome line read back after an order."""
    def test_pay_refusal_shows_cost_and_stock(self):
        res = {'cost': [135, 0, 0, 0, 0, 0], 'stock': [120, 300, 50, 0, 0, 0]}
        line = orders.refusal('pay', 'Citizen', None, res)
        self.assertIn('too few resources for Citizen: costs 135f, you have 120f (short 15f)', line)
        self.assertEqual(orders.refusal('pay', 'Citizen'), 'refused: too few resources for Citizen')
        self.assertEqual(orders.refusal('pay', 'Citizen', None, {'cost': None}), 'refused: too few resources for '
                         'Citizen')

    def test_outcome_reads_what_each_unit_took(self):
        # read before and after: a unit still on its old first order (same object) or still idle did not take it;
        # a build the game dropped reads "nothing", not "1 of 4 have an order now (GatherOrder 1)"
        reads = [{'id': 13, 'orders': 1, 'first': 'GatherOrder', 'ptr': 0x500,
                  'was': {'orders': 1, 'ptr': 0x500, 'first': 'GatherOrder'}}]
        reads += [{'id': i, 'orders': 0, 'first': None, 'ptr': None, 'was': {'orders': 0, 'ptr': None}}
                  for i in (14, 15, 16)]
        line = orders.outcome_line('build', reads)
        self.assertIn('nothing: none of the 4 took the order', line)
        self.assertIn('GatherOrder 1', line)
        self.assertIn('idle 3', line)
        took = [{'id': 1, 'orders': 1, 'first': 'BuildOrder', 'ptr': 0x700, 'was': {'orders': 1, 'ptr': 0x500}},
                {'id': 2, 'orders': 1, 'first': 'BuildOrder', 'ptr': 0x710, 'was': None},
                {'id': 3, 'orders': 2, 'first': 'GatherOrder', 'ptr': 0x500, 'was': {'orders': 1, 'ptr': 0x500}},
                {'id': 4, 'orders': 1, 'first': 'GatherOrder', 'ptr': 0x600, 'was': {'orders': 1, 'ptr': 0x600}}]
        line = orders.outcome_line('build', took)
        self.assertIn('3 of 4 took the order', line)
        self.assertIn('1 did not (still: GatherOrder 1)', line)

    def test_outcome_lines(self):
        self.assertIn('2 of 2', orders.outcome_line('move', [{'id': 1, 'orders': 1, 'first': 'MoveOrder'},
                                                             {'id': 2, 'orders': 1, 'first': 'MoveOrder'}]))
        self.assertIn('nothing', orders.outcome_line('attack', [{'id': 1, 'orders': 0, 'first': None}]))
        self.assertIn('1 -> 2', orders.outcome_line('train', [{'id': 2000, 'queued_before': 1, 'queued': 2}]))
        self.assertIn('nothing', orders.outcome_line('train', [{'id': 2000, 'queued_before': 1, 'queued': 1}]))
        self.assertIn('halted', orders.outcome_line('halt', [{'id': 1, 'orders': 0, 'first': None}]))
        # verbs not read back never say "nothing", whatever the queue reads say
        for verb in ('rally', 'eject', 'stance'):
            line = orders.outcome_line(verb, [{'id': 2000, 'queued_before': 1, 'queued': 1}])
            self.assertIn('sent (%s is not read back)' % verb, line)
            self.assertNotIn('nothing', line)

    def test_order_reads_count_every_id(self):
        # 30 units, each with one order (a MoveOrder by its vtable): all 30 read, not a sample
        mv = S.addr("MoveOrder::`vftable'")
        mem = {}
        objs, arr = 0x10000, 0x20000
        mem[0x00C0618C] = objs
        mem[objs + 0x14] = arr
        for i in range(30):
            u = 0x30000 + 0x100 * i
            mem[arr + 4 * i] = u
            mem[u + 0xD8], mem[u + 0xDC] = 1, u + 0x80
            mem[u + 0x80 + 8] = u + 0xC0
            mem[u + 0xC0] = mv

        class G:
            base = 0x400000

            def read(self, addr, n):
                out = b''
                for a in range(addr, addr + n, 4):
                    out += mem.get(a, 0).to_bytes(4, 'little')
                return out[:n]
        d = Daemon(sym=S, types=P)
        reads = d._order_reads(G(), ME, [{'kind': 'unit', 'ids': list(range(30)), 'object': None}])
        self.assertEqual(len(reads), 30)
        self.assertEqual({r['first'] for r in reads}, {'MoveOrder'})
        self.assertIn('30 of 30', orders.outcome_line('move', reads))


if __name__ == '__main__':
    unittest.main()
