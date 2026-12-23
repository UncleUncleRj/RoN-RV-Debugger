"""plancustom.py: rules the agent writes itself, run in the real sandbox. RuleTest works them through the Book, CodeTest
through the rule alone, and OpTest from the tool's arguments to the Runner's orders."""
import re
import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_planops  # noqa: E402  (sets the path and the tests' own state)
import test_planview  # noqa: E402
import codeapi  # noqa: E402
import codedeps  # noqa: E402
import mcp_tools  # noqa: E402
import plan  # noqa: E402
import planclaims  # noqa: E402
import plancustom  # noqa: E402
import planops  # noqa: E402
import planrun  # noqa: E402
import planwatch  # noqa: E402
import sandbox  # noqa: E402
from orderwords import WHY  # noqa: E402
from plancustom import RunError  # noqa: E402
from planwakes import Wakes  # noqa: E402
from planwords import ViewError  # noqa: E402
from test_plan import Ask, house, no, ok, refused, unit, view  # noqa: E402

WAIT_S = 15                     # wall seconds a test waits for a run at most
MOVE = '{verb: "move", ids: [1], x: 50, y: 50}'
RETURN_MOVE = 'return {orders: [%s]}' % MOVE


def nothing_there(path, args):
    return {'v': None}


def rule(code, name='pikes', every=10, bridge=nothing_there):
    return plancustom.CustomRule(name, code, every, 'a test', bridge)


def soldiers(*ids, **more):
    return [unit(i, type='Hoplites', **more) for i in ids]


def ask(**types):
    """An Ask that knows these type names: Farm=(index, price)."""
    out = Ask(prices={name: price for name, (_index, price) in types.items()})
    out.types = {name: index for name, (index, _price) in types.items()}
    return out


class CodeTest(unittest.TestCase):
    """One run: what goes in, what comes out, and how it fails."""

    def fails(self, code, *parts, bridge=nothing_there, ask=None):
        with self.assertRaises(RunError) as e:
            rule(code, bridge=bridge).dry_run(view(units=soldiers(1)), ask)
        for part in parts:
            self.assertIn(part, str(e.exception))
        return str(e.exception)

    def test_dry_run_shows_orders(self):
        r = rule('const n = view.army.filter(u => u.type === "Hoplites").length;\n'
                 'return {orders: [%s, {verb: "train", type: "Hoplites", count: n}], wake: "go", memo: 1}' % MOVE)
        self.assertEqual(r.dry_run(view(units=soldiers(1, 2))), ['move to (50, 50)', '2 Hoplites', 'wake you: go'])
        self.assertEqual(rule('const a = 1;').dry_run(view()), [])
        self.assertIsNone(r._memo)

    def test_send_call_refused(self):
        calls = []

        def bridge(path, args):
            calls.append((path, args))
            return {'v': {'lines': ['x']}}
        text = self.fails('const s = await game.state();\nawait order.order(%s);' % MOVE, 'line 2, col 1',
                          'may not call order.order', bridge=bridge)
        self.assertIn('return your orders', text)
        self.assertEqual(calls, [('game.state', {})])
        self.fails('await memory.routines.run({name: "x"})', 'may not call memory.routines.compile', bridge=bridge)
        self.assertEqual(len(calls), 1)

    def test_what_a_rule_may_call_is_there_and_only_reads(self):
        for path in plancustom.READ_ONLY:
            self.assertIsNotNone(codeapi.tool_of(path), path)
        self.assertEqual({p.split('.')[1] for p in plancustom.READ_ONLY},
                         {'state', 'units', 'cities', 'sites', 'tile', 'seen', 'board', 'options', 'info', 'can'})

    def test_loop_stops_at_2s(self):
        t0 = time.monotonic()
        self.assertEqual(self.fails('while (true) {}'), 'stopped: a run may take 2 s')
        self.assertLess(time.monotonic() - t0, 2 + sandbox.GRACE_S + 1)

    def test_memory_is_limited(self):
        self.fails('const a = []; while (true) a.push(new Array(100000).fill(1));', 'memory limit reached (64 MB)')

    def test_errors_name_the_line_and_column(self):
        self.fails('type N = number;\nconst n: N = view.army[7].id;', 'line 2, col 27: TypeError')
        self.fails('const x = 1;\nconst y: = 2;', 'line 2, col 10: ')
        self.assertTrue(self.fails('let a = 1;\nlet a = 2;').startswith('line 2, col 5: SyntaxError'))

    def test_bad_orders_are_errors_with_their_number(self):
        for order, why in (('{verb: "dance"}', "unknown verb 'dance'"), ('{verb: "move", x: 1, y: 2}', 'name who does it'),
                           ('{verb: "halt", ids: ["2:7"]}', 'ids are ids of yours or @GROUP'),
                           ('{verb: "halt", ids: [1], after: 3}', 'after and within are for the list'),
                           ('{verb: "halt", ids: [1], speed: 3}', 'unknown field speed'), ('7', 'an order is an object')):
            self.fails('return {orders: [%s, %s]}' % (MOVE, order), 'order 2: ', why)
        self.fails('return {orders: [%s, {verb: "train", type: "Hoplitess"}]}' % MOVE,
                   'order 2: no unit type is called Hoplitess', ask=ask(Hoplites=(5, {})))
        self.fails('return {orders: Array(21).fill(%s)}' % MOVE, '21 orders returned: at most 20 a run')

    def test_a_return_of_another_shape(self):
        self.fails('return [%s]' % MOVE, 'return {orders, wake, memo}')
        self.fails('return {order: %s}' % MOVE, 'return {orders, wake, memo}')
        self.fails('return {orders: %s}' % MOVE, 'orders is a list')
        self.fails('return {wake: 7}', 'wake is a text of at most 300')
        self.fails('return {memo: "x".repeat(2000)}', 'memo is 2002 characters as JSON: at most 2000 are kept')

    def test_the_view_is_what_the_reference_says(self):
        """Each object of the view has just the fields its type declares."""
        ts = codeapi.RULE_TS
        self.assertIn(ts, codeapi.reference())

        def fields(text):
            text = re.sub(r'//[^\n]*', '', text)
            while re.search(r'[\[{][^\[\]{}]*[\]}]', text):         # what is nested has fields of its own
                text = re.sub(r'[\[{][^\[\]{}]*[\]}]', '', text)
            return set(re.findall(r'(\w+)\??:', text))

        def interface(name):
            return fields(ts.split('interface %s {' % name)[1].split('\n  }')[0])

        def inline(name):
            return fields(re.search(r'\n    %s: \{(.*?)\}\[\]' % name, ts)[1])
        v = replace(view(units=soldiers(1, target=(2, 7)) + [unit(3)], buildings=[house(2000)], enemies=[
            {'who': 2, 'id': 7, 'type': 'Archers', 'type_index': 1, 'x': 1, 'y': 2, 'military': True}]),
            goods=[{'type': 'Silk', 'type_index': 4, 'x': 3, 'y': 4, 'address': 0x1234}],
            wonders=[{'who': 2, 'name': 'Pyramids', 'type_index': 9, 'id': None, 'percent': 10}])
        got = plancustom.view_json(v)
        self.assertEqual(set(got), interface('View'))
        self.assertEqual(set(got['units'][0]), interface('Unit'))
        self.assertEqual(set(got['buildings'][0]), interface('Building'))
        for name in ('cities', 'goods', 'enemies', 'wonders'):
            self.assertEqual(set(got[name][0]), inline(name), name)
        self.assertEqual(([u['id'] for u in got['army']], [u['id'] for u in got['idle_citizens']]), ([1], [3]))
        self.assertEqual((got['units'][0]['target'], got['buildings'][0]['city']), ('2:7', 'Washington'))
        self.assertEqual(got['claimed']['food'], 0)         # never missing: the code subtracts it
        self.assertEqual(rule('return {wake: `${view.army.length} ${view.enemies[0].type} ${memo}`}').dry_run(v),
                         ['wake you: 1 Archers null'])

    def test_a_target_out_of_sight_is_not_named(self):
        got = plancustom.view_json(view(units=soldiers(1, target=(2, 8), builds=(3, 2040))))
        self.assertEqual((got['units'][0]['target'], got['units'][0]['builds']), (None, None))


