"""Wire's commands for units and buildings (docs/research/wire-units.md): disband, cancel (166 QUEUE), alarm and
all clear, back to work, formation, rotate, about face, advance, auto-explore and repeat, attack ground, follow,
explore to, flee to, the aircraft commands, transport and disembark, trade, come out, clear rally. Each plans the
bytes the click sends, with the click's own checks and the selection traps handled; the agent job's paths run
under node with fakes."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import buttons  # noqa: E402
import orders  # noqa: E402
from _order_fixtures import ENEMY, ME, OWN, S, FakeGame, FakeWorld, daemon, obj  # noqa: E402
from _order_harness import ENGINE, HARNESS  # noqa: E402
from game import AGENT_SRC  # noqa: E402

AIRBASE, CARRIER = 2010, 7


class UnitWorld(FakeWorld):
    """FakeWorld plus the pure reads these verbs ask: fields by (player, id, offset), positions, city alarms,
    territory owners."""
    def __init__(self, *a, fields=None, cities=None, territory=None, **kw):
        super().__init__(*a, **kw)
        self.fields = dict(fields or {})
        self.cities = dict(cities or {})
        self.ter = dict(territory or {})
        self.me = ME

    def field(self, who, oid, off, fmt):
        if (who, oid) not in self.objects:
            return None
        return self.fields.get((who, oid, off), 0 if off not in (orders.U_INSIDE,) else -1)

    def position(self, who, oid):
        o = self.objects.get((who, oid))
        return None if o is None else (int(o['x'] * 192 + 96), int(o['y'] * 192 + 96))

    def city_alarm(self, city):
        return self.cities.get(city)

    def territory(self, x, y):
        return self.ter.get((x, y))

    def state(self, name, oid):
        if name == 'alarm':
            city = self.field(ME, oid, orders.B_CITY, '<h')
            return self.city_alarm(city)
        off, fmt, mask = orders.STATE_READS[name]
        v = self.field(ME, oid, off, fmt)
        return v if v is None or mask is None else bool(v & mask)


def uworld(**kw):
    extra = [obj(ME, 9, name='Citizen'), dict(obj(ME, 2010, name='Airbase')), obj(ME, CARRIER, name='Carrier'),
             obj(2, 2011, name='Market', x=50, y=50)]
    objs = OWN + ENEMY + extra
    for o in objs:
        o.setdefault('type_index', 0x32 if o['type'] == 'Citizen' else 0x40)
    return UnitWorld(objs, **kw)


def plan(verb, w=None, **args):
    return orders.plan(verb, ME, args, w or uworld())


class SpecTest(unittest.TestCase):
    def test_every_new_verb_names_its_issue_function(self):
        # each fn is the CommandManager::issue_* the census names (rise_z.map); 'cancel' plans the stop spell and the
        # unit unqueue (no group), 'repeat' the unit mask and the Airbase build mask
        want = {'disband': 'issue_disband', 'cancel': 'issue_stop_spell', 'alarm': 'issue_alarm',
                'all-clear': 'issue_alarm', 'back-to-work': 'issue_eject_all', 'formation': 'issue_form',
                'rotate': 'issue_form', 'about-face': 'issue_move_to', 'advance': 'issue_move_to',
                'auto-explore': 'issue_unitmask', 'repeat': 'issue_unitmask', 'attack-ground': 'issue_attack_ground',
                'follow': 'issue_follow', 'explore-to': 'issue_move_to', 'flee-to': 'issue_move_to',
                'air-strike': 'issue_flight', 'transfer': 'issue_flight', 'air-patrol': 'issue_launch_patrol',
                'scramble': 'issue_scramble', 'recall': 'issue_recall', 'transport': 'issue_set_transport',
                'disembark': 'issue_move_to', 'trade': 'issue_trade', 'come-out': 'issue_come_out',
                'clear-rally': 'issue_gather_point'}
        self.assertEqual(set(want), set(orders.MORE_VERBS))
        for v, name in want.items():
            self.assertEqual(S.name_at(orders.SPECS[v]['fn']), 'CommandManager::' + name, v)
        self.assertEqual(S.name_at(orders.UNQUEUE_UNIT['fn']), 'CommandManager::issue_unqueue')
        self.assertEqual(S.name_at(orders.BUILDMASK['fn']), 'CommandManager::issue_buildmask')
        self.assertEqual(S.name_at(orders.AI_CLEAR['fn']), 'CommandManager::issue_unitmask')

    def test_the_checks_name_their_functions(self):
        self.assertEqual(S.name_at(orders.VALIDATE_DISBAND), 'GroupOut::validate_disband')
        self.assertEqual(S.name_at(orders.VERIFY_TRADE), 'Console::verify_trade')
        self.assertEqual(S.name_at(orders.FN_MORE['is_peace']), 'LeaderData::is_peace')
        self.assertEqual(S.name_at(orders.FN_MORE['is_map_unit']), 'ObjectData::is_map_unit')
        self.assertTrue(S.name_at(orders.FN_MORE['can_carry']).startswith('ObjectData::can_carry'))
        self.assertEqual([S.name_at(v) for v in orders.GARRISON_FNS], ['WallData::get_garrison_limit'])
        self.assertEqual(S.name_at(orders.GAMEC_REF), 'GameAccessConst::gamec')
        self.assertEqual(S.name_at(orders.LEADERSC_REF), 'GameAccessConst::leadersc')
        self.assertEqual(S.name_at(orders.CONSOLE_REF), 'MiscAccess::console')

    def test_angles_are_the_buttons(self):
        # Options::exec pushes these for LEFT / RIGHT (0x0071A9CD..0x0071AA99)
        self.assertEqual([orders.angle_units(d) & 0xFFFFFFFF for d in (-15, -5, -30, -45, 15, 5, 30, 45)],
                         [0xF5555556, 0xFC71C71D, 0xEAAAAAAB, 0xE0000000, 0x0AAAAAAA, 0x038E38E3, 0x15555555,
                          0x20000000])

    def test_project(self):
        # x + d sin(a), y - d cos(a): angle 0 faces up the map (y falls), a quarter turn faces +x
        self.assertEqual(orders.project(1000, 1000, 0, 192), (1000, 808))
        self.assertEqual(orders.project(1000, 1000, 0x40000000, 192), (1192, 1000))
        self.assertEqual(orders.project(1000, 1000, 0, -192), (1000, 1192))


class PlanTest(unittest.TestCase):
    def test_disband_units_all_and_validated(self):
        j, = plan('disband', ids='1 2')
        self.assertEqual((j['code'], j['len'], j['args'], j['kind'], j['ids']), (0x15, 5, [1], 'unit', [1, 2]))
        a = orders.job_args(j, ME - 1)
        self.assertEqual((a['validate_va'], a['validate_args'], a['validate_refusal']),
                         (0x0070A4A0, [], 'disband_invalid'))
        self.assertEqual(j['read'], 'alive')

    def test_disband_buildings_one_at_a_time(self):
        jobs = plan('disband', ids='2000 2002')
        self.assertEqual([j['ids'] for j in jobs], [[2000], [2002]])
        self.assertTrue(all(j['independent'] and j['kind'] == 'building' for j in jobs))
        self.assertEqual(jobs[0]['read'], 'building_queue')
        with self.assertRaisesRegex(ValueError, 'not both'):
            plan('disband', ids='1 2000')
        with self.assertRaisesRegex(ValueError, 'not your unit'):
            plan('disband', ids='2:5')

    def test_cancel_is_unqueue_or_stop_spell(self):
        w = uworld(fields={(ME, CARRIER, orders.U_QUEUED): 2})
        jobs = plan('cancel', w, ids='%d 1 2' % CARRIER)
        unq, stop = jobs
        # the carrier: CommandManager::issue_unqueue(UnitOut const *, int), no group
        self.assertEqual((unq['fn'], unq['code'], unq['len'], unq['group'], unq['object'], unq['kind']),
                         (0x00942CE0, 0x30, 0xF, False, CARRIER, 'unit'))
        self.assertEqual(unq['read'], 'unit_queue')
        # the rest: issue_stop_spell on a group
        self.assertEqual((stop['fn'], stop['code'], stop['ids'], stop['group']), (0x00941E30, 0x1D, [1, 2], True))
        # a building: its unqueue at the slot
        b, = plan('cancel', ids='2000', slot=2)
        self.assertEqual((b['verb'], b['fn'], b['object'], b['args'], b['label']),
                         ('unqueue', 0x00942C40, 2000, [2], 'cancel'))

    def test_alarm_once_per_city_and_only_where_it_differs(self):
        f = {(ME, 2000, orders.B_CITY): 0, (ME, 2002, orders.B_CITY): 0, (ME, 2004, orders.B_CITY): 1}
        w = uworld(fields=f, cities={0: False, 1: True})
        j, = plan('alarm', w, ids='2000 2002 2004')
        self.assertEqual((j['code'], j['len'], j['ids'], j['read'], j['want']), (0x1B, 1, [2000], 'alarm', True))
        self.assertIn('#2004: alarm already raised in its city', j['notes'])
        j, = plan('all-clear', w, ids='2000 2004')
        self.assertEqual(j['ids'], [2004])
        with self.assertRaisesRegex(ValueError, 'no alarm raised'):
            plan('all-clear', w, ids='2000')
        with self.assertRaisesRegex(ValueError, "the all clear is a city's"):
            plan('all-clear', w, ids='3')
        j, = plan('alarm', w, ids='3 9')           # Citizens: Group::action_alarm_peasant
        self.assertEqual((j['kind'], j['ids']), ('unit', [3, 9]))

    def test_back_to_work_and_clear_rally(self):
        j, = plan('back-to-work', ids='2000')
        self.assertEqual((j['fn'], j['code'], j['args']), (0x00941CA0, 0x1A, [1, -1, -1, -1]))
        j, = plan('clear-rally', ids='2000')
        self.assertEqual((j['fn'], j['code'], j['args']), (0x00941B20, 0x16, [-1, -1, 0, 0]))

    def test_formation_and_rotate(self):
        j, = plan('formation', ids='1 2', type='envelop')
        self.assertEqual((j['code'], j['len'], j['args'], j['read']), (0x03, 0xD, [2, 0, 2], 'form'))
        self.assertEqual(plan('formation', ids='1', type='previous')[0]['args'][0], -3)
        self.assertEqual(plan('formation', ids='1', type='next', queue=True)[0]['args'], [-1, 0, 1])
        with self.assertRaisesRegex(ValueError, 'no formation'):
            plan('formation', ids='1', type='square')
        j, = plan('rotate', ids='1', angle=-45)
        self.assertEqual(j['args'], [-2, -0x20000000, 1])     # FORM_SAME, the Alt-left angle, Alt ? 0 : 1
        with self.assertRaisesRegex(ValueError, 'needs --angle'):
            plan('rotate', ids='1')

    def test_about_face_and_advance(self):
        w = uworld(fields={(ME, 1, orders.U_ANGLE): 0x40000000})     # unit 1 faces +x
        j, = plan('advance', w, ids='9 1 2')
        x, y = 10 * 192 + 96 + 0x480, 10 * 192 + 96
        # issue_move_to(x, y, q, a 1, b angle, ATTACK_TO, -1, -1, 0), Citizen 9 left out
        self.assertEqual(j['args'], [x, y, 2, 1, 0x40000000, orders.ATTACK_TO, -1, -1, 0])
        self.assertEqual(j['ids'], [1, 2])
        self.assertIn('Citizens left out: 9', j['notes'])
        j, = plan('about-face', w, ids='1')
        self.assertEqual(j['args'][:2], [10 * 192 + 96 - 192, y])
        with self.assertRaisesRegex(ValueError, 'only Citizens'):
            plan('advance', w, ids='9')

    def test_auto_explore_sends_only_what_differs(self):
        w = uworld(fields={(ME, 1, orders.U_MASKS): orders.AUTO_EXPLORE})
        j, = plan('auto-explore', w, ids='1 2')
        self.assertEqual((j['code'], j['len'], j['ids'], j['args'], j['want']),
                         (0x20, 9, [2], [0x100, 1], True))
        self.assertIn('auto explore already on: 1', j['notes'])
        j, = plan('auto-explore', w, ids='1 2', off=True)
        self.assertEqual(j['ids'], [1])
        with self.assertRaisesRegex(ValueError, 'already on'):
            plan('auto-explore', w, ids='1')
        # the button's toggle (order use): on unless every one is on
        self.assertEqual(plan('auto-explore', w, ids='1', toggle=True)[0]['want'], False)

    def test_repeat_for_aircraft_and_airbase(self):
        j, = plan('repeat', ids='1')
        self.assertEqual((j['fn'], j['args'], j['read']), (0x00941F30, [0x200000, 1], 'repeat_air'))
        j, = plan('repeat', ids=str(AIRBASE))
        self.assertEqual((j['fn'], j['code'], j['args'], j['read']), (0x00941F80, 0x21, [0x80, 0], 'repeat_base'))

    def test_transport_sets(self):
        j, = plan('transport', ids='1 2', off=True)
        self.assertEqual((j['code'], j['len'], j['args'], j['want']), (0x0E, 5, [0], False))
        self.assertEqual(plan('transport', ids='1')[0]['args'], [1])

    def test_attack_ground_asks_peace_on_the_owner(self):
        j, = plan('attack-ground', uworld(territory={(30, 31): 2}), ids='1', x=30, y=31)
        self.assertEqual((j['code'], j['len'], j['args']), (0x09, 0xA, list(orders.world_xy(30, 31)) + [2]))
        self.assertEqual(j['checks'], [{'check': 'peace', 'other': 1}])
        self.assertEqual(plan('attack-ground', ids='1', x=30, y=31)[0]['checks'], [])     # no owner

    def test_follow_checks_a_seen_map_unit(self):
        w = uworld(seen={(2, 5)})
        j, = plan('follow', w, ids='1', target='2:5')
        self.assertEqual((j['code'], j['args'], j['checks']),
                         (0x1E, [5, 1, 2], [{'check': 'map_unit', 'who': 1, 'id': 5}]))
        with self.assertRaisesRegex(ValueError, 'nothing there that you can see'):
            plan('follow', uworld(), ids='1', target='2:5')
        with self.assertRaisesRegex(ValueError, 'must be a unit'):
            plan('follow', uworld(seen={(2, 2003)}), ids='1', target='2:2003')

    def test_explore_and_flee_to(self):
        j, = plan('explore-to', ids='1', x=4, y=5)
        self.assertEqual(j['args'], list(orders.world_xy(4, 5)) + [2, 0, 0, orders.EXPLORE_TO, -1, -1, 0])
        move, stay = plan('flee-to', ids='3', target='2000')
        bx, by = 10 * 192 + 96, 10 * 192 + 96
        self.assertEqual(move['args'], [bx, by, 2, 0, 0, orders.FLEE_TO, -1, -1, 0])
        self.assertEqual(move['checks'], [{'check': 'garrison', 'id': 2000}])
        self.assertEqual((stay['fn'], stay['code'], stay['args'], stay['noread']), (0x00941A70, 0x14, [2000, 0, 1],
                                                                                    True))
        with self.assertRaisesRegex(ValueError, 'must be your own'):
            plan('flee-to', uworld(seen={(2, 2003)}), ids='3', target='2:2003')

    def test_aircraft(self):
        w = uworld(seen={(2, 5)})
        j, = plan('air-strike', w, ids='1', target='2:5')
        self.assertEqual((j['code'], j['len'], j['args']), (0x1C, 0x19, [5, 1, orders.ATTACK, 0, 0, 0]))
        with self.assertRaisesRegex(ValueError, 'is your own'):
            plan('air-strike', w, ids='1', target=str(2))
        j, = plan('transfer', ids='1', target=str(AIRBASE))
        self.assertEqual((j['args'], j['checks']), ([AIRBASE, 0, orders.MOVE_TO, 0, 0, 0],
                                                    [{'check': 'carry_air', 'who': 0, 'id': AIRBASE}]))
        j, = plan('air-patrol', ids='1', x=6, y=7)
        self.assertEqual((j['code'], j['args']), (0x0B, list(orders.world_xy(6, 7)) + [2, 0, 0, 0]))
        self.assertEqual(plan('scramble', ids=str(AIRBASE))[0]['code'], 0x24)
        self.assertTrue(plan('recall', ids=str(AIRBASE))[0]['noread'])
        self.assertEqual(plan('recall', ids='1')[0]['code'], 0x23)

    def test_disembark_is_two_commands(self):
        on, move = plan('disembark', ids='1', x=8, y=9)
        self.assertEqual((on['fn'], on['code'], on['args'], on['noread']), (0x00941910, 0x0E, [1], True))
        self.assertEqual(move['args'], list(orders.world_xy(8, 9)) + [2, 0, 0, orders.MOVE_TO, -1, -1, 1])

    def test_trade_asks_verify_trade(self):
        w = uworld(seen={(2, 2011)})
        j, = plan('trade', w, ids='1', target='2:2011')
        self.assertEqual((j['code'], j['len'], j['args']), (0x11, 0x15, [2011, 1, -1, -1, 2]))
        a = orders.job_args(j, ME - 1)
        self.assertEqual((a['validate_va'], a['validate_args'], a['validate_this'], a['validate_refusal'],
                          a['console_ref']), (0x007C4FA0, [2011, 1, -1, -1], 'console', 'trade_invalid', 0x00C06210))
        with self.assertRaisesRegex(ValueError, 'must be a building'):
            plan('trade', uworld(seen={(2, 5)}), ids='1', target='2:5')

    def test_come_out_only_from_a_building(self):
        f = {(ME, 1, orders.U_INSIDE): 2000, (ME, 2, orders.U_INSIDE): CARRIER, (ME, 2, orders.U_INSIDE_WHO): 0}
        jobs = plan('come-out', uworld(fields=f), ids='1 2 3')
        self.assertEqual([(j['object'], j['group'], j['code'], j['len']) for j in jobs], [(1, False, 0x31, 0xB)])
        self.assertIn('#2 is aboard ship %d: order disembark' % CARRIER, jobs[0]['notes'][0])
        self.assertIn('#3 is not inside anything', jobs[0]['notes'][1])
        with self.assertRaisesRegex(ValueError, 'not inside anything'):
            plan('come-out', uworld(), ids='3')

    def test_come_out_from_a_full_building(self):
        """The twelfth unit in names the eleventh, not the building."""
        chain = [1] + list(range(101, 112)) + [2000]
        f = {}
        for i, up in zip(chain, chain[1:]):
            f[(ME, i, orders.U_INSIDE)] = up
            f[(ME, i, orders.U_INSIDE_WHO)] = 0
        w = uworld(fields=f)
        w.objects.update({(ME, i): w.objects[(ME, 1)] for i in chain[1:-1]})       # the units put in before it
        jobs = plan('come-out', w, ids='1')
        self.assertEqual([j['object'] for j in jobs], [1])
        # all of them: each link is read once, not again for every unit behind it
        reads, field = [], w.field
        w.field = lambda who, oid, off, fmt, strict=False: reads.append((who, oid, off)) or field(who, oid, off, fmt)
        inside = chain[:-1]
        jobs = plan('come-out', w, ids=' '.join(map(str, inside)))
        self.assertEqual([j['object'] for j in jobs], inside)
        walked = [r for r in reads if r[2] in (orders.U_INSIDE, orders.U_INSIDE_WHO)]
        self.assertLessEqual(len(walked), 2 * len(inside))

    def test_a_container_that_cannot_be_read_is_no_ship(self):
        inside = lambda *links: {k: v for i, up in links for k, v in (                      # noqa: E731
            ((ME, i, orders.U_INSIDE), up), ((ME, i, orders.U_INSIDE_WHO), 0))}
        ring = inside((1, 101), (101, 102), (102, 101))
        torn = inside((1, 101), (101, None))
        for fields in (ring, torn):
            w = uworld(fields=fields)
            w.objects.update({(ME, i): w.objects[(ME, 1)] for i in (101, 102)})
            with self.assertRaises(ValueError) as c:
                plan('come-out', w, ids='1')
            self.assertEqual(str(c.exception), 'come-out: what #1 is inside could not be read; try again')

    def test_verbs_take_hyphen_space_or_underscore(self):
        self.assertEqual(plan('Explore To', ids='1', x=1, y=1)[0]['verb'], 'explore-to')
        self.assertEqual(plan('auto_explore', ids='2')[0]['verb'], 'auto-explore')


class OutcomeTest(unittest.TestCase):
    def test_state_outcomes(self):
        so = orders.state_outcome
        self.assertEqual(so('alive', [{'id': 1, 'before': True, 'after': None}, {'id': 2, 'before': True,
                                                                                    'after': True}]),
                         'the engine: 1 of 2 disbanded (gone: 1)')
        self.assertIn('nothing: none of the 1', so('alive', [{'id': 1, 'before': True, 'after': True}]))
        self.assertEqual(so('building_queue', [{'id': 2000, 'before': 0, 'after': 1}, {'id': 2002, 'before': 0,
                                                                                         'after': None}]),
                         'the engine: #2000 raze queued (queue 0 -> 1); #2002 removed (an unfinished building is '
                         'cancelled at once)')
        self.assertEqual(so('auto_explore', [{'id': 2, 'before': False, 'after': True}], True),
                         'the engine: auto-explore on for 1 of 1 (2)')
        self.assertIn('nothing: auto-explore still off', so('auto_explore', [{'id': 2, 'before': False,
                                                                              'after': False}], True))
        self.assertEqual(so('form', [{'id': 1, 'before': 0, 'after': 2}], 2), 'the engine: formation now envelop 1')
        self.assertEqual(so('inside', [{'id': 1, 'before': 2000, 'after': -1}]), 'the engine: 1 of 1 came out (1)')
        self.assertEqual(so('unit_queue', [{'id': 7, 'before': 2, 'after': 1}]), 'the engine: unit 7 queue 2 -> 1')
        self.assertEqual(so('alarm', [{'id': 2000, 'before': False, 'after': True}], True),
                         'the engine: alarm raised in the cities of 2000')
        self.assertIn('casting', so('casting', [{'id': 1, 'before': True, 'after': False}], False))

    def test_new_refusals_are_one_line(self):
        for code in ('disband_invalid', 'trade_invalid', 'peace', 'not_map_unit', 'target_gone', 'no_garrison',
                     'no_carry'):
            line = orders.refusal(code, None, 'building 2000')
            self.assertTrue(line.startswith('refused: ') and '\n' not in line and '{' not in line, line)


E = lambda code, t=-1, disabled=0, **kw: dict({'code': code, 'type': t, 'disabled': disabled, 'gx': 0, 'gy': 0},
                                              **kw)          # noqa: E731
OPT = {19: 'OPTION_FORM', 33: 'OPTION_AUTO_EXPLORE', 166: 'OPTION_QUEUE', 15: 'OPTION_DISBAND'}


class QueueIsCancelTest(unittest.TestCase):
    """166 QUEUE: Options::exec's index table (0x0071BF3C) sends it to entry 47 (0x0071B71E), the cancel."""
    def test_166_is_no_queue_up(self):
        self.assertNotIn(166, buttons.QUEUE_CODES)
        self.assertEqual(buttons.PRESS[166], 'cancel')

    def test_use_presses_the_new_buttons(self):
        named = buttons.name_entries([E(166), E(19, 3), E(20), E(21), E(33), E(15)], OPT, lambda t: None)
        self.assertEqual([e['name'] for e in named], ['cancel queue', 'formation echelon-right', 'previous formation',
                                                      'rotate left', 'auto explore', 'disband'])
        w = uworld(fields={(ME, 1, orders.U_MASKS): orders.AUTO_EXPLORE})
        jobs = orders.plan_use(named[0], ME, {'ids': '1 2'}, w)
        self.assertEqual([j['fn'] for j in jobs], [0x00941E30])                  # stop spell: no unit queues
        self.assertEqual(orders.plan_use(named[1], ME, {'ids': '1'}, w)[0]['args'], [3, 0, 2])
        self.assertEqual(orders.plan_use(named[2], ME, {'ids': '1'}, w)[0]['args'], [-3, 0, 2])
        self.assertEqual(orders.plan_use(named[3], ME, {'ids': '1'}, w)[0]['args'],
                         [-2, orders.angle_units(-15), 1])
        j, = orders.plan_use(named[4], ME, {'ids': '1'}, w)       # the click's toggle: 1 has it, so off
        self.assertEqual((j['ids'], j['want'], j['label']), ([1], False, 'auto explore'))
        self.assertEqual(buttons.line(named[1]), 'formation echelon-right: yes')
        self.assertEqual(buttons.line(dict(named[0], disabled=1)), 'cancel queue: no, dimmed in the panel')
        follow = buttons.name_entries([E(7)], {7: 'OPTION_FOLLOW'}, lambda t: None)[0]
        self.assertEqual(buttons.line(follow), 'follow: yes (give target (a unit); or order follow)')
        with self.assertRaisesRegex(ValueError, 'dimmed'):
            orders.plan_use(dict(named[5], disabled=1), ME, {'ids': '1'}, w)


