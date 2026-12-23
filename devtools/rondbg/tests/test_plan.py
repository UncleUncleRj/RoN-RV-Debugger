"""plan.py and planstates.py: the order list, claims, what to send and when an order is done or failed."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import orderwords  # noqa: E402
import plan  # noqa: E402
import planreport  # noqa: E402
import planwords  # noqa: E402
from plan import Said, Send, View, Want  # noqa: E402

RICH = {'food': 500, 'timber': 500, 'wealth': 500, 'knowledge': 500, 'metal': 500, 'oil': 500}


def unit(oid, x=10, y=10, type='Citizen', idle=True, **more):
    return dict({'id': oid, 'type': type, 'type_index': 0, 'x': x, 'y': y, 'military': type != 'Citizen',
                 'hurt': False, 'idle': idle, 'orders': 0, 'job': 'idle' if idle else 'other', 'at': None,
                 'target': None, 'goal': None, 'gathers': None}, **more)


def house(oid, type='Barracks', x=30, y=30, built=True, queued=0):
    return {'id': oid, 'type': type, 'type_index': 0, 'x': x, 'y': y, 'city': 0, 'built': built, 'queued': queued,
            'hp': 100}


def view(t=0.0, treasury=None, units=(), buildings=(), events=(), enemies=(), pop=10, pop_cap=50, techs=None,
         age_index=0):
    return View(t=t, frame=int(t * 15), paused=False, me=1, age='Ancient', age_index=age_index,
                treasury=dict(RICH if treasury is None else treasury), per_min={}, pop=pop, pop_cap=pop_cap,
                techs=dict(techs or {}), units=list(units), buildings=list(buildings),
                cities=[{'index': 0, 'name': 'Washington', 'tx': 20, 'ty': 20, 'radius': 12}], goods=[],
                caravan_max=None, enemies=list(enemies), events=list(events))


def event(kind, id=-1, who=0, type=-1, name='', b=-1):
    return {'kind': kind, 'frame': 0, 'who': who, 'id': id, 'x': 0, 'y': 0, 'type': type, 'a': -1, 'b': b,
            'seen': 1, 'me': 0, 'name': name}


class Ask(plan.Ask):
    def __init__(self, prices=None, spots=((20, 20),), queue=None):
        self.prices = prices or {}
        self.techs = {}                 # name -> what research() says
        self.types = {}                 # name as written -> type index
        self.spots = list(spots)
        self.queue = queue or {}
        self.lines = {}                 # building -> the type indices in its queue, None when it cannot be read

    def in_queue(self, building_id):
        return self.lines.get(building_id)

    def tech_line(self, type_index):
        return None

    def queueable(self, building_id):
        """What self.queue says, else every priced name offered."""
        return self.queue.get(building_id, [{'name': n, 'type': self.types.get(n), 'ok': True, 'why': ''}
                                            for n in self.prices])

    def menu(self):
        return []

    def site(self, name, city_index, outside=False, skip=()):
        return next((s for s in self.spots if s not in skip), None)

    def price(self, name, verb):
        return dict(self.prices.get(name, {}))

    def research(self, name):
        return self.techs.get(name)

    def resolve(self, name, verb):
        return self.types.get(name)


def ok(sent, line='the engine: 1 of 1 took the order'):
    return {'ok': True, 'data': {'lines': ['sent', line], 'sent': list(sent)}}


def no(text):
    return {'ok': False, 'error': text}


def refused(code, type_name='Farm'):
    return no(orderwords.refusal(code, type_name))


def move(ids, x=50, y=50, **more):
    return dict({'verb': 'move', 'ids': ids, 'x': x, 'y': y}, **more)


class Base(unittest.TestCase):
    def setUp(self):
        self.ask = Ask(prices={'Farm': {'timber': 50}, 'Citizen': {'food': 40}, 'Hoplite': {'food': 60},
                               'Written Word': {'food': 100}})
        self.book = plan.Book({})

    def add(self, *entries):
        self.assertEqual(self.book.change(orders=list(entries)), [])
        return self.book.orders[-len(entries):]

    def tick(self, v):
        return self.book.tick(v, self.ask)

    def start(self, v, sent=None):
        """Tick and answer every send with success."""
        sends = self.tick(v)
        for s in sends:
            self.book.answered(s, ok(sent if sent is not None else s.want.args.get('ids') or []), v)
        return sends


class ReadyTest(Base):
    def test_units_ordered_directly_since_the_tick_are_left_alone(self):
        v = view(units=[unit(i) for i in (1, 2, 3)])
        both, one = self.add(move([1, 2]), move([3]))
        self.book.direct({1}, 0)                            # before the tick: a waiting order takes them all the same
        sends = self.tick(v)
        self.assertEqual([self.book.ready(s)[0].want.args['ids'] for s in sends], [[1, 2], [3]])
        self.book.direct({1, 3}, 0)
        self.assertEqual(self.book.ready(sends[0])[0].want.args['ids'], [2])
        self.assertEqual(self.book.ready(sends[1]), (None, 'its units were ordered directly'))
        self.assertEqual((one.state, one.why), ('failed', 'replaced by a direct order'))
        self.assertEqual(both.state, 'waiting')

    def test_units_the_engine_picked_are_picked_again(self):
        o, = self.add({'verb': 'move', 'x': 50, 'y': 50, 'take': {'type': 'Citizen', 'count': 1}})
        v = view(units=[unit(1), unit(2, 40, 40)])
        send, = self.tick(v)
        taken = send.want.args['ids']
        self.book.direct(set(taken), 0)
        none, why = self.book.ready(send)
        self.assertIsNone(none)
        self.book.answered(send, {'ok': False, 'held': why}, v)
        self.assertEqual((o.state, o.pending), ('waiting', False))
        self.assertNotEqual(self.tick(replace(v, t=1))[0].want.args['ids'], taken)

    def test_what_was_not_sent_is_no_failure(self):
        o, = self.add(move([1], within=5))
        for t in (0, 100, 200):
            v = view(t=t, units=[unit(1)])
            for s in self.book.tick(v, self.ask, barred=t == 100):
                self.book.answered(s, {'ok': False, 'held': 'refused by Play-by-LMH: not yours'}, v)
        self.assertEqual((o.state, o.why), ('waiting', 'refused by Play-by-LMH: not yours'))

    def test_a_hold_stops_everything_on_its_way(self):
        o, = self.add(move([1]))
        v = view(units=[unit(1)])
        self.start(v, [1])
        self.book.change(drop=[1], undo=True)
        undo, = self.tick(v)
        self.assertTrue(undo.undo)
        self.book.hold()
        self.assertEqual(self.book.ready(undo), (None, 'on hold'))
        self.book.answered(undo, {'ok': False, 'held': 'on hold'}, v)
        self.assertEqual(self.book.take_notes(), ['undo of order 1 was not sent: on hold'])

    def test_an_undo_kept_back_leaves_units_ordered_since(self):
        """On hold, paused or barred the undo waits; a direct order that came later keeps its units."""
        for barred in (False, True):
            with self.subTest(barred=barred):
                self.book = plan.Book({})
                self.add(move([1, 2]), move([3]))
                v = view(units=[unit(i) for i in (1, 2, 3)])
                self.start(v)
                self.book.change(drop=['orders'], undo=True, hold=not barred)
                self.assertEqual(self.book.tick(v, self.ask, barred=barred), [])
                self.book.direct({1, 3}, 1)
                self.assertEqual(self.book.tick(replace(v, t=1), self.ask, barred=barred), [])
                self.book.change(hold=False)
                self.assertEqual([(s.want.args['ids'], s.undo) for s in self.tick(replace(v, t=2))], [([2], True)])
                self.assertEqual(self.book.take_notes(), [])

    def test_an_undo_leaves_units_a_later_order_of_the_list_took(self):
        """The undo comes with the answer of its order, before the later one is sent."""
        self.add(move([1]), move([1], x=9))
        v = view(units=[unit(1)])
        first, second = self.tick(v)
        self.book.change(drop=[1], undo=True)
        self.book.answered(first, ok([1]), v)
        self.book.answered(second, ok([1]), v)
        self.assertEqual(self.tick(replace(v, t=1)), [])

    def test_each_side_has_its_own_hold(self):
        self.book.hold()
        self.book.hold(by_person=True)                      # as it comes in the middle of the agent's release
        self.assertEqual(len(self.book.change(hold=False)), 1)
        self.assertTrue(self.book.held)
        self.book.change(hold=False, by_person=True)
        self.assertFalse(self.book.held)

    def test_a_send_whose_answer_could_not_be_worked_in(self):
        o, kept = self.add(move([1]), move([2]))
        v = view(units=[unit(1), unit(2)])
        first, second = self.tick(v)
        self.book.unanswered(first, {'ok': True}, 'KeyError')
        self.book.unanswered(second, {'ok': False, 'held': 'on hold'}, 'KeyError')
        self.assertEqual((o.state, o.why), ('failed', 'it was sent, but its answer could not be worked in (KeyError)'))
        self.assertEqual((kept.state, kept.pending), ('waiting', False))
        self.book.rules_on = {'work': {}}
        self.book.unanswered(plan.Send('work', first.want), {'ok': True}, 'KeyError')
        self.assertEqual(self.book._memo['work']['replies'], [(first.want, 'ok')])
        self.book.unanswered(replace(first, undo=True), {'ok': True}, 'KeyError')
        self.assertIn('could not be worked in', self.book.take_notes()[0])

    def test_odd_drops_are_refused(self):
        self.assertEqual(self.book.change(drop=[None, {'a': 1}], rules=[{'rule': ['x']}]),
                         ['drop: there is no open order None', "drop: there is no open order {'a': 1}",
                          "rule ['x']: there is no such rule"])


class ClassifyTest(unittest.TestCase):
    def test_refusals_that_wait(self):
        self.assertEqual(plan.classify(orderwords.refusal('pay', 'Farm', res={'cost': [0, 50], 'stock': [0, 1]})),
                         'pay')
        self.assertEqual(plan.classify(orderwords.refusal('can_queue', 'Citizen')), 'can_queue')
        detail = {'buildings': [{'building': True, 'active': True, 'fail': 2}], 'sent': [2001]}
        self.assertEqual(plan.classify(orderwords.refusal('can_queue', 'Citizen', res=detail)), 'can_queue')
        site = {'buildings': [{'building': True, 'active': False}], 'sent': [2001]}
        self.assertEqual(plan.classify(orderwords.refusal('can_queue', 'Citizen', res=site)), 'unfinished')
        self.assertEqual(plan.classify(orderwords.refusal('package_full')), 'package_full')
        self.assertEqual(plan.classify(orderwords.refusal('dropped')), 'package_full')
        for kind in ('pay', 'can_queue', 'package_full', 'unfinished'):
            self.assertIn(kind, planwords.RETRY)

    def test_others(self):
        self.assertEqual(plan.classify('build Farm at tile (1, 2): the site is blocked: water'), 'blocked')
        self.assertEqual(plan.classify('the engine: nothing: no queue changed (2001: 0)'), 'nothing')
        self.assertEqual(plan.classify(orderwords.refusal('city_limit', 'City')), 'final')
        self.assertEqual(plan.classify(orderwords.refusal('avail', 'Tank')), 'final')


class StatesTest(Base):
    def test_waits_for_resources_then_sends(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        self.assertEqual(self.tick(view(treasury={'food': 30}, buildings=[house(2001)])), [])
        self.assertEqual((o.state, o.why), ('waiting', 'short 10 food'))
        sends = self.tick(view(t=1, buildings=[house(2001)]))
        self.assertEqual([(s.owner, s.want.args['verb']) for s in sends], [(1, 'train')])
        self.book.answered(sends[0], ok([2001]), view(t=1, buildings=[house(2001)]))
        self.assertEqual(o.state, 'under way')

    def test_after_waits_for_done(self):
        a, b, c = self.add({'verb': 'halt', 'ids': [1]}, {'verb': 'halt', 'ids': [2], 'after': 1},
                           {'verb': 'halt', 'ids': [3], 'after': 'last'})
        v = view(units=[unit(1), unit(2), unit(3)])
        sends = self.tick(v)
        self.assertEqual([s.owner for s in sends], [1])
        self.assertEqual(b.why, 'after order 1')
        self.book.answered(sends[0], no('refused: not yours'), v)
        self.assertEqual(self.tick(v), [])
        self.assertEqual((b.state, b.why), ('failed', 'order 1 failed'))
        self.assertEqual((c.state, c.why), ('failed', 'order 2 failed'))

    def test_after_done_sends_the_next(self):
        self.add({'verb': 'halt', 'ids': [1]}, {'verb': 'halt', 'ids': [2], 'after': 'last'})
        v = view(units=[unit(1), unit(2)])
        self.start(v)
        self.assertEqual([s.owner for s in self.tick(v)], [2])

    def waits(self, o, seconds, start=0, **poor):
        """The book once a second from `start` on, until the order ends: that second, or None."""
        for t in range(start, start + seconds):
            self.tick(view(t=t, units=[unit(1)], buildings=[house(2001, 'City Center')], **poor))
            if o.state != 'waiting':
                return t
        return None

    def test_an_order_waits_longer_for_its_price_than_for_anything_else(self):
        train = {'verb': 'train', 'ids': [2001], 'type': 'Citizen'}
        o, = self.add(train)
        self.assertEqual(self.waits(o, 700, treasury={}), 600)
        self.assertEqual((o.state, o.why), ('failed', 'not started in 600 s: short 40 food'))
        o, = self.add(train)
        self.assertEqual(self.waits(o, 700, pop=50), 120)
        self.assertEqual(o.why, 'not started in 120 s: population limit (50 of 50)')
        for within in (120, 60, 700):                       # one that is given counts for the price too
            o, = self.add(dict(train, within=within))
            self.assertEqual(self.waits(o, 800, treasury={}), within)
            self.assertEqual(o.why, 'not started in %d s: short 40 food' % within)

    def test_the_wait_for_the_price_does_not_count_against_the_other_waits(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        self.assertIsNone(self.waits(o, 501, treasury={}))
        self.assertIsNone(self.waits(o, 100, 501, pop=50))
        self.assertIsNone(self.waits(o, 90, 601, treasury={}))
        self.assertEqual(self.waits(o, 100, 691, pop=50), 711)      # 120 s at the population limit in all
        self.assertIn('not started in 120 s', o.why)

    def test_a_price_the_game_refuses_waits_as_long(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        for t in range(0, 700):
            for s in self.tick(view(t=t, buildings=[house(2001, 'City Center')])):
                self.book.answered(s, refused('pay', 'Citizen'), view(t=t))
            if o.state != 'waiting':
                break
        self.assertEqual((t, o.state), (600, 'failed'))

    def test_production_goes_outside_the_city_circle(self):
        asked = []
        self.ask.site = lambda name, city, outside=False, skip=(): asked.append((name, city, outside)) or (40, 40)
        self.ask.types = {'Barracks': 0x1AB, 'barr': 0x1AB, 'Farm': 0x1A1}
        self.ask.prices.update(Barracks={}, barr={})
        self.add(*({'verb': 'build', 'type': t, 'city': 0} for t in ('Barracks', 'barr', 'Farm')))
        self.tick(view(units=[unit(i) for i in range(1, 7)]))
        self.assertEqual(asked, [('Barracks', 0, True), ('barr', 0, True), ('Farm', 0, False)])
        self.ask.site = lambda *a, **kw: None
        o, = self.add({'verb': 'build', 'type': 'Barracks', 'city': 0})
        self.tick(view(t=1, units=[unit(9)]))
        self.assertEqual(o.why, "no free site outside the city's circle")

    def test_within_counts_waiting_only(self):
        poor = {'food': 500, 'timber': 44}
        a, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'within': 120})
        b, = self.add({'verb': 'halt', 'ids': [9], 'after': 1, 'within': 10})
        v = lambda t: view(t=t, treasury=poor, units=[unit(9)])          # noqa: E731
        self.tick(v(0))
        self.tick(v(100))
        self.book.change(hold=True)
        self.tick(v(500))
        self.book.change(hold=False)
        self.tick(v(600))
        self.assertEqual(a.state, 'waiting')
        self.tick(v(619))
        self.assertEqual(a.state, 'waiting')
        self.assertEqual(b.state, 'waiting')            # all that time it waited on `after`
        self.tick(v(620))
        self.assertEqual((a.state, a.why), ('failed', 'not started in 120 s: short 6 timber'))

    def test_under_way_never_expires(self):
        o, = self.add(move([1], within=5))
        self.start(view(units=[unit(1)]))
        for t in range(1, 25):
            self.tick(view(t=t, units=[unit(1, x=10 + t)]))
        self.assertEqual(o.state, 'under way')

    def test_refusal_that_waits_expires_too(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen', 'within': 3})
        for t in range(0, 4):
            v = view(t=t, buildings=[house(2001)])
            for s in self.tick(v):
                self.book.answered(s, refused('can_queue', 'Citizen'), v)
        self.assertEqual(o.state, 'failed')
        self.assertTrue(o.why.startswith('not started in 3 s: none of these buildings can queue Citizen'), o.why)

    def test_blocked_tries_three_sites(self):
        self.ask.spots = [(20, 20), (24, 20), (28, 20), (32, 20)]
        o, = self.add({'verb': 'build', 'type': 'Farm', 'city': 'Washington', 'ids': [1]})
        tiles = []
        for t in range(5):
            v = view(t=t, units=[unit(1)])
            for s in self.tick(v):
                tiles.append((s.want.args['x'], s.want.args['y']))
                self.book.answered(s, no('build Farm: the site is blocked: a tree'), v)
        self.assertEqual(tiles, [(20, 20), (24, 20), (28, 20)])
        self.assertEqual((o.state, o.why), ('failed', 'site blocked (3 spots tried)'))

    def test_nothing_twice_fails(self):
        o, = self.add(move([1]))
        v = view(units=[unit(1)])
        line = 'the engine: nothing: none of the 1 took the order'
        for s in self.tick(v):
            self.book.answered(s, ok([1], line), v)
        self.assertEqual(o.state, 'waiting')
        for s in self.tick(v):
            self.book.answered(s, ok([1], line), v)
        self.assertEqual((o.state, o.why), ('failed', 'the game did nothing, reason not known'))

    def test_final_refusal_fails_at_once(self):
        o, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]})
        v = view(units=[unit(1)])
        for s in self.tick(v):
            self.book.answered(s, refused('city_limit'), v)
        self.assertEqual(o.state, 'failed')
        self.assertIn('city limit', o.why)

    def test_full_queue_and_unfinished_wait_unsent(self):
        self.ask.queue = {2001: [{'name': 'Citizen', 'ok': False, 'why': orderwords.WHY['full'], 'cost': {}}]}
        a, b = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'},
                        {'verb': 'train', 'ids': [2002], 'type': 'Citizen'})
        self.assertEqual(self.tick(view(buildings=[house(2001), house(2002, built=False)])), [])
        self.assertEqual(a.why, orderwords.WHY['full'])
        self.assertEqual(b.why, orderwords.WHY['building'])


class DoneTest(Base):
    def test_build_is_done_when_the_building_is_finished(self):
        o, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]})
        old = house(2000, 'Farm', 20, 21)
        self.start(view(units=[unit(1)], buildings=[old]))
        self.tick(view(t=1, units=[unit(1)], buildings=[old, house(2001, 'Farm', 21, 20, built=False)]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=9, units=[unit(1)], buildings=[old, house(2001, 'Farm', 21, 20)]))
        self.assertEqual(o.state, 'done')

    def test_train_is_done_when_the_last_unit_is_out(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen', 'count': 2})
        self.start(view(buildings=[house(2001)]))
        busy = [house(2001, queued=2)]
        self.tick(view(t=1, buildings=busy, events=[event('trained', 5, name='Citizen', b=2001),
                                                    event('trained', 6, name='Citizen', b=2009)]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=2, buildings=busy, events=[event('trained', 7, name='Citizen', b=2001)]))
        self.assertEqual(o.state, 'done')

    def test_train_counts_units_without_events(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        self.start(view(units=[unit(1)], buildings=[house(2001)]))
        self.tick(view(t=1, units=[unit(1), unit(2)], buildings=[house(2001)]))
        self.assertEqual(o.state, 'done')

    def test_one_unit_finishes_one_train_order(self):
        a, b = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'},
                        {'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        self.start(view(buildings=[house(2001)]))
        self.tick(view(t=1, buildings=[house(2001, queued=1)], events=[event('trained', 5, name='Citizen', b=2001)]))
        self.assertEqual((a.state, b.state), ('done', 'under way'))

    def test_research_is_done_when_the_tech_is_in(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Written Word'})
        self.start(view(buildings=[house(2001, 'Library')]))
        self.tick(view(t=1, buildings=[house(2001, 'Library', queued=1)]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=2, buildings=[house(2001, 'Library')], events=[event('tech', name='Written Word', b=1)]))
        self.assertEqual(o.state, 'done')

    def test_research_is_done_when_the_game_has_it(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Written Word'})
        self.start(view(buildings=[house(2001, 'Library')]))
        self.ask.techs['Written Word'] = 'done'
        self.tick(view(t=1, buildings=[house(2001, 'Library')]))
        self.assertEqual(o.state, 'done')

    def test_research_behind_another_is_not_done_early(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'The Art of War'})
        self.ask.techs['The Art of War'] = 'under way'
        busy = [house(2001, 'Library', queued=1)]
        self.start(view(buildings=busy, techs={'science': 0}))
        # the research ahead of it comes in: the queue is as long as before the order and a level rose
        self.tick(view(t=60, buildings=busy, techs={'science': 1}))
        self.assertEqual(o.state, 'under way')
        self.ask.techs['The Art of War'] = 'done'
        self.tick(view(t=90, buildings=[house(2001, 'Library')], techs={'science': 1, 'military': 1}))
        self.assertEqual(o.state, 'done')

    def test_research_behind_units_is_not_cancelled(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Classical Age'})
        self.ask.techs['Classical Age'] = 'under way'
        self.start(view(buildings=[house(2001, 'City Center', queued=2)]))
        for t in (10, 14, 30):
            self.tick(view(t=t, buildings=[house(2001, 'City Center', queued=2)]))
        self.assertEqual(o.state, 'under way')

    def test_move_is_done_when_most_are_near(self):
        for entry in (move([1, 2, 3]), {'verb': 'attack', 'ids': [1, 2, 3], 'x': 50, 'y': 50},
                      {'army': True, 'order': 'attack-to', 'ids': [1, 2, 3], 'x': 50, 'y': 50}):
            self.book = plan.Book({})
            o, = self.add(entry)
            self.start(view(units=[unit(i) for i in (1, 2, 3)]))
            self.tick(view(t=1, units=[unit(1, 50, 46), unit(2), unit(3)]))
            self.assertEqual(o.state, 'under way')
            self.tick(view(t=2, units=[unit(1, 50, 46), unit(2, 53, 53), unit(3)]))
            self.assertEqual(o.state, 'done')

    def test_attack_on_a_target_is_done_when_it_is_destroyed_or_taken(self):
        for kind in ('died', 'swapped'):
            self.book = plan.Book({})
            o, = self.add({'verb': 'attack', 'ids': [1], 'target': '2:2005'})
            enemy = [{'who': 2, 'id': 2005, 'type': 'Fort', 'x': 40, 'y': 40, 'military': False}]
            self.start(view(units=[unit(1, 39, 39)], enemies=enemy))
            # next to the target and hammering it: not stopped short, however long it takes
            self.tick(view(t=100, units=[unit(1, 39, 39)], enemies=enemy))
            self.assertEqual(o.state, 'under way')
            self.tick(view(t=101, units=[unit(1, 39, 39)], events=[event(kind, 2005, who=1)]))
            self.assertEqual(o.state, 'done')

    def test_garrison_is_done_when_the_units_are_inside(self):
        o, = self.add({'verb': 'garrison', 'ids': [1, 2], 'target': 2001})
        self.start(view(units=[unit(1), unit(2)], buildings=[house(2001, 'Fort')]))
        self.tick(view(t=1, units=[unit(1, 30, 30, inside=True), unit(2, 29, 30)], buildings=[house(2001, 'Fort')]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=2, units=[unit(1, 30, 30, inside=True), unit(2, 30, 30, inside=True)],
                       buildings=[house(2001, 'Fort')]))
        self.assertEqual(o.state, 'done')

    def test_other_verbs_are_done_when_they_took_effect(self):
        o, = self.add({'verb': 'stance', 'ids': [1], 'stance': 'raid'})
        self.start(view(units=[unit(1)]))
        self.assertEqual(o.state, 'done')

    def test_builders_dead_fails(self):
        o, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]})
        self.start(view(units=[unit(1)]))
        self.tick(view(t=1, buildings=[house(2001, 'Farm', 20, 20, built=False)]))
        self.assertEqual((o.state, o.why), ('failed', 'the builders died'))

    def test_lost_site_fails(self):
        o, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]})
        self.start(view(units=[unit(1)]))
        self.tick(view(t=1, units=[unit(1)], buildings=[house(2001, 'Farm', 20, 20, built=False)]))
        self.tick(view(t=2, units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'the building was lost'))

    def test_cancelled_research_fails(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Written Word'})
        v = lambda t: view(t=t, buildings=[house(2001, 'Library')])          # noqa: E731
        self.start(v(0))
        self.ask.techs['Written Word'] = 'under way'
        self.tick(v(10))
        self.ask.techs['Written Word'] = None           # not read: no verdict
        self.tick(v(11))
        self.ask.techs['Written Word'] = 'open'
        self.tick(v(12))
        self.assertEqual(o.state, 'under way')
        self.tick(v(13))
        self.assertEqual((o.state, o.why), ('failed', 'the research was cancelled'))

    def test_research_never_taken_up_fails_3s_after_it_was_sent(self):
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Written Word'})
        self.ask.techs['Written Word'] = 'open'
        v = lambda t: view(t=t, buildings=[house(2001, 'Library')])          # noqa: E731
        self.start(v(0))
        self.tick(v(2))
        self.assertEqual(o.state, 'under way')
        self.tick(v(3))
        self.assertEqual(o.state, 'failed')

    def test_build_that_never_appears_fails_when_the_builders_stand_idle(self):
        o, = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]})
        self.start(view(units=[unit(1)]))
        self.tick(view(t=1, units=[unit(1)]))
        self.tick(view(t=20, units=[unit(1, idle=False)]))       # walking there: the clock starts again
        self.tick(view(t=40, units=[unit(1)]))
        self.tick(view(t=69, units=[unit(1)]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=70, units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'nothing was built at (20, 20)'))

    def test_stopped_short(self):
        o, = self.add(move([1]))
        self.start(view(units=[unit(1)]))
        self.tick(view(t=5, units=[unit(1, 30, 31)]))
        self.tick(view(t=34, units=[unit(1, 30, 31)]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=35, units=[unit(1, 30, 31)]))
        self.assertEqual((o.state, o.why), ('failed', 'stopped short at (30, 31)'))

    CITY = {'who': 2, 'id': 2050, 'type': 'Small City', 'type_index': 400, 'x': 60, 'y': 60, 'military': False}

    def gun(self, oid, x, target=(2, 2050)):
        return unit(oid, x, 60, type='Catapult', idle=False, job='attack', target=target)

    def test_firing_from_a_distance_is_not_stopped_short(self):
        o, = self.add({'verb': 'attack', 'ids': [1, 2], 'target': '2:2050'})
        self.start(view(units=[self.gun(1, 20), self.gun(2, 20)], enemies=[self.CITY]))
        for t in range(1, 200):                             # 10 tiles off from 0:30 on, one of them firing
            x = min(20 + t, 50)
            other = unit(2, x, 60, type='Catapult') if t > 60 else self.gun(2, x)
            self.tick(view(t=t, units=[self.gun(1, x), other], enemies=[self.CITY]))
        self.assertEqual(o.state, 'under way')
        for t in range(200, 230):                           # none fires any more
            self.assertEqual(o.state, 'under way')
            self.tick(view(t=t, units=[unit(i, 50, 60, type='Catapult') for i in (1, 2)], enemies=[self.CITY]))
        self.assertEqual((o.state, o.why), ('failed', 'stopped short at (50, 60)'))

    def test_a_fight_on_the_way_is_not_stopped_short(self):
        for entry in ({'army': True, 'order': 'attack-to', 'ids': [1, 2], 'x': 90, 'y': 60},
                      {'verb': 'attack', 'ids': [1, 2], 'x': 90, 'y': 60}):
            self.book = plan.Book({})
            o, = self.add(entry)
            self.start(view(units=[self.gun(1, 20, None), self.gun(2, 20, None)]))
            for t in range(1, 100):
                self.tick(view(t=t, units=[self.gun(1, 40), self.gun(2, 40)], enemies=[self.CITY]))
            self.assertEqual(o.state, 'under way')
            # on again: 'attack' without a target is the way itself, and it leads nowhere
            for t in range(100, 130):
                self.tick(view(t=t, units=[self.gun(1, 40, None), self.gun(2, 40, None)]))
            self.assertEqual((o.state, o.why), ('failed', 'stopped short at (40, 60)'))

    def test_those_who_fight_where_they_were_sent_have_arrived(self):
        o, = self.add({'army': True, 'order': 'attack-to', 'ids': [1, 2], 'x': 60, 'y': 60})
        self.start(view(units=[self.gun(1, 20), self.gun(2, 20)]))
        self.tick(view(t=1, units=[self.gun(1, 57), self.gun(2, 58)]))
        self.assertEqual(o.state, 'done')

    def test_an_attack_on_a_target_out_of_sight_ends_once_all_stand_idle(self):
        bowmen = {'who': 2, 'id': 7, 'type': 'Bowmen', 'type_index': 61, 'x': 40, 'y': 40, 'military': True}
        for x in (39, 20):                                  # beside the tile it was last seen at, and far from it
            self.book = plan.Book({})
            o, = self.add({'verb': 'attack', 'ids': [1, 2], 'target': '2:7'})
            near = lambda t, idle, seen=(): view(t=t, units=[unit(1, x, 40), unit(2, x, 41, idle=idle)],  # noqa: E731
                                                 enemies=seen)
            self.start(near(0, True, [bowmen]))
            self.tick(near(5, True, [bowmen]))
            self.tick(near(10, True))
            self.tick(near(20, False))                      # one still looks for it
            self.tick(near(25, True))
            self.tick(near(54, True))
            self.assertEqual(o.state, 'under way')
            self.tick(near(55, True))
            self.assertEqual((o.state, o.why), ('failed', 'the target is out of sight'))
            self.assertEqual(self.book.holds(55)[0], set())

    def test_an_attack_on_a_target_never_seen_ends_too(self):
        o, = self.add({'verb': 'attack', 'ids': [1], 'target': '2:7'})
        self.start(view(units=[unit(1)]))
        self.tick(view(t=1, units=[unit(1)]))
        self.tick(view(t=31, units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'the target is out of sight'))

    def test_a_site_left_alone_does_not_keep_its_builders(self):
        site = house(2001, 'Farm', 20, 20, built=False)
        at = lambda t, *units: view(t=t, units=units, buildings=[site])      # noqa: E731
        busy = unit(1, idle=False, job='build', builds=(1, 2001))
        for entry in ({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]},
                      {'verb': 'build', 'target': 2001, 'ids': [1]}):
            self.book = plan.Book({})
            o, = self.add(entry)
            self.start(at(0, unit(1)) if 'target' in entry else view(units=[unit(1)]))
            for t in range(1, 60):
                self.tick(at(t, busy))
            for t in range(60, 100):                        # idle, but another Citizen builds it
                self.tick(at(t, unit(1), unit(2, idle=False, builds=(1, 2001))))
            for t in range(100, 130):
                self.tick(at(t, unit(1)))
            self.assertEqual(o.state, 'under way')
            self.tick(at(130, unit(1)))
            self.assertEqual((o.state, o.why), ('failed', 'left unfinished'))
            self.assertEqual(self.book.holds(130)[0], set())


PYRAMIDS = 0x20E


def site(oid=2031, built=False, x=20, y=20):
    return dict(house(oid, 'Pyramids', x, y, built=built), type_index=PYRAMIDS)


def wonder_view(t=0.0, done=None, **kw):
    """A view in which `done` (a player) has finished the Pyramids."""
    v = view(t=t, **kw)
    v.nations = {1: 'Romans', 2: 'Greeks'}
    if done:
        v.built_wonders = {PYRAMIDS: done}
    return v


def builder(oid, x=20, y=20, at=2031, **more):
    return unit(oid, x, y, idle=False, builds=(1, at), **more)


def join(**more):
    return dict({'verb': 'build', 'target': 2031}, **more)


class SiteTest(Base):
    """Citizens to a site already there, and cancelling one."""
    def setUp(self):
        super().setUp()
        self.ask.types['Pyramids'] = PYRAMIDS
        self.ask.prices['Pyramids'] = {'food': 100}

    def wonder(self, **more):
        o, = self.add(dict({'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20, 'ids': [1]}, **more))
        self.start(view(units=[unit(1)]))
        self.tick(view(t=1, units=[builder(1)], buildings=[site()]))
        return o

    def test_count_more_citizens(self):
        self.add(move([5]))
        self.start(view(units=[unit(5)]))
        self.book.direct([6], 0.0)
        o, = self.add(join(count=3))
        units = [unit(1, 60, 60), unit(2, 24, 20), builder(3, 21, 20), unit(4, 22, 20, idle=False),
                 unit(5, 20, 21), unit(6, 20, 22), unit(7, 40, 20, idle=False)]
        sends = self.start(view(units=units, buildings=[site()]))
        self.assertEqual(sends[0].want.args['ids'], [2, 1, 4])       # idle first, then the nearest
        self.assertEqual((sends[0].want.cost, o.text), ({}, '3 Citizens to #2031'))

    def test_joined_site_done_when_finished(self):
        o, = self.add(join(ids=[2, 3]))
        self.assertEqual(o.text, '2 Citizens to #2031')
        self.start(view(units=[unit(2)], buildings=[site()]))
        self.tick(view(t=1, units=[builder(2)], buildings=[site()]))
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=2, units=[builder(2)], buildings=[site(built=True)]))
        self.assertEqual(o.state, 'done')

    def test_join_of_a_finished_or_missing_building_fails(self):
        a, b = self.add(join(), {'verb': 'build', 'target': 2099})
        self.assertEqual(self.tick(view(units=[unit(1)], buildings=[site(built=True)])), [])
        self.assertEqual((a.why, b.why), ('#2031 is already finished; use repair', '#2099 is gone'))

    def test_join_takes_no_type_or_tile(self):
        refused_ = self.book.change(orders=[join(type='Farm'), join(x=1, y=1), join(city='0')])
        self.assertEqual(len(refused_), 3)
        self.assertIn('not both', refused_[0])

    def test_builders_of_both_orders_count(self):
        first = self.wonder()
        second, = self.add(join(count=1))
        self.start(view(t=2, units=[builder(1), unit(2)], buildings=[site()]))
        self.tick(view(t=3, units=[builder(2)], buildings=[site()]))          # the first builder died
        self.assertEqual((first.state, second.state), ('under way', 'under way'))
        self.tick(view(t=4, buildings=[site()]))                              # and the last one
        self.assertEqual((first.why, second.why), ('the builders died', 'the builders died; took #2 (idle)'))

    def test_undo_cancels_an_unfinished_site(self):
        o = self.wonder()
        self.book.change(drop=[o.number], undo=True)
        v = view(t=2, units=[builder(1)], buildings=[site()])
        v.wonders = [{'who': 1, 'name': 'Pyramids', 'type_index': PYRAMIDS, 'id': 2031, 'percent': 40}]
        sends = self.tick(v)
        self.assertEqual([(s.want.args['verb'], s.want.args['ids'], s.undo) for s in sends],
                         [('halt', [1], True), ('disband', [2031], True)])
        self.assertTrue(sends[1].want.args['unfinished'])     # never a raze
        for s in sends:
            self.book.answered(s, ok(s.want.args['ids'], 'the engine: #2031 removed'), v)
        self.assertEqual(self.book.take_notes(),
                         ['order 1 dropped: Pyramids #2031 cancelled at 40%, the 60% not built is paid back'])
        self.assertEqual(self.book.take_notes(), [])

    def test_undo_tells_a_site_it_could_not_cancel(self):
        o = self.wonder()
        self.book.change(drop=[o.number], undo=True)
        v = view(t=2, units=[builder(1)], buildings=[site()])
        for s in self.tick(v):
            self.book.answered(s, no('refused: the game would not disband this'), v)
        self.assertEqual(self.book.take_notes(), ['order 1 dropped: Pyramids #2031 was not cancelled: the game '
                                                  'would not disband this'])

    def test_undo_finds_a_site_that_appeared_since_the_last_tick_or_only_halts(self):
        for buildings, verbs in (([site()], ['halt', 'disband']), ([], ['halt'])):
            self.book = plan.Book({})
            o, = self.add({'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20, 'ids': [1]})
            self.start(view(units=[unit(1)]))
            self.book.change(drop=[o.number], undo=True)
            sends = self.tick(view(t=1, units=[builder(1)], buildings=buildings))
            self.assertEqual([s.want.args['verb'] for s in sends], verbs)

    def test_undo_leaves_a_finished_building(self):
        o = self.wonder()
        self.book.change(drop=[o.number], undo=True)
        sends = self.tick(view(t=2, units=[unit(1)], buildings=[site(built=True)]))
        self.assertEqual([s.want.args['verb'] for s in sends], ['halt'])

    def test_lost_race_names_the_winner(self):
        o = self.wonder()
        self.assertEqual(self.tick(wonder_view(t=2, done=2, units=[unit(1)])), [])
        self.assertEqual((o.state, o.why), ('failed', 'the Greeks finished Pyramids first; its price came back'))
        self.assertEqual(self.tick(wonder_view(t=3, done=2, units=[unit(1)])), [])       # not sent again

    def test_a_race_lost_before_the_site_appeared(self):
        o, = self.add({'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20, 'ids': [1]})
        self.start(view(units=[unit(1)]))
        v = wonder_view(t=1, done=3, units=[unit(1)])
        self.tick(v)
        self.assertEqual(o.why, 'another nation finished Pyramids first')              # nothing was placed

    def test_your_other_site_of_it_finished(self):
        o = self.wonder()
        self.tick(wonder_view(t=2, done=1, units=[unit(1)], buildings=[site(2050, built=True, x=60)]))
        self.assertEqual(o.why, 'you finished Pyramids elsewhere; its price came back')

    def test_a_joined_race_is_lost_too(self):
        o, = self.add(join(count=1))
        self.start(view(units=[unit(2)], buildings=[site()]))
        self.tick(wonder_view(t=1, done=2, units=[unit(2)]))
        self.assertEqual(o.why, 'the Greeks finished Pyramids first; its price came back; took #2 (idle)')

    def test_waiting_wonder_completed_by_another_fails(self):
        a, b, c = self.add(move([1]), {'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20},
                           {'verb': 'build', 'type': 'Pyramids', 'x': 30, 'y': 30, 'after': 1})
        v = wonder_view(done=2, units=[unit(1), unit(2)])
        self.assertEqual([s.owner for s in self.tick(v)], [1])
        for o in (b, c):
            self.assertEqual((o.state, o.why), ('failed', 'the Greeks finished Pyramids first'))

    def test_an_order_for_a_wonder_you_have_fails(self):
        o, = self.add({'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20})
        self.assertEqual(self.tick(wonder_view(done=1, units=[unit(1)])), [])
        self.assertEqual(o.why, 'you already have Pyramids')

    def test_destroyed_wonder_is_a_lost_building(self):
        o = self.wonder()
        self.tick(wonder_view(t=2, units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'the building was lost'))

    def test_a_site_whose_number_went_to_another_is_gone(self):
        o, = self.add(join(after=None, ids=[1]))
        self.book.hold()
        self.tick(view(units=[unit(1)], buildings=[site()]))
        self.book.change(hold=False)
        other = dict(site(), type='Farm', type_index=1)
        self.assertEqual(self.tick(view(units=[unit(1)], buildings=[other])), [])
        self.assertEqual((o.state, o.why), ('failed', '#2031 is gone'))

    def test_a_waiting_join_whose_site_finished_says_so(self):
        o, = self.add(join(ids=[1]))
        self.book.hold()
        self.tick(view(units=[unit(1)], buildings=[site()]))
        self.book.change(hold=False)
        v = view(units=[unit(1)], buildings=[site(built=True)])
        v.built_wonders = {PYRAMIDS: 1}
        self.assertEqual(self.tick(v), [])
        self.assertEqual(o.why, '#2031 is already finished; use repair')


class WordingAndUndoTest(Base):
    def setUp(self):
        super().setUp()
        self.ask.types['Pyramids'] = PYRAMIDS
        self.ask.prices['Pyramids'] = {'food': 100}

    wonder = SiteTest.wonder

    def test_an_unread_winner_is_not_called_another_nation(self):
        o = self.wonder()
        v = wonder_view(t=2, units=[unit(1)])
        v.built_wonders = {PYRAMIDS: None}
        self.tick(v)
        self.assertEqual(o.why, 'Pyramids was finished first; its price came back')
        self.book = plan.Book({})
        o, = self.add({'verb': 'build', 'type': 'Pyramids', 'x': 20, 'y': 20})
        self.tick(v)
        self.assertEqual(o.why, 'Pyramids was finished first')

    def again(self):
        self.book = plan.Book({})
        return self.wonder()

    def test_a_join_that_waits_names_the_race(self):
        a, b = self.add(move([5]), join(after=1))
        self.start(view(units=[unit(5), unit(2)], buildings=[site()]))        # b waits, its site in view
        self.assertEqual(b.why, 'after order 1')
        self.tick(wonder_view(t=60, done=2, units=[unit(5, 50, 50), unit(2)]))
        self.assertEqual((b.state, b.why), ('failed', 'the Greeks finished Pyramids first'))

    def test_a_join_that_found_no_citizen_names_the_race(self):
        self.book.hold()
        o, = self.add(join())
        self.tick(view(buildings=[site()]))             # held: still seen
        self.book.change(hold=False)
        self.tick(wonder_view(t=1, done=2))
        self.assertEqual(o.why, 'the Greeks finished Pyramids first')

    def test_undo_on_joined_citizens_only_halts(self):
        o, = self.add(join(count=1))
        self.start(view(units=[unit(2)], buildings=[site()]))
        self.book.change(drop=[o.number], undo=True)
        sends = self.tick(view(t=1, units=[builder(2)], buildings=[site()]))
        self.assertEqual([s.want.args['verb'] for s in sends], ['halt'])

    def test_undo_on_a_join_on_its_way_only_halts(self):
        o, = self.add(join(count=1))
        v = view(units=[unit(2)], buildings=[site()])
        send, = self.tick(v)
        self.book.change(drop=[o.number], undo=True)
        self.book.answered(send, ok([2]), v)
        self.assertEqual([s.want.args['verb'] for s in self.tick(v)], ['halt'])

    def test_undo_leaves_what_else_has_the_id_by_then(self):
        other = dict(site(), type='Farm', type_index=7)
        for now in (other, site(x=60, y=60)):
            o = self.again()
            self.book.change(hold=True)
            self.book.change(drop=[o.number], undo=True)
            self.assertEqual(self.tick(view(t=2, units=[builder(1)], buildings=[now])), [])
            self.book.change(hold=False)
            sends = self.tick(view(t=3, units=[builder(1)], buildings=[now]))
            self.assertEqual([s.want.args['verb'] for s in sends], ['halt'])


ALLY = (2, 2040)


def ally(t=0.0, state=False, units=(), **kw):
    """A view with the ally's site #2040: state False unfinished, True finished, None gone, 'unseen' not known."""
    v = wonder_view(t=t, units=units, **kw)
    if state != 'unseen':
        v.ally_sites = {ALLY: None if state is None else {'type': 'Fort', 'type_index': 9, 'x': 40, 'y': 40,
                                                          'built': state}}
    return v