class UnseenTest(test_planview.Case):
    def test_view_has_no_unseen_enemy(self):
        """Read from the game as the runner reads it: 7 is in sight, 8 is not."""
        r = rule('return {wake: JSON.stringify(view.enemies.map(e => e.id))}')
        self.assertEqual(r.dry_run(self.reader.read()), ['wake you: [7]'])
        self.d.sight = 'engine'
        self.assertEqual(r.dry_run(self.reader.read()), ['wake you: [7,8]'])


class RuleTest(unittest.TestCase):
    """The rule in the Book, tick by tick."""

    def setUp(self):
        self.ask = ask(Hoplites=(5, {'food': 60}), Barracks=(6, {'timber': 100}))
        self.book = plan.Book({'work': lambda *a: plan.Said()})
        self.view = view(units=soldiers(1, 2), buildings=[house(2000)])

    def put(self, *rules):
        return self.book.change(rules=list(rules))

    def tick(self, t, answers=ok, barred=False, **more):
        self.view = replace(self.view, t=float(t), **more)
        sends = self.book.tick(self.view, self.ask, barred=barred)
        for s in sends:
            self.book.answered(s, answers(s.want.args.get('ids') or []), self.view)
        return [s.want.args for s in sends]

    def over(self, name='pikes'):
        """Waits for the rule's run to be over."""
        run, end = self.book._own[name]._run, time.monotonic() + WAIT_S
        while not run.done and time.monotonic() < end:
            time.sleep(0.005)
        self.assertTrue(run.done)

    def run_at(self, t, **more):
        """One run from its start at game time t to its answer, a second later."""
        self.tick(t)
        self.over()
        return self.tick(t + 1, **more)

    def said(self, name='pikes'):
        return self.book.said[name]

    def test_returns_orders_not_sends(self):
        self.assertEqual(self.put(rule(RETURN_MOVE)), [])
        self.assertEqual(self.tick(0), [])                  # the run has only started
        self.over()
        self.view = replace(self.view, t=1.0)
        send, = self.book.tick(self.view, self.ask)
        self.assertEqual((send.owner, send.want.args), ('pikes', {'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}))
        self.assertEqual(self.tick(9), [])
        self.assertIsNone(self.book._own['pikes']._run)     # not before its time
        self.assertEqual(self.run_at(10), [send.want.args])

    def test_memo_kept(self):
        self.put(rule('const n = (memo ?? 0) + 1;\n'
                      'if (n === 3) return {wake: "third"};\n'
                      'return n === 5 ? {wake: String(memo)} : {memo: n}'))
        self.run_at(0)
        self.run_at(10)
        self.run_at(20)
        self.run_at(30)                                     # memo stayed 2: the third run gave none back
        self.assertEqual((self.book.take_wakes(), self.book._own['pikes']._memo), (['rule pikes: third'], 2))

    def test_the_same_wake_wakes_once(self):
        self.put(rule('return {wake: view.pop < 20 ? "few" : ""}'))
        for t in (0, 10, 20):
            self.run_at(t)
        self.assertEqual(self.book.take_wakes(), ['rule pikes: few'])
        self.view = replace(self.view, pop=30)
        self.run_at(30)
        self.view = replace(self.view, pop=10)
        self.run_at(40)
        self.assertEqual(self.book.take_wakes(), ['rule pikes: few'])

    def test_a_wake_with_a_changing_number_wakes_once(self):
        self.put(rule('return {wake: view.pop < 20 ? `${view.pop} of 20, ${view.pop / 4} a barracks` : "enough"}'))
        def runs(*pops):
            for pop in pops:
                self.view = replace(self.view, pop=pop)
                self.run_at(self.view.t + 10)
        runs(3, 10, 11, 4)
        self.assertEqual(self.book.take_wakes(), ['rule pikes: 3 of 20, 0.75 a barracks'])
        runs(20, 12)
        self.assertEqual(self.book.take_wakes(), ['rule pikes: enough', 'rule pikes: 12 of 20, 3 a barracks'])

    def test_its_wake_is_a_soon_one(self):
        self.put(rule('return {wake: "few"}'))
        self.run_at(0)
        wake, = planwatch.Watch()._rules(self.book)
        self.assertEqual((wake.kind, wake.text), ('soon', 'rule pikes: few'))

    def test_three_failures_switch_off_and_wake(self):
        self.put(rule('const a = 1;\nview.none.x;'))
        self.run_at(0)
        self.assertIn('failed run 1 of 3: line 2, col 11: TypeError', self.said().word)
        self.run_at(10)
        self.assertEqual((self.said().stuck, self.book.take_wakes()), ('', []))
        self.run_at(20)
        wake, = self.book.take_wakes()
        self.assertTrue(wake.startswith('rule pikes switched off: 3 failed runs in a row, the last: line 2, col 11: TypeE'),
                        wake)
        self.assertIn('send it again', wake)
        self.assertEqual((self.book.rules_on, self.book._own), ({}, {}))
        self.assertEqual(self.tick(30), [])
        self.assertEqual(self.book.take_wakes(), [])
        self.assertEqual(self.put(rule(RETURN_MOVE)), [])                   # and anew
        self.assertEqual(len(self.run_at(40)), 1)

    def test_a_run_that_works_starts_the_count_again(self):
        self.put(rule('if (view.pop !== 11) throw new Error("no");'))
        for i, pop in enumerate((10, 10, 11, 10, 10)):
            self.view = replace(self.view, pop=pop)
            self.run_at(10 * i)
        self.assertIn('failed run 2 of 3', self.said().word)

    def test_a_bad_order_fails_the_run_and_nothing_goes_out(self):
        self.put(rule('return {orders: [%s, {verb: "dance"}], wake: "x", memo: 1}' % MOVE))
        self.assertEqual(self.run_at(0), [])
        self.assertIn("failed run 1 of 3: order 2: unknown verb 'dance'", self.said().word)
        self.assertEqual((self.book.take_wakes(), self.book._own['pikes']._memo), ([], None))

    def test_sixth_refused(self):
        self.assertEqual(self.put(*(rule('return {}', 'r%d' % i) for i in range(5))), [])
        self.assertEqual(self.put(rule('return {}', 'r5')),
                         ['rule r5: at most 5 rules of your own at a time; drop one first'])
        self.assertEqual(self.put(rule('return {wake: "new"}', 'r4')), [])  # one of them again
        self.book.change(drop=['r0'])
        self.assertEqual(self.put(rule('return {}', 'r5')), [])

    # -- an answer that comes too late ----------------------------------------------------------------------------
    def test_an_answer_after_a_drop_is_thrown_away(self):
        self.put(rule(RETURN_MOVE))
        self.tick(0)
        self.over()
        self.book.change(drop=['pikes'])
        self.assertEqual(self.tick(1), [])

    def test_an_answer_after_a_replacement_is_thrown_away(self):
        self.put(rule(RETURN_MOVE))
        self.tick(0)
        self.over()
        self.put(rule('return {}'))
        self.assertEqual((self.book.said, self.book._memo), ({}, {}))       # nothing of the old one is left
        self.assertEqual(self.tick(1), [])
        self.over()
        self.assertEqual(self.tick(2), [])

    def test_an_answer_after_a_hold_is_thrown_away(self):
        """Also when the hold was over before any tick saw it. The rule then runs again at once."""
        for between in (lambda: None, lambda: self.tick(1), lambda: self.tick(1, barred=True)):
            with self.subTest(between):
                self.setUp()
                self.put(rule(RETURN_MOVE))
                self.tick(0)
                self.over()
                self.book.hold()
                between()
                self.book.change(hold=False)
                self.assertEqual(self.tick(2), [])
                self.over()
                self.assertEqual(len(self.tick(3)), 1)

    def test_an_answer_from_before_the_switch_is_thrown_away(self):
        self.put(rule(RETURN_MOVE))
        self.tick(0)
        self.over()
        self.tick(1, barred=True)
        self.assertEqual(self.tick(2), [])

    # -- one run at a time ----------------------------------------------------------------------------------------
    def test_a_run_not_back_yet_skips_the_turn(self):
        go, calls = threading.Event(), []
        self.addCleanup(go.set)

        def slow(path, args):
            calls.append(path)
            go.wait(WAIT_S)
            return {'v': None}
        self.put(rule('await game.state(); ' + RETURN_MOVE, every=5, bridge=slow))
        t0 = time.monotonic()
        self.tick(0)
        self.tick(5)
        self.tick(10)
        self.assertLess(time.monotonic() - t0, 1)           # no tick waited
        self.over()
        self.assertEqual(self.tick(15), [])                 # stopped at its limit, its call still under way
        self.assertIn('failed run 1 of 3: stopped: a run may take 2 s', self.said().word)
        self.assertIsNone(self.book._own['pikes']._run)
        self.assertEqual(len(calls), 1)
        go.set()
        end = time.monotonic() + WAIT_S
        while sandbox.pending(self.book._own['pikes']) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(len(self.run_at(20)), 1)
        self.assertEqual(len(calls), 2)

    def test_code_that_does_not_stop_is_not_started_again(self):
        """An abandoned run keeps a core: its rule runs no other beside it, and ends after its three turns."""
        self.put(rule(RETURN_MOVE))
        with mock.patch.object(sandbox, 'abandoned', lambda owner=None: 1):
            for t in (0, 10):
                self.tick(t)
                self.assertIsNone(self.book._own['pikes']._run)
            self.tick(20)
        self.assertIn('did not stop and still runs', self.book.take_wakes()[0])
        self.assertEqual(self.book.rules_on, {})

    # -- its orders among the others ------------------------------------------------------------------------------
    def orders(self, *orders, t=0, **more):
        self.put(rule('return {orders: [%s]}' % ', '.join(orders)))
        return self.run_at(t, **more)

    def test_units_with_other_orders_are_left_alone(self):
        self.book.direct({1}, 0)
        self.assertEqual(self.orders('{verb: "move", ids: [1, 2], x: 50, y: 50}')[0]['ids'], [2])
        self.assertEqual(self.orders('{verb: "halt", ids: [1]}', t=10), [])
        self.assertEqual((self.said().word, self.said().stuck), ('halt: its units have other orders', ''))

    def test_an_army_order_names_only_free_units(self):
        """The game's own army order would take every unit of the type."""
        self.book.direct({1}, 0)
        got, = self.orders('{army: true, order: "attack-to", x: 40, y: 40, type: "Hoplites"}')
        self.assertEqual((got['army'], got['ids'], 'type' in got, 'take' in got), (True, [2], False, False))
        self.assertEqual(self.orders('{army: true, order: "move", x: 40, y: 40}', t=10)[0]['ids'], [2])

    def test_a_group_is_its_units(self):
        self.view = replace(self.view, units=[*soldiers(1, 2, group='guard'), *soldiers(4)])
        self.assertEqual(self.orders('{verb: "move", ids: "@Guard", x: 50, y: 50}')[0]['ids'], [1, 2])

    def test_at_most_two_units_queued_a_building(self):
        self.assertEqual(self.orders('{verb: "train", type: "Hoplites", count: 9}'),
                         [{'verb': 'train', 'type': 'Hoplites', 'count': 2, 'ids': [2000]}])
        self.view = replace(self.view, buildings=[house(2000, queued=1), house(2001, queued=1)])
        got = self.orders(*['{verb: "train", type: "Hoplites"}'] * 3, t=10)
        self.assertEqual(sorted(a['ids'][0] for a in got), [2000, 2001])
        self.assertEqual((self.said().word, self.said().stuck), ('Hoplites: ' + WHY['full'], ''))

    def test_it_spends_what_the_orders_and_the_budget_leave(self):
        self.view = replace(self.view, treasury={'food': 200, 'timber': 0})
        self.book.change(rules=[{'rule': 'budget', 'keep': {'food': 100}}])
        got = self.orders('{verb: "train", type: "Hoplites", count: 1}', '{verb: "train", type: "Hoplites", count: 1}')
        self.assertEqual(len(got), 1)
        self.assertEqual(self.said().word, 'Hoplites: short of food')
        for t in range(10, 80, 10):
            self.run_at(t)
        self.assertEqual(self.said().stuck, '')             # money comes by itself

    def test_a_market_lot_has_its_price(self):
        self.ask.market = lambda building: {'buy food': {'price': 120, 'ok': True}}
        self.view = replace(self.view, treasury={'wealth': 100})
        self.assertEqual(self.orders('{verb: "use", ids: [2000], button: "Buy Food"}'), [])
        self.assertIn('short of wealth', self.said().word)

    def test_a_build_finds_its_site_and_its_citizen(self):
        self.view = replace(self.view, units=[unit(3), unit(4)])
        self.ask.spots = [(20, 20), (24, 24)]
        build = '{verb: "build", type: "Barracks", city: "Washington", count: 1}'
        got = self.orders(build, build)
        self.assertEqual([(a['x'], a['y'], a['ids']) for a in got], [(20, 20, [3]), (24, 24, [4])])

    def test_what_stands_already_is_not_an_error(self):
        self.ask.prices['Library'], self.ask.types['Library'], self.ask.spots = {'timber': 60}, 0x1B3, []
        library = dict(house(2001), type='Library', type_index=0x1B3, city=0)
        self.view = replace(self.view, units=[unit(3)], buildings=[library])
        got = self.orders('{verb: "build", type: "Library", city: "Washington"}')
        self.assertEqual((got, self.said().stuck), ([], ''))
        self.assertIn('stands already', self.said().word)

    def test_a_blocked_site_is_not_tried_again(self):
        self.view = replace(self.view, units=[unit(3)])
        self.ask.spots = [(20, 20), (24, 24)]
        build = '{verb: "build", type: "Barracks", city: "Washington"}'
        self.orders(build, answers=lambda ids: no('the site is blocked'))
        self.assertEqual([(a['x'], a['y']) for a in self.run_at(10)], [(24, 24)])

    def test_stuck_is_what_the_agent_must_put_right(self):
        self.ask.queue = {2000: []}
        self.put(rule('return {orders: [{verb: "train", type: "Hoplites"}]}'))
        self.run_at(0)
        self.assertEqual((self.said().word, self.said().stuck), ('Hoplites: no building offers it yet', ''))
        for t in (10, 20, 31):
            self.run_at(t)
        self.assertEqual(self.said().stuck, 'Hoplites: no building offers it yet')
        self.ask.queue = {}
        self.run_at(41)
        self.assertEqual(self.said().stuck, '')

    def test_a_refusal_of_the_game_is_stuck_and_passing_ones_are_not(self):
        for reply, stuck in ((no('not your unit: 1'), 'the game refuses move to (50, 50)'), (refused('pay'), '')):
            self.setUp()
            self.put(rule(RETURN_MOVE))
            for t in range(0, 60, 10):
                self.run_at(t, answers=lambda ids: reply)
            self.assertEqual(self.said().stuck, stuck)
        self.assertEqual(len(self.run_at(60)), 1)

    def test_a_game_that_cannot_be_asked_does_not_switch_it_off(self):
        def unread(*_args):
            raise ViewError('the prices cannot be read')
        self.ask.price = unread
        self.assertEqual(self.orders('{verb: "train", type: "Hoplites"}', MOVE)[0]['verb'], 'move')
        self.assertEqual(self.said().word, 'Hoplites: the prices cannot be read')
        self.assertIn('pikes', self.book.rules_on)


class OpTest(test_planops.Case):
    """From the tool's arguments to the orders that leave, through op_plan and the Runner."""

    def custom(self, code=RETURN_MOVE, **more):
        return dict({'rule': 'custom', 'name': 'pikes', 'why': 'nothing keeps the bridge', 'code': code}, **more)

    def logged_rules(self):
        return [r for r in self.records if r[1] == 'plan']

    def setUp(self):
        super().setUp()
        self.records = []
        real = self.d.actions.record

        def record(source, op, args, *more):
            self.records.append((source, op, args))
            return real(source, op, args, *more)
        self.d.actions.record = record

    def over(self, name='pikes'):
        RuleTest.over(self, name)

    def test_from_the_tool_to_the_game(self):
        self.assertEqual(mcp_tools.BY_NAME['plan']['op'], 'plan')
        self.shake()
        self.assertEqual(self.plan(rules=[self.custom()]),
                         ['went in: rule pikes', 'rule pikes would now order: move to (50, 50)', planops.SLEEP_ON])
        self.assertEqual(self.sent(), [])                   # tried out, nothing sent
        self.at(1)
        self.assertEqual(self.sent(), [])
        self.over()
        self.at(2)
        self.assertEqual(self.sent(), [[1]])
        (source, _op, args), = self.logged_rules()
        self.assertEqual((source, args['why']), ('mcp', 'nothing keeps the bridge'))
        self.assertTrue(any(r[2].get('plan') == 'rule pikes' for r in self.records), self.records)
        full = self.plan(resync=True)
        self.assertTrue(any('pikes (rule custom, every 10, why nothing keeps the bridge)' in line for line in full), full)

    def test_it_goes_in_with_the_handshake(self):
        lines = self.shake(rules=[self.custom()])
        self.assertIn('rules you can set: budget custom (settings: api_reference({name: "plan"}))', lines)
        self.assertIn('rule pikes would now order: move to (50, 50)', lines)
        self.assertIn('pikes', self.book.rules_on)

    def test_bad_code_not_kept(self):
        self.shake()
        for code, why in (('const a = 1;\nconst b: = 2;', 'line 2, col 10: '), ('const a = 1;\na.b.c;', 'line 2, col 5: TypeE'),
                          ('return {orders: [{verb: "dance"}]}', "order 1: unknown verb 'dance'")):
            line, went, _then = self.plan(rules=[self.custom(code), {'rule': 'budget', 'keep': {}}])
            self.assertTrue(line.startswith('refused: rule pikes: ' + why), line)
            self.assertEqual(went, 'went in: rule budget')
        self.assertNotIn('pikes', self.book.rules_on)
        self.assertEqual(self.logged_rules(), [])

    def test_why_required(self):
        self.shake()
        for entry, why in ((self.custom(why=' '), 'why is needed'), (self.custom(every=4), 'every is a number of game sec'),
                           (self.custom(name='Pikes!'), 'name is a short name'), (self.custom(name='12'), 'name is a short'),
                           (self.custom(name='budget'), 'the name budget is taken'), (self.custom(speed=1), 'unknown setting'),
                           (self.custom(routine='x'), 'give code, or routine'), (self.custom(' '), 'code is the text')):
            line, _then = self.plan(rules=[entry])
            self.assertTrue(line.startswith('refused: rule ') and why in line, line)
        self.assertEqual(self.book.rules_on, {})

    def test_routine_by_name(self):
        self.d.memory.save('keep-bridge', RETURN_MOVE)
        self.addCleanup(self.d.memory.remove, 'keep-bridge')
        self.shake()
        self.assertEqual(self.plan(rules=[self.custom(None, routine='keep-bridge')])[1],
                         'rule pikes would now order: move to (50, 50)')
        self.assertEqual(self.book.rules_on['pikes']['routine'], 'keep-bridge')
        self.assertEqual(self.plan(rules=[self.custom(None, routine='none', name='two')]),
                         ['refused: rule two: no saved routine named none', planops.SLEEP_ON])

    def test_its_reads_go_through_the_dispatch(self):
        """As the plan's own source, so the switches limit them; a call that acts never gets there."""
        self.shake()
        seen, real = [], self.d.dispatch

        def dispatch(req):
            seen.append((req['op'], req['args'].get('_source')))
            return real(req)
        with mock.patch.object(self.d, 'dispatch', dispatch):
            self.plan(rules=[self.custom('try { await units.tile({x: 1, y: 1}); } catch (e) {}\n'
                                         'await order.order(%s);' % MOVE)])
        self.assertEqual(seen, [('tile', 'plan')])
        self.assertEqual(self.sent(), [])

    def slow(self):
        """A rule whose code waits in a read of the game until the returned event is set."""
        go = threading.Event()
        self.addCleanup(go.set)
        self.shake()
        self.plan(rules=[self.custom('if (view.t > 0) await game.state(); ' + RETURN_MOVE)])
        real = self.d.api_call

        def call(path, args, source='mcp'):
            if source == planops.SOURCE:
                go.wait(WAIT_S)
                return {'v': None}
            return real(path, args, source)
        self.d.api_call = call
        self.at(1)
        self.assertFalse(self.book._own['pikes']._run.done)
        return go

    def test_a_slow_rule_does_not_delay_a_report(self):
        self.slow()
        self.assertEqual(self.plan(), 'pending')
        t0 = time.monotonic()
        self.assertTrue(self.d._plan.lock.acquire(timeout=0.1))
        self.d._plan.lock.release()
        self.at(60)
        self.assertTrue(self.plan(cont=True)[0].startswith('REPORT 2, 0:00 to 1:00'))
        self.assertLess(time.monotonic() - t0, 1)
        self.assertFalse(self.book._own['pikes']._run.done)

    def test_the_dry_run_holds_no_lock_of_the_runner(self):
        self.shake()
        inside, go, real = threading.Event(), threading.Event(), self.d.api_call
        self.addCleanup(go.set)

        def call(path, args, source='mcp'):
            inside.set()
            go.wait(WAIT_S)
            return {'v': None}
        self.d.api_call = call
        got = []
        t = threading.Thread(target=lambda: got.append(self.plan(rules=[self.custom('await game.state();')], hold=True)),
                             daemon=True)
        t.start()
        self.assertTrue(inside.wait(WAIT_S))
        self.assertTrue(self.book.held)                     # its hold counts already
        t0 = time.monotonic()
        self.at(1)
        self.assertLess(time.monotonic() - t0, 1)
        go.set()
        t.join(WAIT_S)
        self.d.api_call = real
        self.assertEqual(got, [['went in: rule pikes', 'rule pikes would now order nothing', planops.SLEEP_ON]])

    def test_run_code_not_blocked_by_rule(self):
        """Nor by one whose call still runs after its limit."""
        self.slow()
        run_code = lambda: self.d.handle({'op': 'run_code', 'args': {'code': 'return 7'}})     # noqa: E731
        self.assertEqual(run_code()['data']['value'], 7)
        self.over()
        self.assertEqual(sandbox.pending(self.book._own['pikes']), 'game.state')
        self.assertEqual(run_code()['data']['value'], 7)

    def test_a_rule_not_blocked_by_run_code(self):
        self.shake()
        go = threading.Event()
        self.addCleanup(go.set)
        sandbox.run('await game.state()', lambda path, args: go.wait(WAIT_S) and {'v': None}, timeout_ms=50)
        self.assertEqual(sandbox.pending(), 'game.state')
        self.plan(rules=[self.custom()])
        self.at(1)
        self.over()
        self.at(2)
        self.assertEqual(self.sent(), [[1]])
        go.set()

    def test_an_answer_for_another_match_is_thrown_away(self):
        self.shake(rules=[self.custom()])
        self.at(500)
        self.over()
        self.g.rpc.now['frame'] = 30                        # a new battle in the same process
        self.d._plan.step()
        self.assertEqual(self.sent(), [])
        self.assertIn('HANDSHAKE ENDED', self.plan()[0])
        self.shake()
        self.at(5)
        self.assertEqual((self.sent(), self.book.rules_on), ([], {}))

    def test_rules_that_take_too_long_to_try_are_refused(self):
        self.patch(planops, 'TRY_S', 0.0)
        self.shake()
        self.assertEqual(self.plan(rules=[self.custom()]),
                         ['refused: rule pikes: not tried: the rules before it took too long; send it again', planops.SLEEP_ON])

    def test_a_sixth_is_refused_in_the_answer(self):
        self.shake()
        lines = self.plan(rules=[self.custom('return {}', name='r%d' % i) for i in range(6)])
        self.assertEqual(lines[0], 'refused: rule r5: at most 5 rules of your own at a time; drop one first')
        self.assertEqual(lines[1], 'went in: rule r0 | rule r1 | rule r2 | rule r3 | rule r4')
        self.assertEqual((len(lines), lines[-1]), (8, planops.SLEEP_ON))

    def test_a_missing_sandbox_is_said(self):
        self.shake()
        with mock.patch.object(codedeps, 'status', lambda: (False, 'the TypeScript compiler is missing')):
            self.assertEqual(self.plan(rules=[self.custom()]), [
                'refused: rule pikes: the TypeScript compiler is missing', planops.SLEEP_ON])

    # -- what happens while it runs or is tried out ---------------------------------------------------------------
    def test_an_answer_from_before_play_by_lmh_is_thrown_away(self):
        """With Matrix Vision off the match is not read then, so no tick sees the switch."""
        self.shake(rules=[self.custom()])
        self.at(1)
        self.over()
        self.d.play_mode = 'lmh'
        for t in (2, 100, 300):
            self.at(t)
        self.d.play_mode = 'wire'
        self.at(301)
        self.assertEqual(self.sent(), [])
        self.over()
        self.at(302)
        self.assertEqual(self.sent(), [[1]])                # on what it sees now

    def during_the_trial(self, meanwhile, **args):
        """The lines of a call whose rule is being tried out while meanwhile() goes on."""
        inside, go, got, real = threading.Event(), threading.Event(), [], self.d.api_call
        self.addCleanup(go.set)

        def call(path, args, source='mcp'):
            inside.set()
            go.wait(WAIT_S)
            return {'v': None}
        self.d.api_call = call
        request = dict({'rules': [self.custom('await game.state(); ' + RETURN_MOVE)], 'slice_s': 0, '_source': 'mcp'}, **args)
        t = threading.Thread(target=lambda: got.append(self.d._dispatch({'op': 'plan', 'args': request})[0]), daemon=True)
        t.start()
        self.assertTrue(inside.wait(WAIT_S))
        meanwhile()
        go.set()
        t.join(WAIT_S)
        self.d.api_call = real
        self.assertTrue(got and got[0]['ok'], got)
        return got[0]['data']

    def test_a_newer_call_during_the_trial_has_the_say(self):
        self.shake(rules=[self.custom()])
        data = self.during_the_trial(lambda: self.plan(drop='pikes'), hold=True)
        self.assertEqual(data['lines'], ['a newer plan call took over; nothing of this call went in but the hold; '
                                         'send it again'])
        self.assertEqual((self.book.rules_on, self.logged_rules()[1:]), ({}, []))

    def test_a_call_overtaken_between_its_slices_says_that_nothing_went_in(self):
        self.shake()
        self.patch(planops, 'LOCK_S', 0)
        self.assertEqual(self.plan(rules=[self.custom()]), 'pending')       # trying it out took the slice
        old = self.call
        self.plan()
        self.assertEqual(self.plan(cont=True, call=old), ['a newer plan call took over; nothing of this call went in; '
                                                          'send it again'])

    def test_a_newer_call_during_the_handshakes_trial_has_the_say(self):
        data = self.during_the_trial(self.plan, handshake={'every': 60})
        self.assertEqual(data['lines'], ['HANDSHAKE: a newer plan call took over; nothing of this call went in; '
                                         'send it again'])
        self.assertEqual(self.book.rules_on, {})

    def test_a_newer_call_while_the_lock_is_waited_for_has_the_say(self):
        self.shake()
        self.patch(planops, 'LOOK_S', WAIT_S)
        got, last, lock = [], self.d._plan_call, self.d._plan.lock
        with lock:
            t = threading.Thread(target=lambda: got.append(self.plan(1, orders=[{'verb': 'halt', 'ids': [1]}])), daemon=True)
            t.start()
            while self.d._plan_call is last:
                time.sleep(0.001)
            time.sleep(0.05)                                # it waits for the lock now
            self.d._plan_call = planops._Call(99, False, None, {}, False, False)
        t.join(WAIT_S)
        self.assertEqual((got, self.book.orders), ([['a newer plan call took over; nothing of this call went in; '
                                                      'send it again']], []))

    def new_match(self):
        self.g.rpc.now['frame'] = 30                        # a new battle in the same process

    def test_a_new_match_during_the_trial_ends_the_plan(self):
        self.shake()
        self.at(500)
        book = self.book
        lines = self.during_the_trial(self.new_match)['lines']
        self.assertEqual(lines, [planrun.NEW_MATCH])
        self.assertEqual(book.rules_on, {})

    def test_a_new_match_during_the_handshakes_trial(self):
        """The changes, the hold with them, go to the match that plays when they go in."""
        self.shake()
        self.at(500)
        book = self.book
        data = self.during_the_trial(self.new_match, handshake={'every': 60}, hold=True)
        self.assertTrue(data.get('pending'), data)
        self.assertEqual(book.rules_on, {})
        self.call = data['call']
        lines = self.plan(cont=True)
        self.assertIn('went in: rule pikes', lines)
        self.assertIsNot(self.book, book)
        self.assertEqual((list(self.book.rules_on), self.book.held), (['pikes'], True))

    # -- the trial shows what the rule will do --------------------------------------------------------------------
    def know(self, **types):
        """Types the game knows, each offered by every building: Hoplites=(5, {'food': 60})."""
        known = self.d._plan.ask
        known.prices.update((name, price) for name, (_index, price) in types.items())
        known.types.update((name, index) for name, (index, _price) in types.items())

    def test_the_trial_checks_the_names(self):
        self.shake()
        self.know(Hoplites=(5, {}))
        self.assertEqual(self.plan(rules=[self.custom('return {orders: [{verb: "train", type: "Hoplitess"}]}')])[0],
                         'refused: rule pikes: order 1: no unit type is called Hoplitess')

    def test_a_live_run_checks_the_names(self):
        self.shake()
        self.know(Hoplites=(5, {}))
        self.plan(rules=[self.custom('return {orders: [{verb: "train", type: view.t > 0 ? "Hoplitess" : "Hoplites"}]}')])
        self.run_at(1)
        self.assertEqual(self.said().word, 'failed run 1 of 3: order 1: no unit type is called Hoplitess')

    def test_the_trial_sees_busy_units_and_claims_as_a_tick_does(self):
        self.shake(rules=[{'rule': 'budget', 'keep': {'food': 70}}])
        self.know(Farm=(4, {'timber': 5000}))
        self.plan(orders=[{'verb': 'move', 'ids': [1], 'x': 50, 'y': 50}, {'verb': 'build', 'type': 'Farm', 'x': 9, 'y': 9}])
        self.at(1)
        code = 'return {wake: [...view.army.map(u => u.busy), view.claimed.food, view.claimed.timber].join(" ")}'
        lines = self.plan(rules=[self.custom(code)])
        self.assertIn('rule pikes would now wake you: true false 70 5000', [
            line.replace('order: wake', 'wake') for line in lines])
        self.run_at(2)
        self.assertEqual(self.said().wake, 'rule pikes: true false 70 5000')

    # -- code that does not stop ----------------------------------------------------------------------------------
    def leave(self, owner):
        """A run of this owner's that did not stop and still runs."""
        go = threading.Event()
        t = threading.Thread(target=go.wait, args=(WAIT_S,), daemon=True)
        t.start()
        self.addCleanup(t.join, WAIT_S)         # after go.set: the next test must not find it
        self.addCleanup(go.set)
        with sandbox._abandoned_lock:
            sandbox._abandoned.append((owner, t))
        return go, t

    def test_no_new_rule_while_code_of_an_old_one_still_runs(self):
        self.shake()
        go, t = self.leave(rule(RETURN_MOVE, 'old'))
        line, _then = self.plan(rules=[self.custom()])
        self.assertEqual(line, 'refused: rule pikes: not tried: the code of rule old did not stop and still runs; no rule of '
                               'yours goes in while it does, which may last until the engine starts again; the ready-made '
                               'rules and orders still work')
        go.set()
        t.join(WAIT_S)
        self.assertEqual(self.plan(rules=[self.custom()])[0], 'went in: rule pikes')

    def test_what_run_code_left_running_does_not_stop_a_rule(self):
        self.shake()
        self.leave('code')
        self.assertEqual(self.plan(rules=[self.custom()])[0], 'went in: rule pikes')
        self.run_at(1)
        self.assertEqual((self.sent(), self.said().word), ([[1]], ''))

    def test_a_rules_calls_are_not_the_programs(self):
        """run_code's refusal names the call its own program makes."""
        self.shake(rules=[self.custom('try { await units.tile({x: 1, y: 1}); } catch (e) {}')])
        self.d._code_call = 'order.plan'
        seen, real = [], self.d.dispatch

        def dispatch(req):
            seen.append(self.d._code_call)
            return real(req)
        with mock.patch.object(self.d, 'dispatch', dispatch):
            self.at(1)
            self.over()
        self.assertEqual((seen, self.d._code_call), (['order.plan'], 'order.plan'))

    # -- its orders, as they leave --------------------------------------------------------------------------------
    def said(self, name='pikes'):
        return self.book.said[name]

    def run_at(self, t, **more):
        self.at(t, **more)
        self.over()
        self.at(t + 1)

    def caught(self, reply=lambda args: ok(args.get('ids') or [])):
        """The arguments of each order the runner sends from now on, answered by reply()."""
        out = []

        def dispatch(send, key):
            out.append(send.want.args)
            return reply(send.want.args)
        self.d._plan_dispatch = dispatch
        return out

    def test_the_population_limit_cuts_a_training(self):
        self.shake()
        self.know(Hoplites=(5, {'food': 1}))
        self.plan(rules=[self.custom('return {orders: [{verb: "train", type: "Hoplites", count: 2}]}')])
        out = self.caught()
        self.run_at(1, pop=49, pop_cap=50)
        self.assertEqual([(a['ids'], a['count']) for a in out], [([2000], 1)])

    def test_the_orders_of_a_run_share_the_room_for_population(self):
        self.view = replace(self.view, buildings=[house(2000), house(2001), house(2002)], pop=49, pop_cap=50)
        self.shake()
        self.know(Hoplites=(5, {'food': 1}))
        out = self.caught()
        train = '{verb: "train", type: "Hoplites"%s}'
        self.plan(rules=[self.custom('return {orders: [%s]}' % ', '.join([train % ''] * 3))])
        self.run_at(1)
        self.assertEqual([a['count'] for a in out], [1])
        self.assertEqual(self.said().word, 'Hoplites: population limit; Hoplites: population limit')
        del out[:]
        self.plan(rules=[self.custom('return {orders: [%s]}' % train % ', ids: [2000, 2001, 2002]')])
        self.run_at(20)                                     # each building queues the count
        self.assertEqual([(len(a['ids']), a['count']) for a in out], [(1, 1)])

    def test_the_population_limit_is_stuck_unless_it_is_being_raised(self):
        self.shake()
        self.know(Hoplites=(5, {'food': 1}))
        self.plan(rules=[self.custom('return {orders: [{verb: "train", type: "Hoplites"}]}')])
        self.view = replace(self.view, pop=50, pop_cap=50)
        for t in range(1, 50, 10):
            self.run_at(t)
        self.assertEqual(self.said().stuck, 'Hoplites: population limit')
        with mock.patch.object(planclaims, '_raised', lambda *a: True):
            for t in range(51, 100, 10):
                self.run_at(t)
        self.assertEqual((self.said().word, self.said().stuck), ('Hoplites: population limit', ''))

    def test_a_lot_to_sell_is_paid_from_what_is_free(self):
        self.shake(rules=[self.custom('return {orders: [{verb: "use", ids: [2000], button: "Sell Food"}]}')])
        self.d._plan.ask.market = lambda building: {'sell food': {'price': 60, 'ok': True}}
        out = self.caught()
        self.run_at(1, treasury={'food': 90, 'wealth': 500})
        self.assertEqual((out, self.said().word), ([], 'use: short of food'))
        self.run_at(11, treasury={'food': 100, 'wealth': 0})
        self.assertEqual([a['button'] for a in out], ['Sell Food'])

    def test_stuck_takes_a_second_run_that_says_so(self):
        """However long the first one stands."""
        for refusing, text in ((False, 'Hoplites: no building offers it yet'), (True, 'the game refuses move to (50, 50)')):
            with self.subTest(text):
                self.doCleanups()               # the daemon of the case before, and its patches
                self.setUp()
                self.shake()
                self.know(Hoplites=(5, {}))
                self.d._plan.ask.queue = {2000: []}
                if refusing:
                    self.caught(lambda args: no('not your unit: 1'))
                self.plan(rules=[self.custom(RETURN_MOVE if refusing else
                                             'return {orders: [{verb: "train", type: "Hoplites"}]}', every=60)])
                self.run_at(1)
                self.at(3)
                self.at(50)
                self.assertEqual(self.said().stuck, '')
                self.run_at(61)
                self.assertEqual(self.said().stuck, text)

    def test_a_nations_own_unit_goes_by_the_common_name(self):
        self.shake()
        known = self.d._plan.ask
        known.types.update({'Hoplites': 5, 'Royal Hoplites': 6})
        known.queue = {2000: [{'name': 'Royal Hoplites', 'type': 6, 'ok': True, 'why': '', 'kind': 'unit', 'cost': {}}]}
        known.line = lambda index: [6, 5] if index == 6 else [index]
        self.plan(rules=[self.custom('return {orders: [{verb: "train", type: "Hoplites"}]}')])
        out = self.caught()
        self.run_at(1)
        self.assertEqual([a['type'] for a in out], ['Royal Hoplites'], self.said())

    # -- what it is refused for -----------------------------------------------------------------------------------
    def test_bad_values_are_refused(self):
        self.shake()
        for order, why in (('{verb: "halt", ids: ["\u00b2"]}', 'ids are ids of yours or @GROUP'),
                           ('{verb: "move", ids: [1], x: 5}', 'x and y go together'),
                           ('{verb: "move", ids: [1], x: NaN, y: 5}', 'x and y go together'),
                           ('{verb: "move", ids: [1], x: 0 / 0, y: undefined + 1}', 'x and y go together'),
                           ('{army: true, order: "move", x: NaN, y: 5}', 'x and y go together')):
            line, = self.plan(rules=[self.custom('return {orders: [%s]}' % order)])[:1]
            self.assertTrue(line.startswith('refused: rule pikes: order 1: ' + why), line)

    def test_a_long_error_is_cut(self):
        self.shake()
        for code in ('throw new Error("x".repeat(5000))', 'return {orders: [{verb: "x".repeat(5000)}]}'):
            line = self.plan(rules=[self.custom(code)])[0]
            self.assertTrue(line.endswith('xxx...'), line[-40:])
            self.assertLess(len(line), 400)

    # -- the answer -----------------------------------------------------------------------------------------------
    def test_now_gives_the_report_with_the_answer(self):
        self.shake()
        self.at(10)
        lines = self.plan(rules=[self.custom()], orders=[{'verb': 'dance'}], now=True)
        self.assertEqual(lines[:3], ["refused: order entry 1 not added: unknown verb 'dance'", 'went in: rule pikes',
                                     'rule pikes would now order: move to (50, 50)'])
        self.assertTrue(lines[3].startswith('REPORT 2, 0:00 to 0:10'), lines[3])
        self.assertNotIn(planops.SLEEP_ON, lines)


if __name__ == '__main__':
    unittest.main()
