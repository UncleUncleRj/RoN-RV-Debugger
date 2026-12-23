"""The rules `defend` and `focus`: who is attacked by whom, in what order, and until when."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _pack_fixtures import Base, BookBase, enemy, house, offer, unit, view  # noqa: E402

import planfight  # noqa: E402

CITY = house(2000, 'Small City')
BARRACKS = house(2001, 'Barracks', 30, 20)


def foe(oid, type='Hoplites', x=26, y=20, cat=0):
    return dict(enemy(x, y, oid), type=type, cat=cat)


def soldiers(n, x=60, y=20, first=1, **more):
    return [unit(i, 'Hoplites', x, y, cat=0, **more) for i in range(first, first + n)]


def hit(victim, by, x, y, unseen=False):
    return {'kind': 'attacked', 'frame': 0, 'who': 0, 'id': victim, 'x': x, 'y': y, 'type': 0, 'a': 1, 'b': by, 'seen': 3,
            'me': 0, 'name': '', **({'by_unseen': True} if unseen else {})}


def seen(t=0.0, events=(), **more):
    v = view(t=t, **dict({'buildings': [CITY, BARRACKS]}, **more))
    v.events = list(events)
    return v


class OrderTest(unittest.TestCase):
    """Whom to attack first."""
    HOPLITE, CANNON, GENERAL = foe(50), foe(51, 'Cannon', cat=3), foe(52, 'General', cat=5)
    WAGON, MERCHANT = foe(53, 'Supply Wagon', cat=4), foe(54, 'Merchant', cat=4)

    def ranked(self, defending):
        them = [self.HOPLITE, self.CANNON, self.GENERAL, self.WAGON]
        return [e['type'] for e in sorted(them, key=lambda e: planfight.rank(e, defending))]

    def test_a_city_is_saved_from_the_artillery_first(self):
        self.assertEqual(self.ranked(True), ['Cannon', 'General', 'Supply Wagon', 'Hoplites'])

    def test_an_attack_goes_for_generals_and_wagons_first(self):
        self.assertEqual(self.ranked(False)[:2], ['General', 'Supply Wagon'])

    def test_who_is_an_army(self):
        scout, plane = foe(55, 'Scout'), foe(56, 'Bomber', cat=8)
        self.assertEqual([planfight.hostile(e) for e in (self.HOPLITE, self.WAGON, self.MERCHANT, scout, plane)],
                         [True, True, False, False, False])

    def test_who_is_sent(self):
        us = [unit(1, 'Hoplites', cat=0), dict(unit(2, 'Hoplites', cat=5), type='The Senator'), unit(3, 'Scout', cat=0),
              unit(4), dict(unit(5, 'Hoplites', cat=0), type='Commando')]
        self.assertEqual([planfight.fighter(u) for u in us], [True, True, False, False, False])


class DefendTest(Base):
    def sent(self, said):
        """[(target or tile, ids)] of the attacks."""
        return [(a.get('target') or (a['x'], a['y']), a['ids']) for a in self.args(said) if a.get('verb') == 'attack']

    def test_soldiers_far_away_come_and_are_named(self):
        said = self.run_rule('defend', seen(units=soldiers(8), enemies=[foe(50)]))
        self.assertEqual(self.sent(said), [((26, 20), [1, 2, 3, 4, 5, 6])])
        self.assertEqual([(a['name'], a['ids']) for a in self.args(said) if a.get('op') == 'group'],
                         [('defend-washington', [1, 2, 3, 4, 5, 6])])
        self.assertIn('Washington: 6 of yours against 1', said.word)

    def test_close_by_they_go_for_the_artillery_first(self):
        them = [foe(50), foe(51, 'Cannon', 34, cat=3), foe(52, 'General', 28, cat=5)]
        said = self.run_rule('defend', seen(units=soldiers(14, 24), enemies=them))
        self.assertEqual([(t, len(ids)) for t, ids in self.sent(said)], [('2:50', 2), ('2:51', 6), ('2:52', 6)])

    def test_one_gun_that_fires_from_outside_the_circle_is_hunted_down(self):
        """Its shells hit, and it stands beyond every circle that counts as near."""
        gun = foe(51, 'Cannon', 48, 20, cat=3)
        v = seen(units=soldiers(8, 70), enemies=[gun], events=[hit(2000, 51, 20, 20)])
        self.assertEqual(self.sent(self.run_rule('defend', v)), [((48, 20), list(range(1, 9)))])
        near = seen(6.0, units=soldiers(8, 55), enemies=[gun])
        self.assertEqual([(t, sorted(ids)) for t, ids in self.sent(self.run_rule('defend', near))], [('2:51', list(range(1, 9)))])

    def test_an_attacker_nobody_sees_is_looked_for_where_it_hit(self):
        v = seen(units=soldiers(3), events=[hit(2001, 51, 30, 20, unseen=True)])
        self.assertEqual(self.sent(self.run_rule('defend', v)), [((30, 20), [1, 2, 3])])

    def test_it_goes_on_until_the_army_is_gone_and_the_city_quiet(self):
        us = soldiers(6, 24, group='defend-washington')
        self.run_rule('defend', seen(units=us, enemies=[foe(50), foe(51)]))
        # one is dead and the other runs: it is followed out of the city's surroundings
        said = self.run_rule('defend', seen(8.0, units=us, enemies=[foe(51, x=45)]))
        self.assertEqual({t for t, _ids in self.sent(said)}, {(45, 20)})
        self.assertEqual(said.wake, '')
        # beyond the leash it is let go, and only after some quiet is the city safe
        gone = self.run_rule('defend', seen(12.0, units=us, enemies=[foe(51, x=90)]))
        self.assertEqual((gone.wants, gone.wake), ([], ''))
        safe = self.run_rule('defend', seen(30.0, units=us))
        self.assertEqual(safe.wake, 'Washington is safe: the attackers are gone')
        self.assertEqual([(a['name'], a['ids']) for a in self.args(safe)], [('army', [1, 2, 3, 4, 5, 6])])
        self.assertEqual(self.run_rule('defend', seen(31.0, units=us)).wants, [])

    def test_an_order_is_not_repeated_while_it_is_followed(self):
        us = lambda **more: soldiers(6, 24, group='defend-washington', **more)      # noqa: E731
        self.assertTrue(self.run_rule('defend', seen(units=us(), enemies=[foe(50)])).wants)
        for t in range(1, 20):
            said = self.run_rule('defend', seen(float(t), units=us(idle=False, job='attack'), enemies=[foe(50)]))
            self.assertEqual(said.wants, [])

    def test_too_few_train_at_the_nearest_barracks_against_what_comes(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit'), offer('Bowmen', 'unit')]}
        for cat, unit_name in ((1, 'Hoplites'), (0, 'Bowmen')):
            self.memo = {}
            said = self.run_rule('defend', seen(units=soldiers(2), enemies=[foe(50, cat=cat), foe(51, cat=cat)]))
            self.assertEqual([(a['ids'], a['type']) for a in self.args(said) if a.get('verb') == 'train'],
                             [([2001], unit_name)])

    def test_one_that_is_not_unlocked_is_not_asked_for(self):
        self.ask.offers = {'Barracks': [offer('Hoplites', 'unit'),
                                        offer('Phalanx', 'unit', ok=False, why='not available to you yet')]}
        said = self.run_rule('defend', seen(units=soldiers(2), enemies=[foe(50, cat=1), foe(51, cat=1)]))
        self.assertEqual([a['type'] for a in self.args(said) if a.get('verb') == 'train'], ['Hoplites'])

    def test_an_army_inside_the_city_sends_its_citizens_into_hiding_once(self):
        alarms = lambda said: [a['ids'] for a in self.args(said) if a.get('verb') == 'alarm']       # noqa: E731
        two = seen(units=soldiers(4), enemies=[foe(50), foe(51)])
        self.assertEqual(alarms(self.run_rule('defend', two)), [])
        for t, ids in ((1.0, [[2000]]), (2.0, [])):
            v = seen(t, units=soldiers(4), enemies=[foe(50), foe(51), foe(52)])
            self.assertEqual(alarms(self.run_rule('defend', v)), ids)

    def test_scouts_and_aircraft_raise_no_army(self):
        them = [foe(50, 'Scout'), foe(51, 'Bomber', cat=8)]
        v = seen(units=soldiers(4), enemies=them, events=[hit(2000, 51, 20, 20)])
        self.assertEqual(self.run_rule('defend', v).wants, [])


class FocusTest(Base):
    def test_soldiers_in_an_attack_turn_on_a_general_near_and_go_on(self):
        us = soldiers(3, 60, idle=False, job='attack', ordered=('march', (90, 20)))
        v = seen(units=us, enemies=[foe(50, x=62), foe(52, 'General', 66, cat=5)])
        first, on = self.args(self.run_rule('focus', v))
        self.assertEqual((first['target'], first['ids']), ('2:52', [1, 2, 3]))
        self.assertEqual((on['x'], on['y'], on['queue']), (90, 20, True))
        self.assertEqual(self.run_rule('focus', v).wants, [])

    def test_a_retreat_and_a_chosen_target_are_left_alone(self):
        for kind in ('move', 'attack'):
            us = soldiers(3, 60, idle=False, job='attack', ordered=(kind, None))
            v = seen(units=us, enemies=[foe(52, 'General', 66, cat=5)])
            self.assertEqual(self.run_rule('focus', v).wants, [])


class BookTest(BookBase):
    def test_the_lists_attack_gives_way_and_waits_while_the_city_is_attacked(self):
        self.book.change(rules=[{'rule': 'defend'}], orders=[{'verb': 'attack', 'ids': [1, 2, 3, 4, 5, 6], 'x': 200, 'y': 200}])
        us = soldiers(6)
        self.assertEqual([a['x'] for a in self.tick(seen(units=us))], [200])
        self.assertEqual(self.book.orders[0].state, 'under way')
        sent = self.tick(seen(10.0, units=us, enemies=[foe(50)]))
        self.assertEqual([(a.get('name'), a.get('x')) for a in sent], [('defend-washington', None), (None, 26)])
        self.assertEqual((self.book.orders[0].state, self.book.orders[0].why), ('failed', 'replaced by the rule defend'))
        self.book.change(orders=[{'verb': 'attack', 'ids': [1, 2], 'x': 200, 'y': 200}])
        self.assertEqual(self.tick(seen(11.0, units=us, enemies=[foe(50)])), [])
        self.assertEqual(self.book.orders[-1].why, 'its units defend a city')

    def test_what_the_agent_ordered_itself_just_now_is_left_alone(self):
        self.book.change(rules=[{'rule': 'defend'}])
        self.book.direct([1, 2, 3], 0.0)
        self.assertEqual(self.tick(seen(1.0, units=soldiers(3), enemies=[foe(50)])), [])
        self.assertEqual(len(self.tick(seen(40.0, units=soldiers(3), enemies=[foe(50)]))), 2)

    def test_the_defence_is_paid_before_the_list(self):
        self.ask.offers = {'Barracks': [offer('Bowmen', 'unit')]}
        self.book.change(rules=[{'rule': 'defend'}], orders=[{'verb': 'build', 'type': 'Temple', 'ids': [9], 'x': 24, 'y': 24}])
        v = seen(units=[unit(9)], enemies=[foe(50)], treasury={'food': 40, 'timber': 70})
        self.ask.prices['Temple'] = {'food': 30, 'timber': 60}
        self.assertEqual([a['verb'] for a in self.tick(v)], ['train'])


if __name__ == '__main__':
    unittest.main()