def helper(oid=1):
    return unit(oid, 39, 40, idle=False, builds=ALLY)


class AllySiteTest(Base):
    """Citizens to an ally's site: followed until it is finished."""
    def joined(self, **more):
        o, = self.add(dict({'verb': 'build', 'target': '2:2040'}, **more))
        self.assertEqual(self.book.sites(), [ALLY])
        sends = self.start(ally(units=[unit(1, 39, 39), unit(2, 90, 90)]))
        return o, sends

    def test_done_when_finished_and_the_nearest_go(self):
        o, sends = self.joined()
        self.assertEqual((sends[0].want.args['ids'], o.state), ([1], 'under way'))
        self.assertIn(1, self.book._taken(1.0))              # a rule may not pull them off
        self.tick(ally(t=1, units=[helper()]))
        self.assertEqual(o.state, 'under way')
        self.tick(ally(t=2, state=True, units=[helper()]))
        self.assertEqual((o.state, self.book.sites()), ('done', []))

    def test_failed_when_gone(self):
        o, _ = self.joined()
        self.tick(ally(t=1, state=None, units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'the building was lost; took #1 (idle)'))

    def test_a_site_not_seen_is_no_fact_until_nobody_builds_it(self):
        o, _ = self.joined()
        self.tick(ally(t=1, state='unseen', units=[helper()]))
        self.tick(ally(t=40, state='unseen', units=[helper()]))
        self.assertEqual(o.state, 'under way')
        self.tick(ally(t=41, state='unseen', units=[unit(1)]))
        self.tick(ally(t=70, state='unseen', units=[unit(1)]))
        self.assertEqual(o.state, 'under way')
        self.tick(ally(t=71, state='unseen', units=[unit(1)]))
        self.assertEqual((o.state, o.why), ('failed', 'no Citizen builds #2040 any more, and it is not seen; took #1 (idle)'))

    def test_builders_dead_and_undo(self):
        o, _ = self.joined()
        self.tick(ally(t=1))
        self.assertEqual(o.why, 'the builders died; took #1 (idle)')
        self.book = plan.Book({})
        o, _ = self.joined()
        self.book.change(drop=[o.number], undo=True)
        self.assertEqual([s.want.args['verb'] for s in self.tick(ally(t=1, units=[helper()]))], ['halt'])

    def test_finished_or_gone_before_the_send(self):
        for state, why in ((True, '#2040 is already finished; use repair'), (None, '#2040 is gone')):
            self.book = plan.Book({})
            o, = self.add({'verb': 'build', 'target': '2:2040'})
            self.assertEqual(self.tick(ally(state=state, units=[unit(1)])), [])
            self.assertEqual(o.why, why)

    def test_an_unread_alliance_is_tried_again(self):
        o, = self.add({'verb': 'build', 'target': '2:2040'})
        v = ally(units=[unit(1)])
        send, = self.tick(v)
        self.book.answered(send, no('build: whether player 2 is your ally ' + orderwords.UNREAD), v)
        self.assertEqual(o.state, 'waiting')
        self.assertEqual(len(self.tick(v)), 1)

    def test_an_unread_winner_is_no_fact_and_the_owner_winning_is_done(self):
        for winner, state in ((None, 'under way'), (2, 'done'), (3, 'failed')):
            self.book = plan.Book({})
            o, _ = self.joined()
            v = ally(t=1, state='unseen', units=[helper()])
            v.built_wonders = {o.track.index: winner}
            self.tick(v)
            self.assertEqual(o.state, state, winner)