class OpOrderTest(unittest.TestCase):
    def make(self, w):
        d = daemon(FakeGame(), sight='engine', w=w)
        self.addCleanup(lambda: [p.stop() for p in d._patches])
        return d

    def test_state_read_before_and_after(self):
        class Flip(UnitWorld):
            calls = 0

            def state(self, name, oid):
                Flip.calls += 1
                return Flip.calls > 1          # off before the turn, on after

        objs = OWN + ENEMY
        for o in objs:
            o.setdefault('type_index', 0x40)
        w = Flip(objs)
        d = self.make(w)
        rep = d.handle({'op': 'order', 'args': {'verb': 'auto-explore', 'ids': '2'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        lines = rep['data']['lines']
        self.assertTrue(lines[0].startswith('auto explore sent at frame 901: command 0x20, units 2'), lines)
        self.assertEqual(lines[-1], 'the engine: auto-explore on for 1 of 1 (2)')
        args = d.game.jobs[-1][1]
        self.assertEqual((args['code'], args['args'], args['ai_clear']['mask']), (0x20, [0x100, 1], 0x40000))

    def test_flee_to_sends_both_and_reads_the_move(self):
        d = self.make(uworld())
        rep = d.handle({'op': 'order', 'args': {'verb': 'flee-to', 'ids': '3', 'target': '2000'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual([a['code'] for _k, a in d.game.jobs], [0x07, 0x14])
        self.assertEqual(rep['data']['commands'], 2)


class InterfaceTest(unittest.TestCase):
    def test_mcp_and_cli_take_the_new_verbs(self):
        import mcp_tools
        from rondbg import build_parser, to_request
        props = mcp_tools.BY_NAME['order']['inputSchema']['properties']
        self.assertIn('angle', props)
        for v in orders.MORE_VERBS:
            self.assertIn(v, props['verb']['enum'])
            self.assertIn(v, mcp_tools.BY_NAME['order']['description'], v)
        _op, args, _t = to_request(build_parser().parse_args(['order', 'rotate', '--ids', '1', '--angle', '-30']))
        self.assertEqual(args, {'verb': 'rotate', 'ids': '1', 'angle': -30.0})
        _op, args, _t = to_request(build_parser().parse_args(['order', 'auto-explore', '--ids', '1', '--off']))
        self.assertEqual(args, {'verb': 'auto-explore', 'ids': '1', 'off': True})


# -- the agent's order job: these commands' paths under node ---------------------------------------------------------

SETUP = r'''
fns[0x941AD0] = (cm, g, all) => { calls.push(['disband', g.add(0xC).readS32(), all]); grow(3 + 2 * g.add(0xC).readS32() + 5); };
fns[0x70A4A0] = (g) => { calls.push(['validate_disband', g.add(0xC).readS32()]); return g.add(0x8CC).readS16() === 2 ? 1 : 0; };
fns[0x941F30] = (cm, g, mask, set) => { calls.push(['unitmask', mask, set]); grow(size === 0 ? 3 + 2 * g.add(0xC).readS32() + 9 : 3 + 9); };
fns[0x941E70] = (cm, g, ox, whom, q) => { calls.push(['follow', ox, whom, q]); grow(3 + 0xD); };
fns[0x942CE0] = (cm, u, n) => { calls.push(['unqueue_unit', u.v, n]); grow(0xF); };
fns[0x942C90] = (cm, u) => { calls.push(['come_out', u.v]); grow(0xB); };
fns[0x941960] = (cm, g, a, b, c, d, q) => { calls.push(['trade', a, b, c, d, q]); grow(3 + 2 * g.add(0xC).readS32() + 0x15); };
fns[0x7C4FA0] = (con, a, b, c, d) => { calls.push(['verify_trade', con.v, a, b, c, d]); return a === 2001 ? 0 : 1; };
fns[0x6E1200] = (l, other) => { calls.push(['is_peace', l.v, other]); return other === 1 ? 1 : 0; };
fns[0x46FFA0] = (p) => { calls.push(['is_map_unit', p.v]); return p.v === 0x5100 ? 1 : 0; };
fns[0x646C40] = (p, d) => { calls.push(['can_carry', p.v, d]); return p.v === 0x6000 ? 1 : 0; };
fns[0x63ED40] = (b) => { calls.push(['garrison_limit', b.v]); return b.v === 0x6000 ? 15 : 0; };
// leader 0's objects as the base harness; building 2000's vtable has +0x178 = WallData::get_garrison_limit
put32(0x50000 + 0x178, 0x63ED40);
// gamec -> a Game whose GameInfo::flags (+0x20) has 0x10; leadersc -> leaders, leader 0's leader_flags & 8
for (let i = 0; i < 0x40; i++) mem[0xA0000 + i] = 0;
put32(0xC061E8, 0xA0000); put32(0xC061E0, 0xE3A390); put32(0xC06210, 0xB0000);
const AI = {gamec_ref: 0xC061E8, flags_off: 0x20, flags_bit: 0x10, leadersc_ref: 0xC061E0, leader_bit: 8, fn: 0x941F30,
            mask: 0x40000, len: 9};
const U = Object.assign({}, A, {fn: Object.assign({}, A.fn, {is_peace: 0x6E1200, is_map_unit: 0x46FFA0, can_carry: 0x646C40}),
                               garrison_fns: [0x63ED40], ai_clear: AI});
const res = {};
function run(name, job) { size = 0; put16(0xE8FF98, 0); res[name] = orderRun(Object.assign({}, U, job)); res[name + 'Calls'] = calls.splice(0); }
// AI control: off (flags clear), then on (both bits): the clear goes first with the whole group, the command repeats it
run('noAi', {kind: 'unit', group: true, ids: [1, 2], fn_va: 0x941E70, args: [5, 1, 2], len: 0xD, checks: []});
mem[0xA0000 + 0x20] = 0x10; mem[0xE3A390] = 8;
run('ai', {kind: 'unit', group: true, ids: [1, 2], fn_va: 0x941E70, args: [5, 1, 2], len: 0xD, checks: []});
run('aiBuildings', {kind: 'building', group: true, ids: [2000], fn_va: 0x941AD0, args: [1], len: 5, checks: []});
mem[0xA0000 + 0x20] = 0; mem[0xE3A390] = 0;
// disband: GroupOut::validate_disband on the group (no args) first; 1 = refused, nothing sent
run('disband', {kind: 'unit', group: true, ids: [1], fn_va: 0x941AD0, args: [1], len: 5, checks: [],
                validate_va: 0x70A4A0, validate_args: [], validate_refusal: 'disband_invalid'});
run('disbandRefused', {kind: 'unit', group: true, ids: [2], fn_va: 0x941AD0, args: [1], len: 5, checks: [],
                       validate_va: 0x70A4A0, validate_args: [], validate_refusal: 'disband_invalid'});
// trade: Console::verify_trade on the console (MiscAccess::console) with its own args
run('trade', {kind: 'unit', group: true, ids: [1], fn_va: 0x941960, args: [2001, 0, -1, -1, 2], len: 0x15, checks: [],
              validate_va: 0x7C4FA0, validate_args: [2001, 0, -1, -1], validate_this: 'console', console_ref: 0xC06210,
              validate_refusal: 'trade_invalid'});
run('tradeRefused', {kind: 'unit', group: true, ids: [1], fn_va: 0x941960, args: [2002, 0, -1, -1, 2], len: 0x15,
                     checks: [], validate_va: 0x7C4FA0, validate_args: [2002, 0, -1, -1], validate_this: 'console',
                     console_ref: 0xC06210, validate_refusal: 'trade_invalid'});
// no group, a unit: the unit unqueue and come out take your own live unit below unit_mark, nothing else
run('unqueueUnit', {kind: 'unit', group: false, ids: [], object: 1, fn_va: 0x942CE0, args: [0], len: 0xF, checks: []});
run('comeOut', {kind: 'unit', group: false, ids: [], object: 2, fn_va: 0x942C90, args: [], len: 0xB, checks: []});
run('comeOutForeign', {kind: 'unit', group: false, ids: [], object: 6, fn_va: 0x942C90, args: [], len: 0xB, checks: []});
run('comeOutPastMark', {kind: 'unit', group: false, ids: [], object: 12, fn_va: 0x942C90, args: [], len: 0xB, checks: []});
run('comeOutBuilding', {kind: 'unit', group: false, ids: [], object: 2000, fn_va: 0x942C90, args: [], len: 0xB, checks: []});
// the target checks
const fol = {kind: 'unit', group: true, ids: [2], fn_va: 0x941E70, args: [1, 0, 2], len: 0xD};
run('peace', Object.assign({}, fol, {checks: [{check: 'peace', other: 1}]}));
run('war', Object.assign({}, fol, {checks: [{check: 'peace', other: 2}]}));
run('mapUnit', Object.assign({}, fol, {checks: [{check: 'map_unit', who: 0, id: 1}]}));
run('notMapUnit', Object.assign({}, fol, {checks: [{check: 'map_unit', who: 0, id: 2}]}));
run('goneTarget', Object.assign({}, fol, {checks: [{check: 'map_unit', who: 0, id: 4}]}));
run('garrison', Object.assign({}, fol, {checks: [{check: 'garrison', id: 2000}]}));
run('noGarrison', Object.assign({}, fol, {checks: [{check: 'garrison', id: 2002}]}));
run('carry', Object.assign({}, fol, {checks: [{check: 'carry_air', who: 0, id: 2000}]}));
run('noCarry', Object.assign({}, fol, {checks: [{check: 'carry_air', who: 0, id: 2002}]}));
res.strayWrites = writes.filter((a) => !(a >= 0x90000 && a < 0xA0000) && !(a >= 0xE8FF98 && a < 0xE8FF9A)).length;
console.log(JSON.stringify(res));
'''


@unittest.skipUnless(shutil.which('node'), 'node is not installed')
class AgentJobTest(unittest.TestCase):
    def test_new_paths(self):
        src = AGENT_SRC
        block = src[src.index('// ---- Orders'):src.index('// ---- end of Orders')]
        base = HARNESS.replace('/*BLOCK*/', block)
        base = base[:base.rindex('const out = {};')]         # the base harness's objects and A, not its runs
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'units_harness.js'
            script.write_text(base + SETUP, encoding='utf-8')
            out = subprocess.run(['node', str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        r = json.loads(out.stdout)
        # AI control clear: none when the flags are off; with both bits, issue_unitmask(0x40000, 1) first, then the
        # command on the repeated group, accepted
        self.assertEqual([c[0] for c in r['noAiCalls'] if c[0] != 'accept'], ['follow'])
        self.assertTrue(r['ai']['accepted'], r['ai'])
        self.assertEqual([c for c in r['aiCalls'] if c[0] in ('unitmask', 'follow')],
                         [['unitmask', 0x40000, 1], ['follow', 5, 1, 2]])
        self.assertEqual(r['ai']['ai_clear'], 3 + 4 + 9)
        self.assertNotIn('unitmask', [c[0] for c in r['aiBuildingsCalls']])       # buildings: no clear
        # disband
        self.assertTrue(r['disband']['accepted'], r['disband'])
        self.assertEqual([c for c in r['disbandCalls'] if c[0] != 'accept'],
                         [['validate_disband', 1], ['disband', 1, 1]])
        self.assertEqual(r['disbandRefused']['refused'], 'disband_invalid')
        self.assertNotIn('disband', [c[0] for c in r['disbandRefusedCalls']])
        # trade
        self.assertTrue(r['trade']['accepted'], r['trade'])
        self.assertIn(['verify_trade', 0xB0000, 2001, 0, -1, -1], r['tradeCalls'])
        self.assertEqual(r['tradeRefused']['refused'], 'trade_invalid')
        # no group units
        self.assertTrue(r['unqueueUnit']['accepted'], r['unqueueUnit'])
        self.assertEqual(r['unqueueUnitCalls'][-1], ['unqueue_unit', 0x5100, 0])
        self.assertTrue(r['comeOut']['accepted'], r['comeOut'])
        self.assertEqual(r['comeOut']['sent'], [2])
        for k in ('comeOutForeign', 'comeOutPastMark', 'comeOutBuilding'):
            self.assertEqual(r[k]['refused'], 'no_valid', k)
            self.assertNotIn('come_out', [c[0] for c in r[k + 'Calls']], k)
        # target checks
        self.assertEqual(r['peace']['refused'], 'peace')
        self.assertIn(['is_peace', 0xE3A390, 1], r['peaceCalls'])
        self.assertTrue(r['war']['accepted'], r['war'])
        self.assertTrue(r['mapUnit']['accepted'], r['mapUnit'])
        self.assertEqual(r['notMapUnit']['refused'], 'not_map_unit')
        self.assertEqual(r['goneTarget']['refused'], 'target_gone')
        self.assertTrue(r['garrison']['accepted'], r['garrison'])
        self.assertEqual(r['noGarrison']['refused'], 'no_garrison')
        self.assertTrue(r['carry']['accepted'], r['carry'])
        self.assertIn(['can_carry', 0x6000, 2], r['carryCalls'])
        self.assertEqual(r['noCarry']['refused'], 'no_carry')
        self.assertEqual(r['strayWrites'], 0)


if __name__ == '__main__':
    unittest.main()
