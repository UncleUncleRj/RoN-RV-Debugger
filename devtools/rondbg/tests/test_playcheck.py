"""The play check (docs/play-check.md): the checked rules, the PLAY CHECK block every 2 game minutes, the
reminders in turn, the switches, and the reads it rests on (the goods list, the tile mask)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import mcp_tools  # noqa: E402
import playcheck  # noqa: E402
import tiles  # noqa: E402
from playcheckops import PlayCheckOps  # noqa: E402
from rondbg import build_parser, to_request  # noqa: E402
from rules import FILTER_BUILT, mode_rule  # noqa: E402
from test_tiles import world_memory  # noqa: E402

DELHI = {'who': 0, 'index': 0, 'o': 2000, 'name': 'Delhi', 'tx': 50, 'ty': 50, 'radius': 20}
AGRA = {'who': 0, 'index': 1, 'o': 2100, 'name': 'Agra', 'tx': 120, 'ty': 50, 'radius': 20}


def bld(i, type_index, name, x, y, city=0, built=True):
    return {'id': i, 'type_index': type_index, 'type': name, 'x': float(x), 'y': float(y), 'city': city,
            'built': built}


def unit(i, type_index, name, x, y):
    return {'id': i, 'type_index': type_index, 'type': name, 'x': float(x), 'y': float(y)}


def world(**kw):
    w = {'me': 1, 'buildings': [bld(2000, 0x19E, 'Small City', 50, 50)], 'units': [], 'cities': [DELHI],
         'goods': [], 'idle': [], 'bounds': (200, 200), 'play': 'hybrid'}
    w.update(kw)
    return w


def rules_of(found):
    return [f['rule'] for f in found]


class ChecksTest(unittest.TestCase):
    def test_a_calm_city_breaks_nothing(self):
        self.assertEqual(playcheck.checks(world()), [])

    def test_production_inside_the_circle(self):
        found = playcheck.checks(world(buildings=[bld(2014, 0x1AB, 'Barracks', 55, 48),
                                                  bld(2015, 0x1AC, 'Stable', 75, 50, city=-1),
                                                  bld(2016, 0x1B0, 'Dock', 52, 52)]))
        self.assertEqual(rules_of(found), ['C1'])          # the Stable stands outside; Docks are not checked
        f = found[0]
        self.assertTrue(f['once'])
        self.assertEqual(f['key'], ('C1', 2014))
        self.assertIn("Barracks #2014 at (55, 48) stands inside Delhi's circle (radius 20)", f['text'])
        self.assertIn('order.order({verb: "build", type: "Barracks"', f['text'])

    def test_production_by_name_when_the_index_differs(self):
        found = playcheck.checks(world(buildings=[bld(2014, 0x999, 'Siege Factory', 50, 52)]))
        self.assertEqual(rules_of(found), ['C1'])

    def test_the_suggested_spot_is_outside_the_circle(self):
        for x, y in ((55, 48), (50, 50), (40, 65), (69, 50)):
            sx, sy = playcheck.outside_spot(DELHI, x, y, (200, 200))
            self.assertGreater(tiles.vector_dist(sx - 50, sy - 50), DELHI['radius'], (x, y))
        self.assertEqual(playcheck.outside_spot({'tx': 2, 'ty': 2, 'radius': 20}, 0, 2, (200, 200))[0], 0)

    def test_gathering_with_no_city(self):
        found = playcheck.checks(world(buildings=[bld(2031, 0x1A2, "Woodcutter's Camp", 75, 40, city=-1),
                                                  bld(2032, 0x1A2, "Woodcutter's Camp", 60, 40, city=0),
                                                  bld(2033, 0x1A3, 'Mine', 30, 30, city=None),
                                                  bld(2034, 0x1A3, 'Mine', 90, 90, city=-1)]))
        self.assertEqual(rules_of(found), ['C2', 'C2'])    # city None (unreadable) is not judged
        self.assertIn("Woodcutter's Camp #2031 at (75, 40) belongs to no city", found[0]['text'])
        self.assertIn('no Lumber Mill', found[0]['text'])
        self.assertIn('no Smelter', found[1]['text'])

    def test_rare_resources_without_a_merchant(self):
        silk = {'type': 'Silk', 'type_index': 11, 'x': 60.0, 'y': 61.0}
        gold = {'type': 'Gold', 'type_index': 42, 'x': 70.0, 'y': 44.0}
        found = playcheck.checks(world(goods=[silk, gold]))
        self.assertEqual(rules_of(found), ['C3'])
        self.assertIn('2 rare resources in your territory with no Merchant: Silk (60, 61), Gold (70, 44)',
                      found[0]['text'])
        self.assertIn('Send an idle Merchant (units.roster({job: "idle"}) lists them): order.order({verb: "move", '
                      'ids: "ID", x: 60, y: 61}); it sets itself up there. None idle: build a Market', found[0]['text'])
        market = bld(2040, 0x1B4, 'Market', 45, 45)
        for play in ('wire', 'hybrid'):
            text = playcheck.checks(world(goods=[silk], buildings=[market], play=play))[0]['text']
            self.assertIn('order.order({verb: "move"', text)
            self.assertTrue(text.endswith('None idle: set the rule `merchants`, or train one at Market #2040'), text)
        lmh = playcheck.checks(world(goods=[silk], buildings=[market], play='lmh'))[0]['text']
        self.assertIn('Select an idle Merchant and right-click the resource', lmh)
        self.assertNotIn('order.order', lmh)
        site = playcheck.checks(world(goods=[silk], buildings=[dict(market, built=False)]))[0]['text']
        self.assertIn('finish Market #2040, then train one', site)

    def test_a_merchant_near_works_the_resource(self):
        silk = {'type': 'Silk', 'type_index': 11, 'x': 60.0, 'y': 61.0}
        gold = {'type': 'Gold', 'type_index': 42, 'x': 70.0, 'y': 44.0}
        found = playcheck.checks(world(goods=[silk, gold], buildings=[bld(2040, 0x1B4, 'Market', 45, 45)],
                                       units=[unit(30, 0x3D, 'Merchant', 61, 62)]))
        self.assertEqual(len(found), 1)
        self.assertIn('1 rare resource in your territory with no Merchant: Gold (70, 44); 1 Merchant',
                      found[0]['text'])
        found = playcheck.checks(world(goods=[silk], units=[unit(30, 0x3D, 'Merchant', 61, 62)]))
        self.assertEqual(found, [])

    def test_idle_citizens(self):
        found = playcheck.checks(world(idle=[12, 13, 14, 15]))
        self.assertEqual(rules_of(found), ['C4'])
        self.assertIn('4 idle Citizens (ids 12, 13, 14 (+1 more))', found[0]['text'])
        self.assertIn('order.order({verb: "use", ids: "2000", button: "send idle Citizens to work"})', found[0]['text'])

    def test_caravans_with_two_cities(self):
        market = bld(2040, 0x1B4, 'Market', 45, 45)
        found = playcheck.checks(world(cities=[DELHI, AGRA], buildings=[market]))
        self.assertEqual(rules_of(found), ['C5'])
        self.assertIn('order.order({verb: "train", ids: "2040", type: "Caravan"})', found[0]['text'])
        self.assertEqual(playcheck.checks(world(buildings=[market])), [])                   # one city
        self.assertEqual(playcheck.checks(world(cities=[DELHI, AGRA], buildings=[market],
                                                units=[unit(40, 0x3B, 'Caravan', 80, 50)])), [])
        self.assertEqual(playcheck.checks(world(cities=[DELHI, AGRA],
                                                buildings=[dict(market, built=False)])), [])  # Market not finished

    def test_caravans_against_the_huds_maximum(self):
        market = bld(2040, 0x1B4, 'Market', 45, 45)
        two = dict(cities=[DELHI, AGRA], buildings=[market])
        caravans = [unit(40 + i, 0x3B, 'Caravan', 80, 50) for i in range(3)]
        under = playcheck.checks(world(caravan_max=3, units=caravans[:1], **two))
        self.assertEqual(rules_of(under), ['C5'])
        self.assertEqual(under[0]['short'], 'Caravans 1 of a maximum 3')
        self.assertIn('train 2 more at Market #2040', under[0]['text'])
        self.assertIn('never past 3', under[0]['text'])
        over = playcheck.checks(world(caravan_max=1, units=caravans, **two))      # as the person saw in a match
        self.assertEqual(over[0]['short'], '3 Caravans, over the maximum of 1')
        self.assertIn('train no more', over[0]['text'])
        self.assertEqual(playcheck.checks(world(caravan_max=1, units=caravans[:1], **two)), [])     # at the maximum
        self.assertEqual(playcheck.checks(world(caravan_max=0, **two)), [])                         # none allowed
        self.assertEqual(playcheck.checks(world(caravan_max=3, cities=[DELHI, AGRA],
                                                buildings=[dict(market, built=False)])), [])   # no Market to train
        self.assertIn('train ONE', playcheck.checks(world(caravan_max=None, **two))[0]['text'])  # unread limit

    def test_armed_caravans_and_merchants_count(self):
        # a Dutch match read "Caravans 0 of a maximum 4" with four Armed Caravans out
        market = bld(2040, 0x1B4, 'Market', 45, 45)
        armed = [unit(40 + i, 0x3C, 'Armed Caravan', 80, 50) for i in range(4)]
        self.assertEqual(playcheck.checks(world(caravan_max=4, units=armed, cities=[DELHI, AGRA],
                                                buildings=[market])), [])
        silk = {'type': 'Silk', 'type_index': 20, 'x': 60.0, 'y': 61.0}
        for t, name in ((0x3E, 'Armed Merchant'), (0x190, 'Fur Trapper')):
            self.assertEqual(playcheck.checks(world(goods=[silk], buildings=[market],
                                                    units=[unit(50, t, name, 61, 62)])), [], name)
        self.assertIn('or Armed Caravan', playcheck.checks(world(caravan_max=2, cities=[DELHI, AGRA],
                                                                 buildings=[market]))[0]['text'])

    def test_every_finding_has_a_short_text_for_the_viewer(self):
        found = playcheck.checks(world(
            cities=[DELHI, AGRA], idle=[12], caravan_max=1,
            buildings=[bld(2014, 0x1AB, 'Barracks', 55, 48), bld(2015, 0x1A2, "Woodcutter's Camp", 75, 50, city=-1),
                       bld(2040, 0x1B4, 'Market', 45, 45)],
            goods=[{'type': 'Sulphur', 'type_index': 20, 'x': 60.0, 'y': 60.0}]))
        self.assertEqual(sorted(rules_of(found)), ['C1', 'C2', 'C3', 'C4', 'C5'])
        shorts = {f['rule']: f['short'] for f in found}
        self.assertEqual(shorts['C1'], "Barracks #2014 stands inside Delhi's circle")
        self.assertEqual(shorts['C2'], "Woodcutter's Camp #2015 belongs to no city, so no Lumber Mill helps it")
        self.assertEqual(shorts['C3'], 'Sulphur with no Merchant')
        self.assertEqual(shorts['C4'], '1 idle Citizen')
        self.assertTrue(all(len(f['short']) < len(f['text']) for f in found))


class GoodsTest(unittest.TestCase):
    def test_only_rare_land_goods_count(self):
        self.assertEqual([t for t in range(0, 0x40) if playcheck.merchant_good(t)],
                         [t for t in range(7, 0x32) if t != 31])     # not Food..Oil, Fish, Whales, nor past Incense
        self.assertFalse(playcheck.merchant_good(None))


class TrackerTest(unittest.TestCase):
    def test_at_one_minute_then_every_two(self):
        tr = playcheck.Tracker()
        self.assertFalse(tr.due(59.9))
        self.assertTrue(tr.due(60))
        lines = tr.block(60, [])
        self.assertTrue(lines[0].startswith('PLAY CHECK at 1:00 (every 2 game minutes; game.playcheck() shows it all): '
                                            'the checked rules hold'))
        self.assertEqual(len(lines), 1 + playcheck.REMIND_N)
        self.assertFalse(tr.due(179.9))
        self.assertTrue(tr.due(180))

    def test_a_late_block_keeps_the_odd_minutes(self):
        tr = playcheck.Tracker()
        tr.block(73, [])                        # the first reply after 1:00 came at 1:13
        self.assertFalse(tr.due(179))
        self.assertTrue(tr.due(180))            # still 3:00, not 3:13
        tr.block(250, [])                       # a long wait: the 3:00 block came at 4:10
        self.assertFalse(tr.due(299))
        self.assertTrue(tr.due(300))            # 5:00
        tr.skip(300)
        self.assertFalse(tr.due(419))
        self.assertTrue(tr.due(420))            # 7:00

    def test_a_misplaced_building_is_named_once(self):
        tr = playcheck.Tracker()
        found = playcheck.checks(world(buildings=[bld(2014, 0x1AB, 'Barracks', 55, 48)], idle=[12]))
        first = tr.block(120, found)
        self.assertIn('2 rules broken', first[0])
        self.assertTrue(any('Barracks #2014' in ln for ln in first))
        again = tr.block(240, found)
        self.assertIn('1 rule broken', again[0])
        self.assertFalse(any('Barracks #2014' in ln and ln.startswith('- C1') for ln in again))
        self.assertIn('- (and 1 misplaced building named before)', again)
        only = tr.block(360, [f for f in found if f['rule'] == 'C1'])
        self.assertIn('nothing new broken (1 misplaced building named before)', only[0])

    def test_reminders_come_in_turn(self):
        tr = playcheck.Tracker()
        seen = []
        for k in range(len(playcheck.REMINDERS)):
            seen += [ln.split(':')[0] for ln in tr.block(120 * (k + 1), []) if ln.startswith('- remember')]
        ids = {s.split()[-1] for s in seen}
        self.assertEqual(ids, {r[0] for r in playcheck.REMINDERS})

    def test_reminders_only(self):
        lines = playcheck.Tracker().block(120, [], reminders_only=True, why='Play-by-LMH')
        self.assertIn('Play-by-LMH, so only the reminders', lines[0])
        self.assertEqual(len(lines), 1 + playcheck.REMIND_N)

    def test_a_broken_rule_waits_for_an_answer(self):
        tr = playcheck.Tracker()
        self.assertIsNone(tr.answer())                       # no check yet
        lines = tr.block(120, playcheck.checks(world(idle=[12])))
        self.assertIn('reply with check=true', lines[0])
        self.assertEqual(tr.feed, {'at': '2:00', 'items': [{'rule': 'C4', 'text': '1 idle Citizen'}], 'old': 0})
        self.assertIn('Please answer the play check at 2:00', tr.remind_line())
        self.assertEqual(tr.answer(), '2:00')
        self.assertIsNone(tr.remind_line())
        tr.block(240, [])                                    # a check that holds asks for nothing
        self.assertEqual(tr.feed, {'at': '4:00', 'items': [], 'old': 0})
        self.assertIsNone(tr.remind_line())
        self.assertEqual(tr.answer(), '4:00')               # an answer anyway names the last check
        tr.block(360, playcheck.checks(world(idle=[12])))
        tr.block(480, [])                                    # the next check replaces an unanswered one
        self.assertIsNone(tr.remind_line())
        tr.block(600, [], reminders_only=True, why='Play-by-LMH')
        self.assertEqual(tr.feed['why'], 'Play-by-LMH')
        self.assertIsNone(tr.ask)

    def test_check_skips_what_a_rule_handles(self):
        found = playcheck.checks(world(goods=[{'type': 'Silk', 'type_index': 11, 'x': 60.0, 'y': 61.0}], idle=[12],
                                       caravan_max=2, buildings=[bld(2040, 0x1B4, 'Market', 45, 45)]))
        self.assertEqual(rules_of(found), ['C3', 'C4', 'C5'])
        for rule, gone in (('caravans', 'C5'), ('merchants', 'C3'), ('work', 'C4')):
            tr = playcheck.Tracker()
            tr.block(120, found, rules={rule})
            self.assertEqual([i['rule'] for i in tr.feed['items']],
                             [r for r in ('C3', 'C4', 'C5') if r != gone], rule)
        tr = playcheck.Tracker()
        lines = tr.block(120, found, rules={'caravans', 'merchants', 'work'})
        self.assertIsNone(tr.ask)
        self.assertEqual(tr.feed['items'], [])
        self.assertNotIn('Merchants on rare resources', lines[0])

    def test_reminders_a_rule_handles_are_left_out(self):
        tr = playcheck.Tracker()
        rules = {'research', 'buildings', 'upgrades', 'scholars', 'caravans'}
        seen = set()
        for k in range(len(playcheck.REMINDERS)):
            seen |= {ln.split(':')[0].split()[-1] for ln in tr.block(120 * (k + 1), [], rules=rules)
                     if ln.startswith('- remember')}
        self.assertEqual(seen, {'R1', 'R6', 'R9'})

    def test_report_lists_every_rule(self):
        found = playcheck.checks(world(idle=[12]))
        lines = playcheck.report_lines(300, found, True)
        self.assertIn('Matrix Vision off', lines[0])
        self.assertIn('C1 unit-production buildings outside the city circles: holds', lines)
        self.assertTrue(any(ln.startswith('C4 no idle Citizens: BROKEN') for ln in lines))
        self.assertEqual(sum(1 for ln in lines if ln[:2] in {r[0] for r in playcheck.REMINDERS}),
                         len(playcheck.REMINDERS))
        lines = playcheck.report_lines(300, found, False, (0, 1))
        self.assertEqual(lines[lines.index('C5 Caravans at the maximum: holds') + 1],
                         "  (Caravans 0 of a maximum 1, the HUD's n/max)")
        self.assertIn("  (Caravans 2 of a maximum ?, the HUD's n/max)", playcheck.report_lines(300, [], False, (2, None)))


class FakeRpc:
    def __init__(self, frame, playing=True):
        self.s = {'playing': playing, 'frame': frame}

    def status(self):
        return self.s


class FakeGame:
    def __init__(self, frame):
        self.rpc = FakeRpc(frame)
        self.base = 0x400000
        self.jobs = []

    def alive(self):
        return True

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        return {'ret': '2'}


class FakeActions:
    def __init__(self):
        self.recs = []

    def record(self, source, op, args, result, ms, frame=None, quiet=False):
        self.recs.append((source, op, args, frame))


class Ops(PlayCheckOps):
    """PlayCheckOps over a fixed world: the daemon's reads replaced."""
    def __init__(self, frame, w, play='hybrid', sight='insight', you=False):
        self.game, self.play_mode, self.sight, self._you, self._w = FakeGame(frame), play, sight, you, w
        self.reads = 0
        self.actions = FakeActions()

    def you_playing(self):
        return self._you

    def _match_key(self, g):
        return ('pid', 'run', 0)

    def _plan_live(self):
        return None

    def _me(self, g):
        return 1

    def _play_check_world(self, g, me, filtered):
        self.reads += 1
        self.filtered = filtered
        return self._w