class LostBuildingAtTheSendTest(Base):
    def test_a_building_refused_at_every_send_ends_by_within(self):
        o, = self.add({'verb': 'train', 'type': 'Citizen', 'within': 3})
        sent = 0
        for t in range(10):
            v = view(t=t, buildings=[house(2001, 'City Center')])
            for s in self.tick(v):
                sent += 1
                self.book.answered(s, no('refused: ' + orderwords.REFUSED['no_valid']), v)
        self.assertEqual((o.state, sent), ('failed', 4))
        self.assertTrue(o.why.startswith('not started in 3 s: '), o.why)


class SharingTest(Base):
    def rule(self, saves, cost, name='r'):
        def fn(v, ask, settings, memo):
            return Said(wants=[Want({'verb': 'train', 'ids': [2001], 'type': name}, dict(cost), name)], saves=saves)
        return fn

    def test_claims_in_line_order(self):
        a, b = self.add({'verb': 'train', 'ids': [2001], 'type': 'Hoplite'},
                        {'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        v = view(treasury={'food': 55}, buildings=[house(2001)])
        self.assertEqual(self.tick(v), [])
        self.assertEqual(a.why, 'short 5 food')
        self.assertEqual(b.why, 'short 40 food')            # what order 1 claimed is not there for order 2
        self.assertEqual(self.book.claims, [('Hoplite (order 1)', {'food': 60}),
                                            ('Citizen (order 2)', {'food': 40})])
        self.book.change(first=[2])
        self.assertEqual([s.owner for s in self.tick(v)], [2])

    def test_population_wait_claims_nothing(self):
        self.add({'verb': 'train', 'ids': [2001], 'type': 'Hoplite'},
                 {'verb': 'research', 'ids': [2002], 'type': 'Written Word'})
        v = view(treasury={'food': 100}, pop=50, pop_cap=50, buildings=[house(2001), house(2002, 'Library')])
        self.assertEqual([s.owner for s in self.tick(v)], [2])
        self.assertEqual(self.book.orders[0].why, 'population limit (50 of 50)')
        self.assertEqual(self.book.claims, [])

    def test_saving_rule_claims_others_do_not(self):
        for saves, sent in ((True, []), (False, ['cheap'])):
            self.book = plan.Book({'dear': self.rule(saves, {'food': 100}, 'dear'),
                                   'cheap': self.rule(False, {'food': 50}, 'cheap')})
            self.book.change(rules=[{'rule': 'dear'}, {'rule': 'cheap'}])
            self.assertEqual([s.owner for s in self.tick(view(treasury={'food': 90}))], sent)
            self.assertEqual(self.book.claims, [('dear (rule dear)', {'food': 100})] if saves else [])

    def test_budget_binds_rules_not_list(self):
        self.book = plan.Book({'r': self.rule(False, {'food': 40})})
        self.book.change(rules=[{'rule': 'budget', 'keep': {'food': 80}}, {'rule': 'r'}])
        self.assertEqual(self.tick(view(treasury={'food': 100}, buildings=[house(2001)])), [])
        self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        sends = self.tick(view(treasury={'food': 100}, buildings=[house(2001)]))
        self.assertEqual([s.owner for s in sends], [1])

    def test_expired_order_frees_claim(self):
        self.book = plan.Book({'r': self.rule(False, {'food': 40})})
        self.book.change(rules=[{'rule': 'r'}], orders=[{'verb': 'train', 'ids': [2001], 'type': 'Hoplite',
                                                         'within': 10}])
        v = lambda t: view(t=t, treasury={'food': 50}, buildings=[house(2001)])          # noqa: E731
        self.assertEqual(self.tick(v(0)), [])
        self.assertEqual([s.owner for s in self.tick(v(10))], ['r'])
        self.assertEqual(self.book.orders[0].state, 'failed')
        self.assertEqual(self.book.claims, [])

    def test_build_without_ids_takes_idle_citizens(self):
        self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20})
        units = [unit(1, 90, 90), unit(2, 21, 20), unit(3, 25, 20), unit(4, 20, 20, idle=False)]
        self.assertEqual(self.tick(view(units=units))[0].want.args['ids'], [2, 3])

    def test_build_with_no_idle_takes_gatherers_of_the_plentiful(self):
        self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20})
        units = [unit(1, 21, 20, idle=False, gathers='food'), unit(2, 40, 20, idle=False, gathers='timber'),
                 unit(3, 30, 20, idle=False, gathers='timber')]
        sends = self.tick(view(units=units, treasury={'food': 100, 'timber': 400}))
        self.assertEqual(sends[0].want.args['ids'], [3, 2])


