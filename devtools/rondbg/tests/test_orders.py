"""The order tool (orders.py, OrderOps.op_order, the agent's 'order' job): the game's own player commands from code
(docs/wire-play.md, "Orders"; docs/research/orders.md). Orders move only your own units and buildings, never touch
the selection, never mark the run altered; on In sight a target you do not see is refused exactly like one that
is not there; army is a short form of order, army with who stays a script order."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import MAP, PDB  # noqa: E402
from daemon import Daemon  # noqa: E402
from pdbtypes import PdbTypes  # noqa: E402
import mcp_tools  # noqa: E402
import orders  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import mode_rule  # noqa: E402
from symbols import Symbols  # noqa: E402
from game import AGENT_SRC  # noqa: E402

ENGINE = Path(__file__).resolve().parents[1]
S = Symbols.load(MAP)
P = PdbTypes.load(PDB)

ME = 1
TYPES = {('Citizen', 'unit'): 0x32, ('Hoplite', 'unit'): 0x40, ('Barracks', 'building'): 0x1A0,
         ('Farm', 'building'): 0x1A5, ('Bronze Working', 'tech'): 0x230}


def obj(who, oid, kind=None, x=10, y=10, military=True, name='Hoplite'):
    kind = kind or ('building' if oid >= 2000 else 'unit')
    return {'who': who, 'id': oid, 'kind': kind, 'x': x, 'y': y, 'military': military and kind == 'unit',
            'type': name, 'type_index': {'Citizen': 0x32}.get(name, 0x60)}


class FakeWorld:
    """What plan() asks the game: objects by (player, id), sight, type names, the map, the placement check."""
    def __init__(self, objects=(), seen=(), insight=True, blocked=(0, 'BLOCKED_NONE'), tiles=(100, 100),
                 friends=()):
        self.objects = {(o['who'], o['id']): o for o in objects}
        self.friends = set(friends)
        self.seen = set(seen)
        self.insight = insight
        self.blocked_verdict = blocked
        self.tiles = tiles
        self.asked = []

    def object(self, who, oid):
        return self.objects.get((who, oid))

    def is_enemy(self, who):
        return who != ME and who not in self.friends

    def sees(self, who, oid):
        self.asked.append((who, oid))
        return (who, oid) in self.seen

    def type_index(self, name, kind):
        for (n, k), i in TYPES.items():
            if n.lower() == str(name).lower():
                if k != kind:
                    raise ValueError('%s is not a %s type' % (name, kind))
                return i
        raise ValueError('no %s type named %r' % (kind, name))

    def type_name(self, index):
        return {i: n for (n, _k), i in TYPES.items()}.get(index)

    def map_tiles(self):
        return self.tiles

    def blocked(self, index, x, y):
        return self.blocked_verdict

    def own_building_at(self, x, y):
        # the same choice as GameWorld (orders.nearest_gathering, its radius); takes gatherers: the 'gathers' flag
        own = [o for o in self.objects.values() if o['who'] == ME and o['kind'] == 'building']
        return orders.nearest_gathering(own, x, y, lambda b: b.get('gathers', False))


OWN = [obj(ME, 1), obj(ME, 2), obj(ME, 3, military=False, name='Citizen'), obj(ME, 2000, name='Barracks'),
       dict(obj(ME, 2001, x=20, y=20, name='Farm'), gathers=True), obj(ME, 2002, x=19, y=21, name='House'),
       obj(ME, 2004, x=60, y=60, name='House')]
ENEMY = [obj(2, 5, x=30, y=30), obj(2, 2003, x=40, y=40, name='Barracks')]


def world(**kw):
    return FakeWorld(OWN + ENEMY, **kw)


class VerbsTest(unittest.TestCase):
    def test_verbs_cover_spec(self):
        first = {'move', 'attack', 'patrol', 'guard', 'halt', 'stance', 'gather', 'build', 'repair', 'train',
                 'research', 'unqueue', 'rally', 'garrison', 'eject'}
        self.assertEqual(set(orders.VERBS) - set(orders.MORE_VERBS), first)     # the rest: test_wire_units
        self.assertEqual(len(orders.VERBS), 15 + len(orders.MORE_VERBS))
        # every verb names the CommandManager::issue_* function the ledger gives for it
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


class PlanTest(unittest.TestCase):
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
        # checks neither (live 2026-12-02-009: an attack on player 3 was sent, and no unit kept an order)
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
    def test_pay_refusal_shows_cost_and_stock(self):
        res = {'cost': [135, 0, 0, 0, 0, 0], 'stock': [120, 300, 50, 0, 0, 0]}
        line = orders.refusal('pay', 'Citizen', None, res)
        self.assertIn('too few resources for Citizen: costs 135f, you have 120f (short 15f)', line)
        self.assertEqual(orders.refusal('pay', 'Citizen'), 'refused: too few resources for Citizen')
        self.assertEqual(orders.refusal('pay', 'Citizen', None, {'cost': None}), 'refused: too few resources for '
                         'Citizen')

    def test_outcome_reads_what_each_unit_took(self):
        # read before and after: a unit still on its old first order (same object) or still idle did not take it;
        # a build the game dropped read as "1 of 4 have an order now (GatherOrder 1)" before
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


# -- the daemon op ----------------------------------------------------------------------------------------------------

class FakeRpc:
    def __init__(self, mp=False):
        self.mp = mp

    def status(self):
        return {'mp': self.mp, 'playing': True, 'frame': 900, 'paused': False, 'pumpCalls': 1}


class FakeGame:
    def __init__(self, mp=False, refuse=None):
        self.rpc = FakeRpc(mp)
        self.altered = []
        self.info = {}
        self.jobs = []
        self.pid = 3
        self.run = None
        self.owned = True
        self.refuse = refuse
        self.sym = S

    def alive(self):
        return True

    def needs_stop(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'order':
            if self.refuse:
                return {'ok': False, 'frame': 901, 'accepted': False, 'refused': self.refuse, 'sent': [],
                        'dropped': []}
            return {'ok': True, 'frame': 901, 'accepted': True, 'grew': 27, 'sent': list(args['ids']),
                    'dropped': []}
        return {'ret': 1, 'lines': ['ok'], 'frame': 901}


Fn = namedtuple('Fn', 'name params')


class FakeAtlas:
    def script_function(self, name):
        return Fn(name, ['player', 'unit', 'x', 'y'])

    def near_functions(self, name):
        return []


def daemon(game, sight='insight', play='wire', w=None):
    d = Daemon(sym=S, types=P)
    d.game = game
    d.play_mode, d.sight = play, sight
    w = w or world(insight=sight == 'insight')
    patches = [mock.patch.object(Daemon, '_me', lambda self, g: ME),
               mock.patch.object(Daemon, '_order_world', lambda self, g, me, insight: w),
               mock.patch.object(Daemon, '_order_reads', lambda self, g, me, jobs, before=None: []),
               mock.patch.object(Daemon, '_units_of', lambda self, g, who: [dict(o) for o in OWN + ENEMY
                                                                             if o['who'] == who and
                                                                             o['kind'] == 'unit']),
               mock.patch.object(Daemon, 'atlas', lambda self: FakeAtlas()),
               mock.patch.object(Daemon, '_settle', staticmethod(lambda g, passes=4, limit_s=0.5: None))]
    for p in patches:
        p.start()
    d._patches = patches
    return d


class OpOrderTest(unittest.TestCase):
    def make(self, *a, **kw):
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
        self.assertEqual(follows, [(ME, [1, 2])])                    # the camera follows them, as rondbg's army did
        self.assertIn('camera follows them', ' '.join(rep['data']['lines']))
        d.handle({'op': 'army', 'args': {'order': 'attack-to', 'x': 10, 'y': 12, 'ids': '1'}})
        self.assertEqual(g.jobs[-1][1]['args'][5], 2)                # attack-move (ATTACK_TO)

    def test_explore_leaves_the_camera(self):
        # a scout sent exploring is not followed around the map (the person's correction); --who orders still are
        g = FakeGame()
        d = self.make(g, sight='engine')
        rep = d.handle({'op': 'army', 'args': {'order': 'explore', 'x': 10, 'y': 12, 'ids': '1'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertIn('unit_explore_order(1, 1, 10, 12)', g.jobs[0][1]['line'])
        self.assertNotIn('camera follows', ' '.join(rep['data']['lines']))
        self.assertIsNone(getattr(d, '_follow', None))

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


class InterfaceTest(unittest.TestCase):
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


# -- the agent's order job under node ------------------------------------------------------------------------------

BLOCK_BEGIN = '// ---- Orders'
BLOCK_END = '// ---- end of Orders'

HARNESS = r'''
const NULL = null;
const IMG = 0x400000;
function va(x) { return mk(x); }
function toVa(p) { return p.v >= 0x400000 && p.v < 0x1000000 ? p.v : null; }
function frame() { return 77; }
const mem = {};                       // address -> byte
const writes = [];
function rdN(v, n) { let x = 0; for (let i = n - 1; i >= 0; i--) { if (!((v + i) in mem)) throw new Error('access violation 0x' + (v + i).toString(16)); x = x * 256 + mem[v + i]; } return x; }
function wrN(v, n, x) { writes.push(v); x = x >>> 0; for (let i = 0; i < n; i++) { mem[v + i] = x & 0xFF; x = Math.floor(x / 256); } }
function mk(v) {
  return {
    v: v, add(n) { return mk(v + n); }, isNull() { return v === 0; }, toString() { return '0x' + v.toString(16); },
    readPointer() { return mk(rdN(v, 4)); }, readU8() { return rdN(v, 1); },
    readS8() { const x = rdN(v, 1); return x >= 0x80 ? x - 0x100 : x; },
    readS16() { const x = rdN(v, 2); return x >= 0x8000 ? x - 0x10000 : x; },
    readS32() { const x = rdN(v, 4); return x >= 0x80000000 ? x - 0x100000000 : x; },
    writeS32(x) { wrN(v, 4, x); }, writeU8(x) { wrN(v, 1, x); }, writeS16(x) { wrN(v, 2, x); },
    writePointer(p) { wrN(v, 4, p.v); },
  };
}
function put32(a, x) { for (let i = 0; i < 4; i++) { mem[a + i] = (x >>> (8 * i)) & 0xFF; } }
function put16(a, x) { mem[a] = x & 0xFF; mem[a + 1] = (x >> 8) & 0xFF; }
const calls = [];
let accept = 1, size = 0;
function grow(n) { size += n; put16(0xE8FF98, size); }
const fns = {
  0x940A70: (cm) => { calls.push(['accept', cm.v]); return accept; },
  0x941720: (cm, g, ...rest) => {
    const n = g.add(0xC).readS32(), who = g.add(0x4A).readU8(), ids = [];
    for (let i = 0; i < n; i++) ids.push(g.add(0x8CC + 2 * i).readS16());
    calls.push(['move', cm.v, n, who, ids, g.readPointer().v].concat(rest));
    grow(3 + 2 * n + 0x16); },
  0x941BE0: (cm, g, t, num) => { calls.push(['queue_up', g.add(0xC).readS32(), t, num]); grow(3 + 2 * g.add(0xC).readS32() + 9); },
  0x942C40: (cm, o, slot) => { calls.push(['unqueue', o.v, slot]); grow(0xF); },
  0x942A80: (cm, leader, good, flags) => { calls.push(['sell', leader.v, good, flags]); grow(0xD); },
  0x941B80: (cm, g, t, id, who, x, y) => { calls.push(['spell', t, id, who]); grow(3 + 2 * g.add(0xC).readS32() + 0x15); },
  0x7095E0: (g, t, id, who, x, y) => { calls.push(['validate', g.add(0xC).readS32(), t, id, who]); return t === 0x282 ? 1 : 0; },
  0x941A20: (cm, g, ox, q) => { calls.push(['gather', ox, q]); grow(3 + 2 + 9); },
  0x9418D0: (cm, g) => { grow(3 + 2 * g.add(0xC).readS32()); },                 // halt: the group kept, command dropped
  0x941ED0: (cm, g) => { grow(3 + 2 * g.add(0xC).readS32() + 0xD + 3); },       // guard: 3 padding bytes after
  0x941800: (cm, g) => { grow(3 + 0xA); },                                       // patrol: a repeated group
  // CommandManager::issue_attack as its machine code writes the command (0x009415E0): [ebp-0x14] = 4, then
  // ox -> -0x13, whom -> -0xF, arg 4 -> -0xB, arg 5 -> -7: 0x11 bytes
  0x9415E0: (cm, g, ox, whom, a4, a5) => {
    const b = [4];
    for (const v of [ox, whom, a4, a5]) for (let i = 0; i < 4; i++) b.push((v >>> (8 * i)) & 0xFF);
    calls.push(['attack', b.map((x) => (x < 16 ? '0' : '') + x.toString(16)).join('')]);
    grow(3 + 2 * g.add(0xC).readS32() + 0x11); },
  0x610AB0: (self) => { calls.push(['captain', self.v]); return self.v === 0x5300 ? 1 : -1; },
  0x667570: (t, who, a, b, c) => { calls.push(['pay', t.v, who, a, b, c]); return t.v === 0x7900 ? 0 : 1; },
  0x6DB510: (l, t, a, b, c) => { calls.push(['researching', l.v, t, a, b, c]); return 0; },
  0x6E0C80: (l, t) => { calls.push(['has_tech', l.v, t]); return t === 0x231 ? 1 : 0; },   // 0x231 researched
  0x6E33A0: (l, t, a) => { calls.push(['avail', l.v, t, a]); return 4; },
  0x62DA00: (b, t) => { calls.push(['can_queue', b.v, t]); return b.v === 0x6000 ? 1 : 0; },
  0x630450: (b, a, c) => { calls.push(['gatherers', b.v, a, c]); return 5; },
  0x472BC0: (t) => { calls.push(['is_city', t.v]); return 1; },
  0x6E0D30: (l) => { calls.push(['at_city_limit', l.v]); return atLimit; },
  0x664090: (t, r, who, a, b, c, d, e) => {
    calls.push(['cost', t.v, r, who, a, b, c, d, e]); return r === 0 ? 135 : 0; },
};
let atLimit = 1;
function NativeFunction(addr, ret, args, conv) {
  const f = fns[addr.v];
  if (!f) throw new Error('no function at ' + addr);
  return (...a) => f(...a);
}
let allocs = 0x90000;
const Memory = {alloc(n) { const p = allocs; allocs += n + 0x10; for (let i = 0; i < n; i++) mem[p + i] = 0xCC; return mk(p); }};
const keep = [];
/*BLOCK*/
// leader 0's objects at 0x3000, unit_mark 10
put32(0xC0AB84, 0x3000); put32(0xC0ACCC, 10);
for (let i = 0; i < 2100 * 4; i++) mem[0x3000 + i] = 0;
const objs = {1: 0x5100, 2: 0x5200, 3: 0x5300, 4: 0x5400, 5: 0x5500, 6: 0x5600, 12: 0x5C00, 2000: 0x6000, 2001: 0x6100,
              2002: 0x6200};
for (const [id, p] of Object.entries(objs)) {
  put32(0x3000 + 4 * id, p);
  for (let i = 0; i < 0x100; i++) mem[p + i] = 0;
  put32(p, 0x50000); mem[p + 8] = 1; mem[p + 9] = 0; put16(p + 0x8E, 0x8000);       // alive, leader 0, a captain
}
mem[0x5600 + 9] = 1;                  // unit 6: another leader's object in this slot
mem[0x5400 + 8] = 0;                  // unit 4: dead
put16(0x5300 + 0x8E, 1);              // unit 3: a soldier; get_captain answers captain 1
put16(0x5500 + 0x8E, 1);              // unit 5: a soldier whose captain cannot be found (-1)
mem[0x6100 + 0x80] = 5;               // building 2001: room for 5 gatherers
for (let i = 0; i < 0x200; i++) mem[0x50000 + i] = 0;
put32(0x50000 + 0xE4, 0x610AB0); put32(0x50000 + 0x3C, 0x41C000);
put32(0xE85DDC, 0x7000); put32(0x7000 + 4 * 0x40, 0x7800); put32(0x7000 + 4 * 0x41, 0x7900);
put32(0x7000 + 4 * 0x230, 0x7800); put32(0x7000 + 4 * 0x231, 0x7800);      // two techs
for (let i = 0; i < 0x100; i++) mem[0x71000 + i] = 0;
put32(0x7800, 0x71000); put32(0x7900, 0x71000); put32(0x71000 + 0x84, 0x667570);
put32(0x71000 + 0x78, 0x664090);
// type 0x42: a city type (vtable +0x64 = BuildTypeData::is_city)
put32(0x7000 + 4 * 0x42, 0x7A00); put32(0x7A00, 0x72000);
for (let i = 0; i < 0x100; i++) mem[0x72000 + i] = 0;
put32(0x72000 + 0x64, 0x472BC0); put32(0x72000 + 0x84, 0x667570);
for (let i = 0; i < 0x80; i++) mem[0xE3A390 + i] = 0;
// leader 0's stock (+0x6EB8 -> words xor 0x8221): 120 food, 300 timber
put32(0xE3A390 + 0x6EB8, 0x8000);
for (let r = 0; r < 6; r++) put32(0x8000 + 4 * r, [120, 300, 0, 0, 0, 0][r] ^ 0x8221);
put16(0xE8FF98, 0);
const A = {who: 0, objects_va: 0xC0AB84, unit_mark_va: 0xC0ACCC, building_first: 2000, leaders_va: 0xE3A390,
           leader_bytes: 0x6EEC, types_ref: 0xE85DDC, size_va: 0xE8FF98, package_max: 0x200,
           command_manager: 0xE8FF60, check_accept: 0x940A70, group_vtable: 0xB47C34, group_bytes: 0x9D4,
           captain_fns: [0x610AB0], pay_fns: [0x667570], self_fns: [0x41C000], cost_fns: [0x664090],
           city_fns: [0x472BC0], city_exempt: 0x213, stock_off: 0x6EB8, stock_key: 0x8221,
           fn: {researching: 0x6DB510, has_tech: 0x6E0C80, type_avail: 0x6E33A0, can_queue: 0x62DA00,
                num_gatherers: 0x630450, at_city_limit: 0x6E0D30}};
const out = {};
out.move = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1, 2, 4, 6, 12, 2], fn_va: 0x941720,
  args: [2016, 2400, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
out.moveCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.soldier = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [3, 5, 1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
out.soldierCalls = calls.splice(0);
accept = 0;
out.notAccepted = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
accept = 1; calls.splice(0);
size = 0x1F0; put16(0xE8FF98, size);
out.full = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941720,
  args: [1, 2, 2, 0, 0, 1, -1, -1, 0], len: 0x16, budget: 40, checks: []}));
size = 0; put16(0xE8FF98, 0);
out.train = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000, 2002], fn_va: 0x941BE0,
  args: [0x40, 2], len: 9, budget: 20, checks: [{check: 'pay', type: 0x40}, {check: 'can_queue', type: 0x40}]}));
out.trainCalls = calls.splice(0);
out.poor = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x41, 1], len: 9, budget: 20, checks: [{check: 'pay', type: 0x41}]}));
out.poorCalls = calls.splice(0);
// research: a tech the leader has is refused before anything else is asked (can_make would say queue_fail 1)
const researchChecks = (t) => [{check: 'researched', type: t}, {check: 'avail', type: t},
  {check: 'researching', type: t}, {check: 'pay', type: t}, {check: 'can_queue', type: t}];
out.researched = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x231, 1], len: 9, budget: 20, checks: researchChecks(0x231)}));
out.researchedCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.research = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0,
  args: [0x230, 1], len: 9, budget: 20, checks: researchChecks(0x230)}));
out.researchCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
const cityJob = {kind: 'building', group: true, ids: [2000], fn_va: 0x941BE0, args: [0x42, 1], len: 9, budget: 20,
  checks: [{check: 'city', type: 0x42}]};
out.city = orderRun(Object.assign({}, A, cityJob));
out.cityCalls = calls.splice(0);
out.cityExempt = orderRun(Object.assign({}, A, cityJob, {city_exempt: 0x42}));
atLimit = 0;
out.cityRoom = orderRun(Object.assign({}, A, cityJob));
out.notCity = orderRun(Object.assign({}, A, cityJob, {args: [0x40, 1], checks: [{check: 'city', type: 0x40}]}));
calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.cannot = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2002], fn_va: 0x941BE0,
  args: [0x40, 1], len: 9, budget: 20, checks: [{check: 'can_queue', type: 0x40}]}));
calls.splice(0);
// each building's reason: 2001 a construction site (vtable +0x4C = WallData::is_active, flags +8 bit 4 clear), 2002
// finished (bit 4 set) with queue_fail 2; the vtable is copied so the other objects keep theirs
for (let i = 0; i < 0x200; i++) mem[0x51000 + i] = mem[0x50000 + i];
put32(0x51000 + 0x4C, 0x472350);
put32(0x6100, 0x51000); put32(0x6200, 0x51000);
mem[0x6100 + 8] = 1; mem[0x6200 + 8] = 1 | 4;
put32(0xCAB3A4, 2);
out.why = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2001, 2002], fn_va: 0x941BE0,
  args: [0x40, 1], len: 9, budget: 20, checks: [{check: 'can_queue', type: 0x40}], active_fns: [0x472350],
  queue_fail_va: 0xCAB3A4}));
out.whyPoor = orderRun(Object.assign({}, A, {kind: 'building', group: true, ids: [2001], fn_va: 0x941BE0,
  args: [0x41, 1], len: 9, budget: 20, checks: [{check: 'pay', type: 0x41}, {check: 'can_queue', type: 0x41}],
  active_fns: [0x472350], queue_fail_va: 0xCAB3A4}));
put32(0x6100, 0x50000); put32(0x6200, 0x50000);
calls.splice(0);
out.gatherFull = orderRun(Object.assign({}, A, {kind: 'unit', group: true, ids: [1], fn_va: 0x941A20,
  args: [2001, 2], len: 9, budget: 20, checks: [{check: 'full', target: 2001}]}));
out.gatherCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.unqueue = orderRun(Object.assign({}, A, {kind: 'building', group: false, ids: [], object: 2000, fn_va: 0x942C40,
  args: [1], len: 0xF, budget: 0x11, checks: []}));
out.unqueueCalls = calls.splice(0);
out.unqueueForeign = orderRun(Object.assign({}, A, {kind: 'building', group: false, ids: [], object: 2005,
  fn_va: 0x942C40, args: [1], len: 0xF, budget: 0x11, checks: []}));
size = 0; put16(0xE8FF98, 0);
const two = {kind: 'unit', group: true, ids: [1, 2], checks: []};
out.halt = orderRun(Object.assign({}, A, two, {fn_va: 0x9418D0, args: [], len: 1, budget: 12}));
out.guardSolo = orderRun(Object.assign({}, A, two, {fn_va: 0x941ED0, args: [1, 0, 2], len: 0xD, budget: 30}));
size = 0; put16(0xE8FF98, 0);
out.guardMp = orderRun(Object.assign({}, A, two, {mp: true, fn_va: 0x941ED0, args: [1, 0, 2], len: 0xD,
  budget: 30}));
out.patrolRepeat = orderRun(Object.assign({}, A, two, {fn_va: 0x941800, args: [1, 2, 2], len: 0xA, budget: 20}));
calls.splice(0);
size = 0; put16(0xE8FF98, 0);
out.attack = orderRun(Object.assign({}, A, two, {fn_va: 0x9415E0, args: JSON.parse(process.argv[2]), len: 0x11,
  budget: 40}));
out.attackCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
// a Market trade (order use): the command's first argument is your LeaderData, no group (docs/research/buttons.md)
out.sell = orderRun(Object.assign({}, A, {kind: 'leader', group: false, ids: [], object: null, fn_va: 0x942A80,
  args: [1, 0], len: 0xD, budget: 0xF, checks: []}));
out.sellCalls = calls.splice(0);
size = 0; put16(0xE8FF98, 0);
// a cast: GroupOut::validate_spell on our group first (as Options::target_spell), 0 = valid
const castJob = {kind: 'unit', group: true, ids: [1], fn_va: 0x941B80, validate_va: 0x7095E0, len: 0x15, budget: 40,
  checks: []};
out.cast = orderRun(Object.assign({}, A, castJob, {args: [0x281, -1, -1, 0, 0]}));
out.badCast = orderRun(Object.assign({}, A, castJob, {args: [0x282, 5, 1, 0, 0]}));
out.castCalls = calls.splice(0);
// nothing outside our own group buffer and the stubs' package size was written
out.strayWrites = writes.filter((a) => !(a >= 0x90000 && a < 0xA0000) && !(a >= 0xE8FF98 && a < 0xE8FF9A)).length;
console.log(JSON.stringify(out));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentOrderTest(unittest.TestCase):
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
    def test_cap_line(self):
        from leaderdata import cap_line
        self.assertIsNone(cap_line(30, 35, 200))
        self.assertIsNone(cap_line(30, 0, 200))
        self.assertIn('Military research at the Library', cap_line(35, 35, 200))
        self.assertIn('35 of 35', cap_line(35, 35, None))
        self.assertIn("the game's population limit", cap_line(200, 200, 200))


if __name__ == '__main__':
    unittest.main()