class OpsTest(unittest.TestCase):
    def test_block_on_the_reply_when_due(self):
        ops = Ops(59 * 15, world(idle=[12]))
        self.assertEqual(ops._play_check_lines(), [])
        ops.game.rpc.s['frame'] = 60 * 15
        lines = ops._play_check_lines()
        self.assertIn('PLAY CHECK at 1:00', lines[0])
        self.assertTrue(any(ln.startswith('- C4 1 idle Citizen') for ln in lines))
        self.assertTrue(ops.filtered)                       # Matrix Vision off: rare resources on explored ground
        self.assertEqual(ops._play_check_lines(), [])       # not again until 3:00
        self.assertEqual(ops.reads, 1)

    def test_matrix_vision_on_reads_everything(self):
        ops = Ops(120 * 15, world(), sight='engine')
        ops._play_check_lines()
        self.assertFalse(ops.filtered)

    def test_lmh_with_matrix_vision_off_gets_reminders_only(self):
        ops = Ops(120 * 15, world(idle=[12]), play='lmh')
        lines = ops._play_check_lines()
        self.assertIn('only the reminders', lines[0])
        self.assertEqual(ops.reads, 0)

    def test_nothing_while_the_person_plays_or_no_match(self):
        self.assertEqual(Ops(120 * 15, world(idle=[12]), you=True)._play_check_lines(), [])
        ops = Ops(120 * 15, world(idle=[12]))
        ops.game.rpc.s['playing'] = False
        self.assertEqual(ops._play_check_lines(), [])

    def test_a_failed_read_waits_for_the_next_check_time(self):
        ops = Ops(60 * 15, world())

        def boom(g, me, filtered):
            raise RuntimeError('no map')
        ops._play_check_world = boom
        self.assertEqual(ops._play_check_lines(), [])
        ops._play_check_world = lambda g, me, filtered: world()
        ops.game.rpc.s['frame'] = 150 * 15
        self.assertEqual(ops._play_check_lines(), [])
        ops.game.rpc.s['frame'] = 180 * 15
        self.assertIn('PLAY CHECK at 3:00', ops._play_check_lines()[0])

    def test_the_check_goes_to_the_viewer_and_waits_for_the_answer(self):
        ops = Ops(120 * 15, world(idle=[12]))
        self.assertEqual(ops._play_check_remind('state'), [])
        ops._play_check_lines()
        self.assertEqual(ops.actions.recs, [('engine', 'play_check',
                                             {'at': '2:00', 'items': [{'rule': 'C4', 'text': '1 idle Citizen'}],
                                              'old': 0}, 120 * 15)])
        self.assertIn('Please answer the play check at 2:00', ops._play_check_remind('state')[0])
        self.assertEqual(ops._play_check_remind('reply'), [])
        ops.game.rpc.s['playing'] = False                   # the match is over: nothing to answer
        self.assertEqual(ops._play_check_remind('state'), [])
        ops.game.rpc.s['playing'] = True
        ops._match_key = lambda g: ('pid', 'run', 1)        # another match: the old check asks nothing
        self.assertEqual(ops._play_check_remind('state'), [])
        with self.assertRaises(ValueError):
            ops._play_check_answer()
        ops._match_key = lambda g: ('pid', 'run', 0)
        self.assertEqual(ops._play_check_answer(), '2:00')
        self.assertEqual(ops._play_check_remind('state'), [])
        with self.assertRaises(ValueError):
            Ops(60 * 15, world())._play_check_answer()      # no check in this match yet

    def test_the_caravan_maximum_is_the_huds(self):
        ops = Ops(120 * 15, world())
        self.assertEqual(PlayCheckOps._caravan_max(ops, ops.game, 2), 2)
        kind, args = ops.game.jobs[0]
        self.assertEqual(kind, 'call')
        self.assertEqual((args['va'], args['conv'], args['types'], args['ret']),
                         (0x006DCA50, 'thiscall', ['pointer', 'int'], 'int'))
        self.assertEqual(args['values'], [hex(0x00E3A390 + 0x6EEC), 1])     # player 2's LeaderData, with the cap
        ops.game.job = lambda *a: {'ret': '-1'}
        self.assertIsNone(PlayCheckOps._caravan_max(ops, ops.game, 1))

    def test_a_new_match_starts_again(self):
        ops = Ops(120 * 15, world())
        ops._play_check_lines()
        ops._match_key = lambda g: ('pid', 'run', 1)
        self.assertIn('PLAY CHECK at 2:00', ops._play_check_lines()[0])