class TakingTest(Base):
    def test_direct_order_replaces(self):
        o, = self.add(move([1, 2]))
        v = view(units=[unit(1), unit(2)])
        self.start(v)
        self.book.direct([1, 2], 1.0)
        self.assertEqual((o.state, o.why), ('failed', 'replaced by a direct order'))
        self.assertEqual(self.tick(v), [])

    def test_later_order_replaces(self):
        a, = self.add(move([1]))
        v = view(units=[unit(1)])
        self.start(v)
        b, = self.add(move([1], x=80))
        self.start(v)
        self.assertEqual((a.state, a.why, b.state), ('failed', 'replaced by 2', 'under way'))

    def test_partly_taken_goes_on(self):
        o, = self.add(move([1, 2]))
        self.start(view(units=[unit(1), unit(2)]))
        self.book.direct([1], 1.0)
        self.assertEqual(o.state, 'under way')
        self.tick(view(t=2, units=[unit(1), unit(2, 50, 50)]))
        self.assertEqual(o.state, 'done')

    def test_rule_leaves_direct_units_30s(self):
        seen = []

        def fn(v, ask, settings, memo):
            seen.append([u['id'] for u in v.units if u.get('taken')])
            return Said(wants=[Want({'verb': 'gather', 'ids': [1, 2], 'x': 1, 'y': 1}, {}, 'gather')])

        self.book = plan.Book({'work': fn})
        self.book.change(rules=[{'rule': 'work'}])
        self.book.direct([1], 0.0)
        v = view(t=29, units=[unit(1), unit(2)])
        self.assertEqual(self.tick(v)[0].want.args['ids'], [2])
        self.assertEqual(self.tick(view(t=30, units=[unit(1), unit(2)]))[0].want.args['ids'], [1, 2])
        self.assertEqual(seen, [[1], []])

    def test_rule_leaves_units_of_a_list_order(self):
        fn = lambda v, a, s, m: Said(wants=[Want({'verb': 'gather', 'ids': [1]}, {}, 'gather')])      # noqa: E731
        self.book = plan.Book({'work': fn})
        self.add(move([1]))
        self.start(view(units=[unit(1)]))
        self.book.change(rules=[{'rule': 'work'}])
        self.assertEqual(self.tick(view(units=[unit(1)])), [])


class ChangeTest(Base):
    def test_bad_entry_good_ones_stay(self):
        self.book = plan.Book({'work': lambda *a: Said()})
        lines = self.book.change(rules=[{'rule': 'nope'}, {'rule': 'work'}],
                                 orders=[{'verb': 'move', 'idz': [1]}, move([1]), {'verb': 'dance'},
                                         {'verb': 'halt', 'ids': [1], 'after': 99}])
        self.assertEqual(len(lines), 4)
        self.assertIn('nope', lines[0])
        self.assertIn('idz', lines[1])
        self.assertIn('dance', lines[2])
        self.assertIn('99', lines[3])
        self.assertEqual(list(self.book.rules_on), ['work'])
        self.assertEqual([o.number for o in self.book.orders], [1])

    def test_same_rule_replaces_settings(self):
        self.book = plan.Book({'a': lambda *x: Said(), 'b': lambda *x: Said()})
        self.book.change(rules=[{'rule': 'a', 'n': 1}, {'rule': 'b'}])
        self.book.change(rules=[{'rule': 'a', 'n': 2}])
        self.assertEqual(list(self.book.rules_on.items()), [('a', {'n': 2}), ('b', {})])

    def test_drop_keeps_game(self):
        o, = self.add(move([1]))
        self.start(view(units=[unit(1)]))
        self.assertEqual(self.book.change(drop=[1]), [])
        self.assertEqual(o.state, 'dropped')
        self.assertEqual(self.tick(view(units=[unit(1)])), [])
        self.assertEqual(len(self.book.change(drop=[7, 'work'])), 2)

    def test_drop_undo_unqueues_and_halts(self):
        self.ask.types, self.ask.lines = {'Citizen': 50}, {2001: [7, 50, 50]}
        self.add(move([1]), {'verb': 'train', 'ids': [2001], 'type': 'Citizen', 'count': 3})
        self.start(view(units=[unit(1)], buildings=[house(2001, queued=1)]))
        self.tick(view(t=1, units=[unit(1, 12, 12)], buildings=[house(2001, queued=3)],
                       events=[event('trained', 5, type=50, name='Citizen', b=2001)]))
        self.book.change(drop=['orders'], undo=True)
        sends = self.tick(view(t=2, units=[unit(1, 12, 12)], buildings=[house(2001, queued=3)]))
        self.assertTrue(all(isinstance(s, Send) and s.undo for s in sends))
        self.assertEqual([s.want.args for s in sends], [
            {'verb': 'halt', 'ids': [1]},
            {'verb': 'unqueue', 'ids': [2001], 'slot': 2},
            {'verb': 'unqueue', 'ids': [2001], 'slot': 1}])
        self.assertEqual(self.tick(view(t=3)), [])

    HOPLITE, BOWMEN, SCIENCE = 60, 61, 600

    def queues(self, *entries, queue=(), events=(), at=(2000,)):
        """The slots an undo of the first of these orders takes out, as (building, slot), and what the report says.
        queue: {building: types} by then; events: (building, type) of what came out before."""
        self.setUp()
        self.ask.prices['Bowmen'] = self.ask.prices['Science 2'] = {'food': 1}
        self.ask.types = {'Hoplite': self.HOPLITE, 'Bowmen': self.BOWMEN, 'Science 2': self.SCIENCE}
        orders = self.add(*(dict(e, ids=list(at)) for e in entries))
        houses = [house(b) for b in at]
        self.start(view(buildings=houses))
        self.assertEqual({o.state for o in orders}, {'under way'})
        names = {i: n for n, i in self.ask.types.items()}
        self.tick(view(t=1, buildings=[dict(h, queued=5) for h in houses],
                       events=[event('trained', 10 + i, type=t, name=names[t], b=b) for i, (b, t) in enumerate(events)]))
        self.ask.lines = dict(queue)
        self.book.change(drop=[1], undo=True)
        sends = self.tick(view(t=2, buildings=[dict(h, queued=5) for h in houses]))
        self.assertTrue(all(s.undo and s.want.args['verb'] == 'unqueue' for s in sends))
        return [(s.want.args['ids'][0], s.want.args['slot']) for s in sends], self.book.take_notes()

    HOPLITES = {'verb': 'train', 'type': 'Hoplite', 'count': 3}
    BOWMEN_2 = {'verb': 'train', 'type': 'Bowmen', 'count': 2}

    def test_undo_takes_out_only_what_the_order_queued(self):
        h, b, s = self.HOPLITE, self.BOWMEN, self.SCIENCE
        self.assertEqual(self.queues(self.HOPLITES, self.BOWMEN_2, queue={2000: [h, h, h, b, b]}),
                         ([(2000, 2), (2000, 1), (2000, 0)], []))
        self.assertEqual(self.queues(self.HOPLITES, self.BOWMEN_2, queue={2000: [h, h, b, b]},
                                     events=[(2000, h)]), ([(2000, 1), (2000, 0)], []))
        # two of the four of its type are a later order's: the newest go
        self.assertEqual(self.queues(self.HOPLITES, self.HOPLITES, queue={2000: [h, h, b, h, h, h]},
                                     events=[(2000, h)]), ([(2000, 5), (2000, 4)], []))
        self.assertEqual(self.queues({'verb': 'research', 'type': 'Science 2'}, self.HOPLITES,
                                     queue={2000: [s, h, h, h]}), ([(2000, 0)], []))

    def test_undo_knows_which_building_trained_them(self):
        two = dict(self.HOPLITES, count=2)
        self.assertEqual(self.queues(two, queue={2000: [60, 60], 2001: []}, at=(2000, 2001),
                                     events=[(2001, 60), (2001, 60)]), ([(2000, 1), (2000, 0)], []))

    def test_undo_of_several_orders_in_one_queue(self):
        self.ask.types = {'Hoplite': 60, 'Bowmen': 61}
        self.ask.prices['Bowmen'] = {'food': 1}
        self.add(dict(self.HOPLITES, ids=[2000]), dict(self.BOWMEN_2, ids=[2000]))
        self.start(view(buildings=[house(2000)]))
        self.ask.lines = {2000: [60, 60, 60, 61, 61, 62]}
        self.book.change(drop=['orders'], undo=True)
        queue = list(self.ask.lines[2000])
        for s in self.tick(view(t=1, buildings=[house(2000, queued=6)])):
            del queue[s.want.args['slot']]                  # as the game does it, one after the other
        self.assertEqual(queue, [62])

    def test_undo_leaves_a_queue_it_cannot_tell_apart(self):
        why = 'undo of order 1: %s; nothing was taken out of Barracks #2000'
        for queue in ({}, {2000: None}):
            self.assertEqual(self.queues(self.HOPLITES, queue=queue), ([], [why % 'its queue could not be read']))
        self.assertEqual(self.queues(self.HOPLITES, self.BOWMEN_2, queue={2000: [60, 60, 61, 61]}),
                         ([], [why % '2 of 3 Hoplite are in the queue']))

    def test_undo_of_what_has_no_type_index_leaves_the_queue(self):
        self.ask.lines = {2000: [60, 60, 60]}
        self.add(dict(self.HOPLITES, ids=[2000]))
        self.start(view(buildings=[house(2000)]))
        self.book.change(drop=[1], undo=True)
        self.assertEqual(self.tick(view(t=1, buildings=[house(2000, queued=3)])), [])
        self.assertEqual(self.book.take_notes(), ['undo of order 1: which entry Hoplite is could not be told; nothing was '
                                                  'taken out of Barracks #2000'])

    def test_undo_does_not_look_for_units_a_resync_counted(self):
        self.ask.types, self.ask.lines = {'Hoplite': 60}, {2000: [60, 60]}
        self.add(dict(self.HOPLITES, ids=[2000]))
        self.start(view(buildings=[house(2000)]))
        v = view(t=9, units=[unit(5, type='Hoplite', type_index=60)], buildings=[house(2000, queued=2)])
        self.assertEqual(self.book.resync(v, self.ask), [])
        self.book.change(drop=[1], undo=True)
        self.assertEqual([s.want.args['slot'] for s in self.tick(v)], [1, 0])

    def test_first_moves_to_front(self):
        self.add(move([1]), move([2]), move([3]))
        self.assertEqual(self.book.change(first=[3, 2]), [])
        self.assertEqual([o.number for o in self.book.orders], [3, 2, 1])

    def test_agent_cannot_undo_persons_hold(self):
        self.book.change(hold=True, by_person=True)
        self.assertEqual(len(self.book.change(hold=False)), 1)
        self.assertTrue(self.book.held and self.book.held_by_person)
        self.add(move([1]))
        self.assertEqual(self.tick(view(units=[unit(1)])), [])
        self.assertEqual(self.book.change(hold=False, by_person=True), [])
        self.assertFalse(self.book.held or self.book.held_by_person)
        self.assertEqual(len(self.tick(view(units=[unit(1)]))), 1)