class Book:
    def __init__(self, rules, said=()):
        self.rules_on, self.said = {r: {} for r in rules}, dict(said)


class Runner:
    def __init__(self, book, holding='', failing=False):
        self.book, self.holding, self.failing = book, lambda: holding, failing


class PlanTest(unittest.TestCase):
    def ops(self, book, holding='', barred=''):
        ops = Ops(120 * 15, world(idle=[12], caravan_max=2, buildings=[bld(2040, 0x1B4, 'Market', 45, 45)]))
        ops.runner = Runner(book, holding)
        ops._plan_live = lambda: ops.runner
        ops._plan_barred = lambda: barred
        return ops

    def test_while_a_plan_runs_the_runner_makes_the_check(self):
        ops = self.ops(Book(['caravans']))
        self.assertEqual(ops._play_check_lines(), [])       # not on a reply: the runner tells it
        line = ops._play_check_wake()
        self.assertTrue(line.startswith('PLAY CHECK at 2:00: C4 1 idle Citizen'), line)
        self.assertNotIn('C5', line)
        self.assertIn('check=true', line)
        self.assertEqual(ops.actions.recs[0][1], 'play_check')
        self.assertIn('Please answer the play check at 2:00', ops._play_check_remind('plan')[0])
        self.assertIsNone(ops._play_check_wake())           # once a check time

    def test_a_check_that_holds_wakes_nobody(self):
        ops = self.ops(Book(['caravans', 'work']))
        self.assertIsNone(ops._play_check_wake())
        self.assertEqual(ops.actions.recs[0][2]['items'], [])

    def test_a_stuck_or_held_rule_deals_with_nothing(self):
        class Said:
            stuck = 'no food'
        line = self.ops(Book(['caravans', 'work'], {'work': Said()}))._play_check_wake()
        self.assertIn('C4', line)
        self.assertNotIn('C5', line)
        line = self.ops(Book(['caravans', 'work']), holding='the person holds the orders')._play_check_wake()
        self.assertIn('C4', line)
        self.assertIn('C5', line)

    def test_a_failing_runner_leaves_the_check_on_the_replies(self):
        ops = self.ops(Book(['work']))
        ops.runner.failing = True
        lines = ops._play_check_lines()
        self.assertIn('PLAY CHECK at 2:00', lines[0])
        self.assertTrue(any(ln.startswith('- C4') for ln in lines), lines)      # no rule is at work now

    def test_a_barred_plan_leaves_the_check_on_the_replies(self):
        ops = self.ops(Book(['work']), holding='Play-by-LMH allows no orders', barred='Play-by-LMH allows no orders')
        self.assertIn('PLAY CHECK at 2:00', ops._play_check_lines()[0])