class SitesTest(Base):
    def farm_in_town(self):
        return {'verb': 'build', 'type': 'Farm', 'city': 'Washington'}

    def test_two_builds_in_a_city_get_their_own_tiles(self):
        self.ask.spots = [(20, 20), (24, 20), (28, 20)]
        a, b = self.add(self.farm_in_town(), self.farm_in_town())
        units = [unit(i) for i in (1, 2, 3, 4)]
        sends = self.start(view(units=units))
        self.assertEqual([(s.want.args['x'], s.want.args['y']) for s in sends], [(20, 20), (24, 20)])
        c, = self.add(self.farm_in_town())          # and the ones under way are skipped on later ticks
        sends = self.tick(view(t=1, units=units + [unit(5)]))
        self.assertEqual((sends[0].want.args['x'], sends[0].want.args['y']), (28, 20))

    def test_one_building_finishes_one_build(self):
        entry = {'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20}
        a, b = self.add(dict(entry, ids=[1]), dict(entry, ids=[2]))
        units = [unit(1, idle=False), unit(2, idle=False)]
        self.start(view(units=units))
        farm = [house(2001, 'Farm', 20, 20)]
        self.tick(view(t=1, units=units, buildings=farm))
        self.tick(view(t=2, units=units, buildings=farm))
        self.assertEqual((a.state, b.state), ('done', 'under way'))

    def test_a_rules_build_tile_is_skipped(self):
        def fn(v, ask, settings, memo):
            spot = ask.site('Farm', 0)
            args = {'verb': 'build', 'type': 'Farm', 'x': spot[0], 'y': spot[1], 'ids': [settings['id']]}
            return Said(wants=[Want(args, {}, 'farm')])

        self.ask.spots = [(20 + 4 * i, 20) for i in range(6)]
        self.book = plan.Book({'one': fn, 'two': fn})
        self.book.change(rules=[{'rule': 'one', 'id': 8}, {'rule': 'two', 'id': 9}])
        tiles = lambda sends: [s.want.args['x'] for s in sends]            # noqa: E731
        self.assertEqual(tiles(self.tick(view(units=[unit(8), unit(9)]))), [20, 24])
        self.add(dict(self.farm_in_town(), ids=[1]))
        self.assertEqual(tiles(self.tick(view(t=1, units=[unit(1), unit(8), unit(9)])))[0], 28)


class InFlightTest(Base):
    def test_direct_order_between_send_and_reply(self):
        a, b = self.add(move([1, 2]), move([3, 4]))
        v = view(units=[unit(i) for i in (1, 2, 3, 4)])
        sends = self.tick(v)
        self.book.direct([1, 2, 3], 0.0)
        for s in sends:
            self.book.answered(s, ok(s.want.args['ids']), v)
        self.assertEqual((a.state, a.why), ('failed', 'replaced by a direct order'))
        self.assertEqual(b.state, 'under way')
        self.book.change(drop=[2], undo=True)
        self.assertEqual(self.tick(v)[0].want.args, {'verb': 'halt', 'ids': [4]})

    def test_drop_with_undo_while_on_its_way(self):
        o, = self.add(move([1]))
        v = view(units=[unit(1)])
        send, = self.tick(v)
        self.book.change(drop=[1], undo=True)
        self.assertEqual(self.tick(v), [])
        self.book.answered(send, ok([1]), v)
        self.assertEqual(o.state, 'dropped')
        self.assertEqual([(s.undo, s.want.args) for s in self.tick(v)], [(True, {'verb': 'halt', 'ids': [1]})])

    def test_stale_refusal_does_not_expire_a_sendable_order(self):
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        v = lambda t, food: view(t=t, treasury={'food': food}, buildings=[house(2001)])          # noqa: E731
        send, = self.tick(v(0, 100))
        self.book.answered(send, refused('package_full'), v(0, 100))
        self.assertEqual(self.tick(v(1, 0)), [])
        self.assertEqual([s.owner for s in self.tick(v(121, 100))], [1])
        self.assertEqual(o.state, 'waiting')


class SentOrderTest(Base):
    """Of two orders on their way the one sent later has the units."""

    def answer(self, sends, v):
        for s in sends:
            self.book.answered(s, ok(s.want.args['ids']), v)

    def two_on_one_unit(self, first=None):
        self.add(move([1]), move([1], x=80), {'verb': 'halt', 'ids': [2], 'after': 2})
        if first:
            self.book.change(first=first)
        v = view(units=[unit(1), unit(2)])
        self.answer(self.tick(v), v)
        return {o.number: (o.state, o.why) for o in self.book.orders}, v

    def test_the_later_send_wins(self):
        states, v = self.two_on_one_unit()
        self.assertEqual((states[1], states[2]), (('failed', 'replaced by 2'), ('under way', '')))
        self.assertEqual(states[3][0], 'waiting')

    def test_the_later_send_wins_when_first_turned_them_round(self):
        states, v = self.two_on_one_unit(first=[2, 1])
        self.assertEqual((states[2], states[1]), (('failed', 'replaced by 1'), ('under way', '')))

    def test_three_orders_on_overlapping_units(self):
        a, b, c = self.add(move([1, 2]), move([2, 3], x=80), move([1], x=90))
        v = view(units=[unit(i) for i in (1, 2, 3)])
        self.answer(self.tick(v), v)
        self.assertEqual((a.state, a.why), ('failed', 'replaced by 3'))
        self.assertEqual((b.state, b.track.units), ('under way', {2, 3}))
        self.assertEqual((c.state, c.track.units), ('under way', {1}))

    def test_direct_order_takes_from_both_on_their_way(self):
        a, b = self.add(move([1, 2]), move([3, 4]))
        v = view(units=[unit(i) for i in (1, 2, 3, 4)])
        sends = self.tick(v)
        self.book.direct([2, 3], 0.0)
        self.answer(sends, v)
        self.assertEqual((a.track.units, b.track.units), ({1}, {4}))


class NumbersTest(Base):
    def test_bad_numbers_are_refused_by_line(self):
        train = {'verb': 'train', 'ids': [2001], 'type': 'Citizen'}
        bad = [dict(train, count='many'), dict(train, count=0), move([1], x='left'), move([1], y=[2]),
               {'verb': 'unqueue', 'ids': [2001], 'slot': 'last'}, {'verb': 'rotate', 'ids': [1], 'angle': 'n'},
               move([1], within='soon'), move([1], after='first'), dict(train, count=True)]
        lines = self.book.change(orders=[move([1])] + bad + [dict(train, count='3', after='1')])
        self.assertEqual(len(lines), len(bad))
        self.assertIn('count', lines[0])
        self.assertEqual([o.args.get('count') for o in self.book.orders], [None, 3])
        self.assertEqual(self.book.orders[1].after, 1)


class TypeTest(Base):
    def test_types_are_compared_by_index(self):
        self.ask.types = {'citizens': 5, 'farm': 7, 'thermo': 600}
        a, b, c = self.add({'verb': 'train', 'ids': [2001], 'type': 'citizens'},
                           {'verb': 'build', 'type': 'farm', 'x': 20, 'y': 20, 'ids': [1]},
                           {'verb': 'research', 'ids': [2002], 'type': 'thermo'})
        here = [house(2001), house(2002, 'Library')]
        self.start(view(units=[unit(1)], buildings=here))
        farm = dict(house(2003, 'Farm (Food)', 20, 20), type_index=7)
        self.tick(view(t=1, units=[unit(1)], buildings=here + [farm], events=[
            event('trained', 5, type=5, name='Citizen', b=2001),
            event('tech', type=600, name='Thermodynamics (Science 1, Written Word)', b=1)]))
        self.assertEqual([o.state for o in (a, b, c)], ['done'] * 3)

    def test_queue_refusals_match_by_index(self):
        self.ask.types = {'citizens': 5}
        self.ask.queue = {2001: [{'name': 'Citizen', 'type': 5, 'ok': False, 'why': orderwords.WHY['full']}]}
        o, = self.add({'verb': 'train', 'ids': [2001], 'type': 'citizens'})
        self.assertEqual(self.tick(view(buildings=[house(2001)])), [])
        self.assertEqual(o.why, orderwords.WHY['full'])


class ManyBuildingsTest(Base):
    """The game queues `count` in every building named."""

    def setUp(self):
        super().setUp()
        self.o, = self.add({'verb': 'train', 'ids': [2001, 2002], 'type': 'Citizen', 'count': 2})

    def town(self, queued=0, t=0.0, food=500, events=()):
        return view(t=t, treasury={'food': food}, events=events,
                    buildings=[house(2001, queued=queued), house(2002, queued=queued)])

    def out(self, b):
        return event('trained', 5, name='Citizen', b=b)

    def test_cost_is_for_every_building(self):
        self.assertEqual(self.tick(self.town(food=150)), [])
        self.assertEqual(self.o.why, 'short 10 food')

    def test_done_when_every_building_has_trained_its_count(self):
        self.start(self.town())
        self.tick(self.town(2, 1, events=[self.out(2001), self.out(2001), self.out(2002)]))
        self.assertEqual(self.o.state, 'under way')
        self.tick(self.town(1, 2, events=[self.out(2002)]))
        self.assertEqual(self.o.state, 'done')

    def test_undo_takes_back_what_each_building_still_has(self):
        self.ask.types, self.ask.lines = {'Citizen': 50}, {2001: [7, 50], 2002: [50, 50]}
        self.start(self.town())
        self.tick(self.town(2, 1, events=[dict(self.out(2001), type=50)]))
        self.book.change(drop=[1], undo=True)
        sends = self.tick(self.town(2, 2))
        self.assertEqual([(s.want.args['ids'], s.want.args['slot']) for s in sends],
                         [([2001], 1), ([2002], 1), ([2002], 0)])


class OfferTest(Base):
    def test_a_building_that_cannot_train_it_is_not_counted(self):
        for queue in ([], [{'name': 'Citizen', 'type': None, 'ok': False, 'why': orderwords.WHY['avail']}],
                      [{'name': 'Citizen', 'type': None, 'ok': False, 'why': orderwords.WHY['here']}]):
            self.setUp()
            self.ask.queue = {2002: queue}
            o, = self.add({'verb': 'train', 'ids': [2001, 2002], 'type': 'Citizen', 'count': 2})
            sends = self.start(view(buildings=[house(2001), house(2002, 'Fort')]))
            self.assertEqual((sends[0].want.cost, o.track.count), ({'food': 80}, 2), queue)

    def test_a_building_only_short_of_money_is_counted(self):
        self.ask.queue = {2002: [{'name': 'Citizen', 'type': None, 'ok': False, 'why': orderwords.WHY['pay']}]}
        o, = self.add({'verb': 'train', 'ids': [2001, 2002], 'type': 'Citizen'})
        self.start(view(buildings=[house(2001), house(2002)]))
        self.assertEqual(o.track.count, 2)


class TroubleTest(Base):
    def test_gone_ids_fail_the_order_only(self):
        a, b, c = self.add(move([7]), move([1, 7]), move([2]))
        sends = self.tick(view(units=[unit(1), unit(2)]))
        self.assertEqual((a.state, a.why), ('failed', '#7 is gone'))
        self.assertEqual([(s.owner, s.want.args['ids']) for s in sends], [(2, [1]), (3, [2])])

    def test_units_whose_events_were_lost_stay_counted_after_a_resync(self):
        self.ask.types['Hoplite'] = 60
        o, = self.add({'verb': 'train', 'type': 'Hoplite', 'count': 5, 'ids': [2000]})
        here = lambda t, n, queued, *new: view(          # noqa: E731
            t=t, units=[unit(i, type='Hoplite', type_index=60) for i in range(10, 10 + n)],
            buildings=[house(2000, queued=queued)], events=[event('trained', i, type=60, name='Hoplite', b=2000)
                                                           for i in new])
        self.start(here(0, 0, 0))
        self.tick(here(10, 1, 4, 10))
        self.assertEqual(self.book.resync(here(30, 3, 2), self.ask), [])         # two came unheard
        self.tick(here(40, 4, 1, 13))
        self.assertEqual(o.state, 'under way')
        self.tick(here(50, 5, 0, 14))
        self.assertEqual(o.state, 'done')

    def test_resync_marks_done_and_lost(self):
        a, b, c = self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'ids': [1]},
                           {'verb': 'research', 'ids': [2001], 'type': 'Written Word'},
                           {'verb': 'train', 'ids': [2002], 'type': 'Citizen'})
        self.start(view(units=[unit(1)], buildings=[house(2001, 'Library'), house(2002)]))
        changed = self.book.resync(view(t=50, units=[unit(1)],
                                        buildings=[house(2002, queued=1), house(2003, 'Farm', 20, 20)]))
        self.assertEqual(changed, ['order 1 was already done', 'order 2 failed: the building was lost'])
        self.assertEqual((a.state, b.state, c.state), ('done', 'failed', 'under way'))

    def test_rule_error_switches_it_off_only(self):
        def bad(*args):
            raise KeyError('boom')

        def good(v, ask, settings, memo):
            return Said(wants=[Want({'verb': 'gather', 'ids': [1]}, {}, 'g')], wake='look')

        self.book = plan.Book({'bad': bad, 'good': good})
        self.book.change(rules=[{'rule': 'bad'}, {'rule': 'good'}])
        self.assertEqual([s.owner for s in self.tick(view(units=[unit(1)]))], ['good'])
        self.assertEqual(list(self.book.rules_on), ['good'])
        wakes = self.book.take_wakes()
        self.assertEqual(len(wakes), 2)
        self.assertIn('rule bad switched off', wakes[0])
        self.assertEqual(wakes[1], 'look')
        self.assertEqual(self.book.take_wakes(), [])

    def test_rule_is_told_what_became_of_its_sends(self):
        got = []

        def fn(v, ask, settings, memo):
            got.append([(w.text, kind) for w, kind in memo.get('replies', [])])
            return Said(wants=[Want({'verb': 'gather', 'ids': [1]}, {}, 'g')])

        self.book = plan.Book({'work': fn})
        self.book.change(rules=[{'rule': 'work'}])
        v = view(units=[unit(1)])
        for s in self.tick(v):
            self.book.answered(s, ok([1], 'the engine: nothing: none of the 1 took the order'), v)
        self.tick(v)
        self.tick(v)
        self.assertEqual(got, [[], [('g', 'nothing')], []])