class WiringTest(unittest.TestCase):
    def test_modes(self):
        cells = [mode_rule('playcheck', {}, p, s) for p, s in (('wire', 'insight'), ('wire', 'engine'),
                                                                 ('hybrid', 'insight'), ('hybrid', 'engine'),
                                                                 ('lmh', 'insight'), ('lmh', 'engine'))]
        self.assertEqual(cells, ['filtered', 'run', 'filtered', 'run', 'refused', 'run'])
        self.assertIn('playcheck', FILTER_BUILT)

    def test_tool_and_cli(self):
        tool = [t for t in mcp_tools.TOOLS if t['name'] == 'playcheck']
        self.assertEqual(len(tool), 1)
        self.assertEqual(tool[0]['op'], 'playcheck')
        op, args, _t = to_request(build_parser().parse_args(['playcheck']))
        self.assertEqual((op, args), ('playcheck', {}))
        reply = [t for t in mcp_tools.TOOLS if t['name'] == 'reply'][0]
        self.assertIn('check', reply['inputSchema']['properties'])
        op, args, _t = to_request(build_parser().parse_args(['reply', 'Sending a Merchant', '--check']))
        self.assertEqual((op, args['check'], args['to']), ('reply', True, None))


class ReadsTest(unittest.TestCase):
    def test_goods_list_and_tile_mask(self):
        m = world_memory()
        r = tiles.Reader(m.read, 0x400000)
        got = tiles.goods_list(r, lambda p: 'Gold Mine')
        self.assertEqual([(g['id'], g['type_index'], g['type'], g['x'], g['y']) for g in got],
                         [(0, 5, 'Gold Mine', 4.5, 4.5)])
        w = tiles.world_info(r)
        self.assertEqual(tiles.tile_mask(r, w, 0, 0) & 0x30, 0x20)         # water
        self.assertEqual(tiles.tile_mask(r, w, 5, 6), 0x110)
        self.assertEqual(tiles.tile_mask(r, w, 99, 0), 0)                  # off the map


if __name__ == '__main__':
    unittest.main()