class FindBuildingTest(Base):
    """train and research without ids: a finished building that offers the thing."""

    def offers(self, name='Hoplite', ok=True, why=None, kind='unit'):
        return [{'name': name, 'type': None, 'kind': kind, 'ok': ok, 'why': why, 'cost': {}}]

    def rax(self, *ids, **more):
        for i in ids:
            self.ask.queue.setdefault(i, self.offers())
        return [house(i, **more) for i in ids]

    def train(self, **more):
        o, = self.add(dict({'verb': 'train', 'type': 'Hoplite'}, **more))
        return o

    def research(self, name='Written Word'):
        o, = self.add({'verb': 'research', 'type': name})
        return o

    def test_research_finds_its_building(self):
        self.ask.queue = {2001: self.offers(), 2002: self.offers('Written Word', kind='tech')}
        o = self.research()
        sends = self.start(view(buildings=[house(2001), house(2002, 'Library')]))
        self.assertEqual([s.want.args for s in sends], [{'verb': 'research', 'type': 'Written Word', 'ids': [2002]}])
        self.assertEqual((o.state, o.chosen, o.why), ('under way', True, ''))

    def test_shortest_queue_wins(self):
        self.train()
        buildings = self.rax(2003, 2002) + self.rax(2001, queued=1)
        self.assertEqual(self.tick(view(buildings=buildings))[0].want.args['ids'], [2002])     # lowest id on a tie
        self.setUp()
        self.ask.queue = {2001: self.offers(ok=False, why=orderwords.WHY['full'])}
        self.train()
        buildings = [house(2001), self.rax(2002, queued=4)[0]]
        self.assertEqual(self.tick(view(buildings=buildings))[0].want.args['ids'], [2002])

    def test_every_queue_full_waits(self):
        self.ask.queue = {2001: self.offers(ok=False, why=orderwords.WHY['full'])}
        o = self.train()
        self.assertEqual(self.tick(view(buildings=[house(2001)])), [])
        self.assertEqual((o.why, self.book.claims), (orderwords.WHY['full'], []))

    def test_unfinished_building_is_not_taken(self):
        self.train()
        buildings = self.rax(2001, built=False) + self.rax(2002, queued=3)
        self.assertEqual(self.tick(view(buildings=buildings))[0].want.args['ids'], [2002])

    def test_waits_for_a_building_that_offers_it(self):
        self.ask.queue = {2001: self.offers(ok=False, why=orderwords.WHY['avail'])}
        o = self.train(within=30)
        self.assertEqual(self.tick(view(treasury={}, buildings=[house(2001)])), [])
        self.assertEqual((o.state, o.why, self.book.claims), ('waiting', 'no building offers it yet', []))
        self.tick(view(t=20, buildings=[house(2001)]))
        sends = self.start(view(t=25, buildings=[house(2001)] + self.rax(2002)))
        self.assertEqual(sends[0].want.args['ids'], [2002])
        self.setUp()
        self.ask.queue = {2001: []}
        o = self.train(within=30)
        self.tick(view(buildings=[house(2001)]))
        self.tick(view(t=30, buildings=[house(2001)]))
        self.assertEqual((o.state, o.why), ('failed', 'not started in 30 s: no building offers it yet'))

    def test_short_of_money_claims_for_the_building_that_offers_it(self):
        self.ask.queue = {2001: self.offers(ok=False, why=orderwords.WHY['pay'])}
        o = self.train(count=2)
        self.assertEqual(self.tick(view(treasury={'food': 100}, buildings=[house(2001)])), [])
        self.assertEqual((o.why, self.book.claims), ('short 20 food', [('2 Hoplite (order 1)', {'food': 120})]))

    def test_population_limit_waits(self):
        o = self.train()
        self.assertEqual(self.tick(view(pop=50, buildings=self.rax(2001))), [])
        self.assertEqual(o.why, 'population limit (50 of 50)')

    def test_lost_building_moves_the_order_on(self):
        o = self.train(count=3, within=20)
        self.start(view(buildings=self.rax(2001)))
        self.tick(view(t=50, buildings=self.rax(2001, queued=2), events=[event('trained', 5, name='Hoplite', b=2001)]))
        sends = self.tick(view(t=60, buildings=[]))
        self.assertEqual(sends, [])
        lost = 'Barracks #2001 was lost, looking for another'
        self.assertEqual((o.state, o.chosen, o.why), ('waiting', False, lost))
        self.tick(view(t=79, buildings=[]))                     # the clock of `within` started anew
        self.assertEqual(o.state, 'waiting')
        sends = self.start(view(t=79.5, buildings=self.rax(2002)))
        self.assertEqual((sends[0].want.args['ids'], sends[0].want.args['count'], sends[0].want.cost),
                         ([2002], 2, {'food': 120}))
        self.assertEqual((o.state, o.why, o.track.count),
                         ('under way', 'Barracks #2001 was lost, now at Barracks #2002', 2))

    def test_lost_and_taken_over_in_one_tick_is_told_once(self):
        o = self.research()
        self.ask.queue = {i: self.offers('Written Word', kind='tech') for i in (2001, 2002)}
        report = planreport.Reporter()
        both = [house(2001, 'Library'), house(2002, 'Library')]
        v = view(buildings=both)
        self.start(v)
        report.text(1, v, self.book)
        v = view(t=5, buildings=both[1:])
        self.assertEqual(self.start(v)[0].want.args['ids'], [2002])
        self.assertIn('Library #2001 was lost', report.text(2, v, self.book))
        self.assertNotIn('was lost', report.text(3, view(t=9, buildings=both[1:]), self.book))

    def test_every_loss_is_told(self):
        o = self.train()
        report = planreport.Reporter()
        v = view(buildings=self.rax(2001))
        self.start(v)
        report.text(1, v, self.book)
        for n, (t, b) in enumerate(((5, 2002), (10, 2003)), 2):
            v = view(t=t, buildings=self.rax(b))
            self.start(v)
            self.assertIn('Barracks #%d was lost, now at Barracks #%d' % (b - 1, b), report.text(n, v, self.book))
        self.assertEqual(o.state, 'under way')

    def test_a_second_loss_while_waiting_is_told(self):
        self.train()
        report = planreport.Reporter()
        for n, b in enumerate((2001, 2002), 1):
            self.start(view(t=n * 10, buildings=self.rax(b)))
            v = view(t=n * 10 + 1)
            self.tick(v)
            self.assertIn('Barracks #%d was lost, looking' % b, report.text(n, v, self.book))

    def test_a_chosen_building_gone_at_the_send_is_looked_for_again(self):
        for text in ('building 2001: not there (dead, or no such id of yours)',
                     'not your unit: 2001 (it belongs to player 2)', orderwords.refusal('no_valid')):
            self.setUp()
            o = self.train()
            v = view(buildings=self.rax(2001))
            for send in self.tick(v):
                self.book.answered(send, no(text), v)
            self.assertEqual((o.state, o.chosen, o.why),
                             ('waiting', False, 'Barracks #2001 was lost, looking for another'), text)
            self.assertEqual(self.start(view(t=1, buildings=self.rax(2002)))[0].want.args['ids'], [2002])
            self.assertEqual(o.why, 'Barracks #2001 was lost, now at Barracks #2002')

    def test_a_named_building_gone_at_the_send_fails(self):
        o = self.train(ids=[2001])
        v = view(buildings=self.rax(2001))
        for send in self.tick(v):
            self.book.answered(send, no('building 2001: not there (dead, or no such id of yours)'), v)
        self.assertEqual(o.state, 'failed')

    def test_a_refusal_that_waits_keeps_the_loss(self):
        o = self.train()
        self.start(view(buildings=self.rax(2001)))
        v = view(t=1, buildings=self.rax(2002))
        for send in self.tick(v):
            self.book.answered(send, refused('can_queue', 'Hoplite'), v)
        self.assertTrue(o.why.startswith('Barracks #2001 was lost, looking for another; none of these'), o.why)

    def test_unit_out_as_the_building_is_lost_is_done(self):
        for events in ([event('trained', 5, name='Hoplite', b=2001)], []):
            self.setUp()
            o = self.train()
            self.start(view(buildings=self.rax(2001)))
            self.tick(view(t=1, units=[unit(5, type='Hoplite')], events=events))
            self.assertEqual(o.state, 'done')

    def test_research_in_as_the_building_is_lost_is_done(self):
        self.ask.queue = {2001: self.offers('Written Word', kind='tech')}
        o = self.research()
        self.start(view(buildings=[house(2001, 'Library')]))
        self.ask.techs['Written Word'] = 'done'
        self.tick(view(t=1))
        self.assertEqual(o.state, 'done')

    def test_resync_finds_the_lost_building(self):
        o = self.train()
        self.start(view(buildings=self.rax(2001)))
        self.assertEqual(self.book.resync(view(t=9)), [])
        self.assertEqual((o.state, o.why), ('waiting', 'Barracks #2001 was lost, looking for another'))

    def test_hold_keeps_a_lost_order_waiting(self):
        o = self.train()
        self.start(view(buildings=self.rax(2001)))
        self.book.change(hold=True)
        self.assertEqual(self.tick(view(t=1, buildings=self.rax(2002))), [])
        self.assertEqual((o.state, o.why), ('waiting', 'Barracks #2001 was lost, looking for another'))

    def test_named_building_lost_fails(self):
        o = self.train(ids=[2001])
        self.start(view(buildings=self.rax(2001)))
        self.tick(view(t=1, buildings=self.rax(2002)))
        self.assertEqual((o.state, o.why, o.chosen), ('failed', 'the building was lost', False))

    def test_one_building_queues_the_whole_count(self):
        o = self.train(count=4)
        sends = self.start(view(buildings=self.rax(2001, 2002)))
        self.assertEqual((sends[0].want.args['ids'], sends[0].want.cost), ([2001], {'food': 240}))
        self.assertEqual(o.track.count, 4)

    def test_two_orders_spread_over_two_buildings(self):
        self.train()
        self.train()
        self.train()
        sends = self.tick(view(buildings=self.rax(2001, 2002)))
        self.assertEqual([s.want.args['ids'] for s in sends], [[2001], [2002], [2001]])

    def test_the_count_fills_a_queue(self):
        for named in ({}, {'ids': [2001]}):
            self.setUp()
            self.train(count=5, **named)
            self.train()
            sends = self.tick(view(buildings=self.rax(2001) + self.rax(2002, queued=3)))
            self.assertEqual([s.want.args['ids'] for s in sends], [[2001], [2002]], named)

    def unreadable(self, *ids):
        asked, real = [], self.ask.queueable

        def read(building):
            asked.append(building)
            if building in ids:
                raise plan.ViewError('cannot be read')
            return real(building)
        self.ask.queueable = read
        return asked

    def test_one_unreadable_building_is_skipped(self):
        asked = self.unreadable(2001)
        self.train()
        self.train()
        sends = self.tick(view(buildings=self.rax(2001, 2002)))
        self.assertEqual([s.want.args['ids'] for s in sends], [[2002], [2002]])
        self.assertEqual(sorted(asked), [2001, 2002])

    def test_nothing_readable_waits_and_the_clock_runs(self):
        real = self.ask.queueable
        self.unreadable(2001)
        o = self.train(within=5)
        buildings = self.rax(2001)
        self.assertEqual(self.tick(view(buildings=buildings)), [])
        self.assertEqual(self.tick(view(t=10, buildings=buildings)), [])
        self.assertEqual((o.state, o.why, o.waited), ('waiting', '', 10))
        self.ask.queueable = real
        self.ask.queue = {2001: []}
        self.tick(view(t=11, buildings=buildings))
        self.assertEqual(o.why, 'not started in 5 s: no building offers it yet')

    def test_one_of_a_type_is_asked_before_the_others(self):
        asked = self.unreadable()
        self.ask.queue = {i: [] for i in (2001, 2002, 2003)}
        self.train()
        farms = [house(i, 'Farm') for i in (2003, 2001, 2002)]
        self.tick(view(buildings=farms + self.rax(2005, 2004) + self.rax(2006, built=False)))
        self.assertEqual(sorted(asked), [2001, 2004, 2005])
        del asked[:]
        self.ask.queue[2004] = self.offers(ok=False, why=orderwords.WHY['avail'])     # listed, so its kind is asked
        self.train()
        self.tick(view(t=1, buildings=self.rax(2004, 2005)))
        self.assertEqual(sorted(set(asked)), [2004, 2005])

    def test_a_named_research_takes_the_upgrade_not_the_unit(self):
        self.ask.queue = {2001: self.offers(ok=False, why=orderwords.WHY['avail']) + self.offers(kind='upgrade')}
        o, = self.add({'verb': 'research', 'ids': [2001], 'type': 'Hoplite'})
        self.assertEqual(len(self.tick(view(buildings=[house(2001)]))), 1)
        self.assertEqual(o.why, '')

    def test_already_researched_fails_at_once(self):
        self.ask.techs['Written Word'] = 'done'
        o = self.research()
        self.assertEqual(self.tick(view()), [])
        self.assertEqual((o.state, o.why), ('failed', 'Written Word: already researched'))

    def test_research_under_way_elsewhere_is_this_order_under_way(self):
        self.ask.techs['Written Word'] = 'under way'
        o = self.research()
        self.assertEqual(self.tick(view(treasury={})), [])
        self.tick(view(t=30))
        self.assertEqual((o.state, self.book.claims), ('under way', []))
        self.ask.techs['Written Word'] = 'done'
        self.tick(view(t=31))
        self.assertEqual(o.state, 'done')

    def test_two_orders_for_one_technology(self):
        self.ask.queue = {i: self.offers('Written Word', kind='tech') for i in (2001, 2002)}
        a, b = self.research(), self.research()
        here = [house(2001, 'Library'), house(2002, 'Library')]
        self.assertEqual(len(self.start(view(buildings=here))), 1)
        self.assertEqual((b.state, b.why), ('waiting', orderwords.WHY['researching']))
        self.ask.techs['Written Word'] = 'under way'
        self.assertEqual(self.tick(view(t=1, buildings=here)), [])
        self.assertEqual((a.state, b.state), ('under way', 'under way'))
        # the first order's building is lost: it sends again, and the second goes on with that
        self.ask.techs['Written Word'] = 'open'
        self.assertEqual(self.start(view(t=2, buildings=here[1:]))[0].want.args['ids'], [2002])
        self.ask.techs['Written Word'] = 'under way'
        self.assertEqual(self.tick(view(t=10, buildings=here[1:])), [])
        self.assertEqual((a.state, b.state), ('under way', 'under way'))

    def take_over(self):
        """An order for a technology another queue of yours is researching, under way; then that research stops."""
        self.ask.techs['Written Word'] = 'under way'
        self.ask.queue = {i: self.offers('Written Word', kind='tech') for i in (2001, 2002)}
        o = self.research()
        self.tick(view(buildings=[house(2001, 'Library'), house(2002, 'Library')]))
        self.ask.techs['Written Word'] = 'open'
        return o

    def test_research_taken_over_whose_building_is_lost_looks_again(self):
        o = self.take_over()
        here = [house(2002, 'Library')]
        self.tick(view(t=1, buildings=here))
        self.assertEqual(o.state, 'under way')
        sends = self.start(view(t=4, buildings=here))
        self.assertEqual(sends[0].want.args['ids'], [2002])
        self.assertEqual((o.state, o.why), ('under way', 'the research stopped, now at Library #2002'))

    def test_research_taken_over_and_cancelled_stays_cancelled(self):
        o = self.take_over()
        here = [house(2001, 'Library'), house(2002, 'Library'), house(2003, 'Farm')]
        self.tick(view(t=1, buildings=here))
        self.assertEqual(self.tick(view(t=4, buildings=here)), [])
        self.assertEqual((o.state, o.why), ('failed', 'the research was cancelled'))

    def test_drop_with_undo_uses_the_chosen_building(self):
        self.ask.types, self.ask.lines = {'Hoplite': 60}, {2001: [60, 60]}
        self.ask.queue = {2001: [dict(self.offers()[0], type=60)]}
        self.train(count=2)
        self.start(view(buildings=self.rax(2001)))
        self.book.change(drop=[1], undo=True)
        sends = self.tick(view(t=1, buildings=self.rax(2001, queued=2)))
        self.assertEqual([s.want.args for s in sends], [{'verb': 'unqueue', 'ids': [2001], 'slot': 1},
                                                        {'verb': 'unqueue', 'ids': [2001], 'slot': 0}])

    def test_dropped_while_looking(self):
        o = self.train()
        self.tick(view())
        self.book.change(drop=[1], undo=True)
        self.assertEqual(self.tick(view(t=1, buildings=self.rax(2001))), [])
        self.assertEqual(o.state, 'dropped')

    def test_an_upgrade_name_is_found(self):
        self.ask.queue = {2001: self.offers(), 2002: self.offers(kind='upgrade')}
        self.research('Hoplite')
        sends = self.tick(view(buildings=[house(2001), house(2002, 'Fort')]))
        self.assertEqual(sends[0].want.args['ids'], [2002])

    def test_each_building_is_asked_once_a_tick(self):
        asked, real = [], self.ask.queueable
        self.ask.queueable = lambda b: asked.append(b) or real(b)
        self.train()
        self.train()
        self.tick(view(buildings=self.rax(2001, 2002)))
        self.assertEqual(sorted(asked), [2001, 2002])


class UnreadTest(Base):
    """A read that fails in an ask changes nothing: the order or the rule waits for the next tick."""

    def fail(self, method, name):
        real = getattr(self.ask, method)

        def read(first, *more):
            if first == name:
                raise plan.ViewError('cannot be read')
            return real(first, *more)
        setattr(self.ask, method, read)
        return lambda: setattr(self.ask, method, real)

    def test_rule_stays_on_and_keeps_its_replies(self):
        seen = []

        def rule(v, ask, settings, memo):
            seen.append(list(memo.get('replies', ())))
            ask.price('Farm', 'build')
            return Said(wants=[Want({'verb': 'train', 'ids': [2000], 'type': 'Citizen'}, {}, 'c')])
        self.book = plan.Book({'r': rule})
        self.assertEqual(self.book.change(rules=[{'rule': 'r'}]), [])
        v = view(buildings=[house(2000)])
        send = self.tick(v)[0]
        self.book.answered(send, ok([2000]), v)
        mend = self.fail('price', 'Farm')
        self.assertEqual(self.tick(v), [])
        self.assertIn('r', self.book.rules_on)
        self.assertEqual(self.book.take_wakes(), [])
        mend()
        self.assertEqual(len(self.tick(v)), 1)
        self.assertEqual([kind for _want, kind in seen[-1]], ['ok'])

    def test_a_rule_that_cannot_be_read_for_long_says_so(self):
        says = [Said(word='all well')]

        def rule(v, ask, settings, memo):
            ask.price('Farm', 'build')
            return says[0]
        self.book = plan.Book({'r': rule})
        self.book.change(rules=[{'rule': 'r'}])
        self.tick(view(t=0))
        mend = self.fail('price', 'Farm')
        for t, word in ((1, 'all well'), (30, 'all well'), (31, 'does nothing: cannot be read'),
                        (90, 'does nothing: cannot be read')):
            self.tick(view(t=t))
            self.assertEqual((self.book.said['r'].word, self.book.said['r'].stuck), (word, ''), t)
        self.assertEqual(self.book.take_wakes(), [])
        mend()
        says[0] = Said(stuck='no way')
        self.tick(view(t=91))
        self.assertEqual(self.book.said['r'], says[0])
        self.fail('price', 'Farm')
        for t in (92, 125):                                     # a stuck text stands, or it would wake again after
            self.tick(view(t=t))
        self.assertEqual(self.book.said['r'].stuck, 'no way')

    def test_a_rule_never_read_says_so(self):
        def rule(v, ask, settings, memo):
            raise plan.ViewError('cannot be read')
        self.book = plan.Book({'r': rule})
        self.book.change(rules=[{'rule': 'r'}])
        for t in (0, 29, 31):
            self.assertNotIn('r', self.book.said)
            self.tick(view(t=t))
        self.assertEqual(self.book.said['r'].word, 'does nothing: cannot be read')

    def test_order_waits_and_keeps_its_claim(self):
        first, second = self.add({'verb': 'train', 'ids': [2000], 'type': 'Hoplite'},
                                 {'verb': 'train', 'ids': [2000], 'type': 'Citizen'})
        v = view(treasury={'food': 50}, buildings=[house(2000)])
        self.assertEqual(self.tick(v), [])                      # 60 food for the first: the 50 are kept for it
        claims = list(self.book.claims)
        self.fail('price', 'Hoplite')
        self.assertEqual(self.tick(view(1.0, treasury={'food': 50}, buildings=[house(2000)])), [])
        self.assertEqual((first.state, first.why), ('waiting', 'short 10 food'))
        self.assertEqual(self.book.claims, claims)

    def test_a_skipped_saving_rule_keeps_its_claim(self):
        def saver(v, ask, settings, memo):
            ask.price('Farm', 'build')
            return Said(wants=[Want({'verb': 'research', 'ids': [2000], 'type': 'x'}, {'food': 80}, 's')], saves=True)

        def buyer(v, ask, settings, memo):
            return Said(wants=[Want({'verb': 'train', 'ids': [2001], 'type': 'Citizen'}, {'food': 40}, 'b')])
        self.book = plan.Book({'save': saver, 'buy': buyer})
        self.book.change(rules=[{'rule': 'save'}, {'rule': 'buy'}])
        v = view(treasury={'food': 70}, buildings=[house(2000), house(2001)])
        self.assertEqual(self.tick(v), [])
        claims = list(self.book.claims)
        mend = self.fail('price', 'Farm')
        self.assertEqual(self.tick(v), [])
        self.assertEqual(self.book.claims, claims)
        mend()
        self.book.change(drop=['save'])
        self.assertEqual([s.owner for s in self.tick(v)], ['buy'])

    def test_the_other_orders_go_on(self):
        first, second = self.add({'verb': 'train', 'ids': [2000], 'type': 'Hoplite'},
                                 {'verb': 'train', 'ids': [2000], 'type': 'Citizen'})
        self.fail('price', 'Hoplite')
        sends = self.tick(view(buildings=[house(2000)]))
        self.assertEqual([s.owner for s in sends], [second.number])
        self.assertEqual(first.state, 'waiting')

    def test_judging_waits(self):
        research, train = self.add({'verb': 'research', 'ids': [2000], 'type': 'Written Word'},
                                   {'verb': 'train', 'ids': [2001], 'type': 'Citizen'})
        v = view(buildings=[house(2000), house(2001)])
        self.start(v)
        self.fail('research', 'Written Word')
        self.tick(view(10.0, buildings=[house(2000)]))
        self.assertEqual((research.state, train.state), ('under way', 'failed'))
        self.assertEqual(self.book.resync(view(20.0, buildings=[house(2000)]), self.ask), [])
        self.assertEqual(research.state, 'under way')

    def test_an_upgrade_is_not_trained(self):
        self.ask.queue = {2000: [{'name': 'Hoplite', 'type': None, 'kind': 'upgrade', 'ok': True, 'why': None}]}
        order, = self.add({'verb': 'train', 'ids': [2000], 'type': 'Hoplite', 'count': 5})
        self.assertEqual(self.tick(view(buildings=[house(2000)])), [])
        self.assertEqual((order.state, order.why), ('failed', 'Hoplite: ' + orderwords.WHY['avail']))

    def test_an_unresolved_name_is_not_free(self):
        self.ask.price = lambda name, verb: None
        order, = self.add({'verb': 'train', 'ids': [2000], 'type': 'Sie'})
        self.assertEqual(self.tick(view(treasury={}, buildings=[house(2000)])), [])
        self.assertEqual((order.state, order.why), ('failed', 'no one unit type is called Sie'))


class TakeTest(Base):
    """Orders by description in the list, and units whose number went to another."""
    def test_the_choice_is_made_when_the_order_starts(self):
        a, b = self.add({'verb': 'halt', 'ids': [9]}, move(None, after='last', take={'count': 1}))
        self.assertEqual(a.number, 1)
        v = view(units=[unit(9), unit(5, type='Hoplites')])
        self.start(v)
        send, = self.tick(view(t=1, units=[unit(9), unit(6, 40, 50, 'Hoplites')]))
        self.assertEqual(send.want.args, {'verb': 'move', 'x': 50, 'y': 50, 'ids': [6]})
        self.book.answered(send, ok([6]), v)
        self.assertEqual((b.state, b.why), ('under way', 'took #6 (idle)'))

    def test_two_orders_never_take_the_same_unit(self):
        self.add({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'take': {'count': 1}},
                 {'verb': 'build', 'type': 'Farm', 'x': 30, 'y': 20, 'take': {'count': 1}})
        v = view(units=[unit(1, 20, 20), unit(2, 50, 20)])
        self.assertEqual([s.want.args['ids'] for s in self.tick(v)], [[1], [2]])

    def test_a_unit_on_its_way_is_held(self):
        a, = self.add(move([1]))
        v = view(units=[unit(1, type='Hoplites')])
        self.tick(v)                                        # not answered yet
        b, = self.add(move(None, take={}))
        self.assertEqual(self.tick(v), [])
        self.assertEqual(b.why, 'no unit fits')
        self.assertEqual(self.book.holds(0)[0], {1})

    def test_none_waits_then_takes(self):
        o, = self.add(move(None, take={'type': 'Hoplites'}))
        self.ask.types['Hoplite'] = 0x40
        self.assertEqual(self.tick(view(units=[unit(1)])), [])
        self.assertEqual((o.state, o.why), ('waiting', 'no unit fits (type Hoplites)'))
        self.assertEqual(len(self.tick(view(t=1, units=[unit(5, type='Hoplites')]))), 1)

    def test_unknown_names_fail_with_those_there_are(self):
        a, b = self.add(move(None, take={'type': 'Dragons'}), move(None, take={'city': 'Paris'}))
        self.tick(view(units=[unit(5, type='Hoplites')]))
        self.assertEqual((a.state, a.why), ('failed', "no unit type 'Dragons': you have Hoplites"))
        self.assertIn('Washington', b.why)

    def test_after_a_refusal_it_chooses_again(self):
        o, = self.add(move(None, take={'count': 1}))
        v = view(units=[unit(5, type='Hoplites')])
        send, = self.tick(v)
        self.book.answered(send, no('refused: ' + orderwords.REFUSED['no_valid']), v)
        self.assertEqual(o.state, 'waiting')
        send, = self.tick(view(t=1, units=[unit(6, type='Hoplites')]))
        self.assertEqual(send.want.args['ids'], [6])

    def test_an_order_done_at_once_tells_who_in_a_note(self):
        self.add({'verb': 'halt', 'take': {}})
        self.start(view(units=[unit(5, type='Hoplites')]))
        self.assertEqual(self.book.take_notes(), ['order 1 took #5 (idle)'])

    def test_resources_an_order_is_short_of_are_left(self):
        self.ask.prices['Temple'] = {'timber': 900}
        self.ask.prices['Farm'] = {'food': 50}
        a, b = self.add({'verb': 'build', 'type': 'Temple', 'x': 1, 'y': 1, 'ids': [9]},
                        {'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20, 'take': {'count': 1}})
        units = [unit(9, idle=False, job='build'), unit(1, idle=False, job='gather', gathers='timber'),
                 unit(2, idle=False, job='gather', gathers='food')]
        sends = self.tick(view(units=units, treasury={'food': 100, 'timber': 800}))
        self.assertEqual([s.want.args['ids'] for s in sends], [[2]])
        self.assertEqual(self.book.holds(0)[1], {'timber'})

    def test_reused_id_does_not_inherit_an_order(self):
        a, b = self.add(move([1]), move([2], after=1))
        self.tick(view(units=[unit(1, born=10), unit(2, born=20)]))
        self.book.answered(Send(1, Want(a.args, {}, a.text)), ok([1]), view(units=[unit(1, born=10)]))
        v = view(t=1, units=[unit(1, born=11), unit(2, born=21)])
        self.assertEqual(self.tick(v), [])
        self.assertEqual((a.state, a.why), ('failed', 'the units died'))
        o, = self.add(move([2]))
        self.book.orders[-1].born = {2: 20}
        self.assertEqual(self.tick(v), [])
        self.assertEqual((o.state, o.why), ('failed', '#2 is gone'))

    def test_reused_id_is_not_halted_by_an_undo(self):
        self.add(move([1, 2]))
        self.start(view(units=[unit(1, born=10), unit(2, born=20)]))
        self.book.change(drop=[1], undo=True)
        sends = self.tick(view(t=1, units=[unit(1, born=11), unit(2, born=20)]))
        self.assertEqual([s.want.args for s in sends], [{'verb': 'halt', 'ids': [2]}])

    def test_who_went_is_told_when_the_order_ends(self):
        o, = self.add(move(None, take={'count': 1}))
        self.start(view(units=[unit(5, type='Hoplites')]))
        self.tick(view(t=1, units=[unit(5, 50, 50, 'Hoplites')]))
        self.assertEqual(o.state, 'done')
        self.assertEqual(self.book.take_notes(), ['order 1 took #5 (idle)'])
        self.tick(view(t=2, units=[unit(5, 50, 50, 'Hoplites')]))
        self.assertEqual(self.book.take_notes(), [])

    def test_a_failed_order_keeps_who_went_after_the_reason(self):
        o, = self.add(move(None, take={}))
        self.start(view(units=[unit(5, type='Hoplites')]))
        self.book.direct([5], 0.0)
        self.assertEqual((o.state, o.why), ('failed', 'replaced by a direct order; took #5 (idle)'))

    def test_a_take_leaves_the_ids_of_orders_about_to_start(self):
        units = [unit(5, 49, 50, 'Hoplites'), unit(6, 10, 10, 'Hoplites')]
        for named_first in (False, True):
            self.book = plan.Book({})
            entries = [move(None, take={'count': 1}), move([5], x=80)]
            self.add(*(entries[::-1] if named_first else entries))
            sends = self.start(view(units=units))
            self.assertEqual(sorted(s.want.args['ids'] for s in sends), [[5], [6]], named_first)
            self.assertEqual([o.state for o in self.book.orders], ['under way', 'under way'])

    def test_builds_and_joins_leave_them_too(self):
        for entry in ({'verb': 'build', 'type': 'Farm', 'x': 20, 'y': 20}, {'verb': 'build', 'target': 2031}):
            self.book = plan.Book({})
            self.add(entry, {'verb': 'halt', 'ids': [1]})
            sends = self.tick(view(units=[unit(1, 30, 30), unit(2, 90, 90)],
                                   buildings=[house(2031, 'Farm', 30, 30, built=False)]))
            self.assertEqual(sends[0].want.args['ids'], [2], entry)

    def test_ids_that_still_wait_on_after_are_not_held(self):
        self.add({'verb': 'halt', 'ids': [9]}, move([5], after=1), move(None, take={'count': 1}))
        sends = self.tick(view(units=[unit(9), unit(5, type='Hoplites')]))
        self.assertEqual(sends[-1].want.args['ids'], [5])

    def test_a_direct_take_is_told_the_named_ids_of_orders_about_to_start(self):
        self.ask.prices['Temple'] = {'timber': 900}
        self.add({'verb': 'build', 'type': 'Temple', 'x': 1, 'y': 1, 'ids': [9]}, move([7], after=1))
        self.tick(view(units=[unit(9)]))
        self.assertEqual(self.book.holds(0)[0], {9})

    def test_a_refused_pick_is_not_picked_again(self):
        o, = self.add(move(None, take={'count': 1}))
        v = view(units=[unit(5, 49, 50, 'Hoplites'), unit(6, 10, 10, 'Hoplites')])
        for wanted in ([5], [6]):
            send, = self.tick(v)
            self.assertEqual(send.want.args['ids'], wanted)
            self.book.answered(send, no('refused: ' + orderwords.REFUSED['no_valid']), v)
        self.assertEqual(self.tick(v), [])
        self.assertEqual((o.state, o.why), ('waiting', 'no unit fits'))

    def test_take_is_read_with_the_entry(self):
        lines = self.book.change(orders=[move([1], take={}), {'verb': 'train', 'type': 'Citizen', 'take': {}},
                                         move(None, take={'job': 'fly'})])
        self.assertEqual(len(lines), 3)
        o, = self.add({'verb': 'build', 'target': 2031, 'take': {'count': 3}})
        self.assertEqual(o.text, '3 Citizens to #2031')


if __name__ == '__main__':
    unittest.main()
