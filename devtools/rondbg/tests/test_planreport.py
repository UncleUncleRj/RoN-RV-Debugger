"""planreport.py: the report's lines, what is told once, and what the limit cuts."""
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import plan  # noqa: E402
import planreport  # noqa: E402
from plan import Said  # noqa: E402
import planrace  # noqa: E402
import roster  # noqa: E402
from test_plan import event, house, unit, view  # noqa: E402
import test_roster  # noqa: E402


def order(number, text, state='waiting', why=''):
    return plan.Order(number, {}, text, state=state, why=why)


def died(oid, name='Citizen'):
    return event('died', id=oid, name=name)


class Base(unittest.TestCase):
    def setUp(self):
        self.book = plan.Book({})
        self.rep = planreport.Reporter()

    def see(self, v):
        self.rep.note(v, self.book)
        return v

    def text(self, v, number=1, why=''):
        return self.rep.text(number, self.see(v), self.book, why)


def wonder(who, percent, oid=None):
    return {'who': who, 'name': 'Pyramids', 'type_index': 0x20E, 'id': oid, 'percent': percent}


def race_view(t, mine=40, theirs=55, builders=3, paused=False, rivals=None):
    v = view(t=t, units=[unit(i, idle=False, builds=(1, 2031)) for i in range(1, builders + 1)])
    v.wonders = [wonder(1, mine, 2031)] + (rivals if rivals is not None else [wonder(2, theirs)])
    v.nations, v.paused = {1: 'Romans', 2: 'Greeks', 3: 'Aztecs'}, paused
    return v


LINE = ('wonder race: Pyramids #2031, you 40% with 3 Citizens (done about 14:20; with 6 13:35; with 10 13:15) | '
        'Greeks 55% (about 13:50)')
T0, T1 = 9771 / 15.0, 10218 / 15.0              # about 30 game seconds apart


class RaceTest(unittest.TestCase):
    def setUp(self):
        self.race = planrace.Race()

    def run_to(self, *views):
        for v in views:
            self.race.note(v)
        return self.race.line(views[-1])

    def test_race_line(self):
        self.assertEqual(self.run_to(race_view(T0, 30, 46), race_view(T1)), LINE)

    def test_no_line_without_a_rival(self):
        self.assertEqual(self.run_to(race_view(0, rivals=[])), '')
        other = dict(wonder(2, 10), type_index=0x20F, name='Colossus')
        self.assertEqual(self.run_to(race_view(1, rivals=[other])), '')

    def test_no_pace_from_readings_too_close_or_standing_still(self):
        bare = 'wonder race: Pyramids #2031, you 40% with 3 Citizens | Greeks 55%'
        self.assertEqual(self.run_to(race_view(0, 30, 46), race_view(4)), bare)
        self.race = planrace.Race()
        self.assertEqual(self.run_to(race_view(0), race_view(20)), bare)

    def test_paused_gives_no_pace(self):
        line = self.run_to(race_view(T0, 30, 46), race_view(T1), race_view(T1, paused=True))
        self.assertEqual(line, 'wonder race: Pyramids #2031, you 40% with 3 Citizens | Greeks 55%')

    def test_more_citizens_estimate(self):
        # one builder: 1/2 more work from a second, 1/3 from a third; 4 has 25/12, 8 has 761/280
        line = self.run_to(race_view(0, 0, 0, builders=1), race_view(10, 10, 10, builders=1))
        self.assertIn('you 10% with 1 Citizen (done about 1:40; with 4 0:55; with 8 0:45)', line)

    def test_a_changed_number_of_builders_starts_the_pace_again(self):
        line = self.run_to(race_view(0, 30, 46), race_view(10, 40, 55), race_view(11, builders=5))
        self.assertIn('you 40% with 5 Citizens | Greeks 55% (about', line)

    def test_two_rivals_and_an_unnamed_one_and_two_sites(self):
        v = race_view(0, rivals=[wonder(2, 55), wonder(3, 20), wonder(4, 1), wonder(1, 5, 2050)])
        self.assertEqual(self.run_to(v), (
            'wonder race: Pyramids #2031, you 40% with 3 Citizens | Greeks 55% | Aztecs 20% | player 4 1%\n'
            'wonder race: Pyramids #2050, you 5% with 0 Citizens | Greeks 55% | Aztecs 20% | player 4 1%'))

    def test_overtaken_once(self):
        def step(t, mine, theirs):
            self.race.note(race_view(t, mine, theirs))
            return self.race.overtaken()
        self.assertEqual(step(0, 10, 10), [])
        self.assertEqual(step(10, 20, 15), [])          # you finish first
        got = step(40, 30, 60)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith('the Greeks now finish Pyramids before you (about '), got[0])
        self.assertEqual(step(50, 33, 70), [])          # still behind: told once
        self.assertEqual(step(80, 90, 71), [])          # ahead again
        self.assertEqual(len(step(115, 91, 99)), 1)

    def test_overtaken_against_your_own_stalled_site(self):
        told = []
        for t in range(0, 61):
            self.race.note(race_view(t, 40, 20 + t))
            told += [(t, text) for text in self.race.overtaken()]
        self.assertEqual(len(told), 1)
        self.assertLess(told[0][0], 30)
        self.assertRegex(told[0][1], r'^the Greeks now finish Pyramids before you \(about 1:\d\d, yours stands still at '
                                     r'40%\)$')

    def test_a_wonder_you_paused_stands_still_as_you_want(self):
        told = []
        for t in range(0, 61):
            self.race.note(race_view(t, 40, 20 + t, builders=0), paused={2031})
            told += self.race.overtaken()
        self.assertEqual(told, [])
        line = self.race.line(race_view(60, 40, 80, builders=0), paused={2031})
        self.assertEqual(line, 'wonder race: Pyramids #2031, you 40%, paused | Greeks 80% (about 1:20)')
        for t in range(61, 80):                         # it goes on, and is still the slower one
            self.race.note(race_view(t, 40 + (t - 61) // 5, min(99, 20 + t)))
            told += self.race.overtaken()
        self.assertEqual(len(told), 1)

    def test_a_close_race_does_not_wake_back_and_forth(self):
        for ahead in (0.0, 0.4, 1.0):           # the same pace, whole percents that change at different times
            race, told = planrace.Race(), []
            for t in range(0, 500):
                race.note(race_view(t, int(t / 5.3), int(t / 5.3 + ahead)))
                told += race.overtaken()
            self.assertEqual(told, [], ahead)

    def test_a_rival_that_becomes_faster_in_a_close_race_wakes_once(self):
        told = []
        for t in range(0, 300):
            self.race.note(race_view(t, int(t / 5), int(t / 5 if t < 60 else 12 + (t - 60) / 3.4)))
            told += self.race.overtaken()
        self.assertEqual(len(told), 1)


class RaceReportTest(Base):
    def test_every_report_has_the_race_line(self):
        self.see(race_view(T0, 30, 46))
        v = race_view(T1)
        self.assertIn('\n' + LINE + '\n', self.text(v) + '\n')
        self.assertIn(LINE, self.text(v, 2))
        self.assertIn(LINE, self.rep.full(3, v, self.book, []))

    def test_what_the_book_undid_is_told(self):
        self.book._notes.append('order 1 dropped: Farm #2011 cancelled, the part not built is paid back')
        self.assertIn('order 1 dropped: Farm #2011 cancelled', self.text(view()))


class ReportTest(Base):
    def test_the_spec_example(self):
        self.text(view(t=191), 13)
        self.book.orders = [order(7, 'Market in Washington', 'done'), order(8, 'Farm', why='short 6 timber'),
                            order(9, 'Barracks', 'failed', 'site blocked (3 spots tried)')]
        self.book.claims = [('Medieval Age (rule research)', {'food': 180})]
        names = ('citizens', 'upgrades', 'research', 'caravans', 'scholars', 'towers', 'repair', 'scout')
        self.book.rules_on = {n: {} for n in names}
        self.book.said = {n: Said() for n in names}
        self.book.said['citizens'] = Said(word='18 of 30')
        self.book.said['upgrades'] = Said(stuck='no Temple yet')
        units = [unit(0, type='Scout'), unit(14), unit(15)] + \
                [unit(i, type='Hoplites', idle=False) for i in range(20, 25)]
        v = view(t=221, age_index=1, treasury={'food': 120, 'timber': 46, 'wealth': 210}, pop=24, pop_cap=50,
                 units=units, buildings=[house(2011, 'Farm'), house(2014, 'Library'), house(2016, 'Barracks')],
                 events=[event('finished', 2011, name='Farm'), event('finished', 2014, name='Library')] +
                        [event('trained', i, name='Citizen', b=2000) for i in range(30, 34)] +
                        [event('tech', name='Science 2', b=1), died(12)])
        v.age, v.per_min = 'Classical', {'food': 70, 'timber': 55, 'wealth': 20}
        v.cities = v.cities + [dict(v.cities[0], index=1, name='Boston')]
        self.assertEqual(
            self.text(v, 14, 'Washington under attack (2 Hoplites, seen) at (44, 228)'),
            'REPORT 14, 3:11 to 3:41, early: Washington under attack (2 Hoplites, seen) at (44, 228)\n'
            '3:41 Classical Age | food 120 (+70) timber 46 (+55) wealth 210 (+20) | pop 24/50, 2 idle | 2 cities '
            '| army 6\n'
            'kept back: 180 food for Medieval Age (rule research)\n'
            'orders: 7 done: Market in Washington | 8 waiting: Farm, short 6 timber | 9 failed: Barracks, site '
            'blocked (3 spots tried)\n'
            'rules: citizens 18 of 30 | upgrades stuck: no Temple yet | 6 more running\n'
            'built: Farm #2011, Library #2014 | trained: 4 Citizens | researched: Science 2 | lost: Citizen #12\n'
            'Citizens 2: 2 idle\n'
            'idle Citizens 2: #14 at (10, 10), no free work | #15 at (10, 10), no free work\n'
            'idle Scouts 1: #0 at (10, 10)\n'
            'army 6: 5 Hoplites near Washington, busy otherwise\n'
            'nothing queued: Barracks #2016')

    def test_reports_join(self):
        told, ident = [], 0
        for number in range(1, 4):
            for tick in range(5):
                ident += 1
                self.see(view(t=number * 60 + tick, events=[died(ident)]))
            v = view(t=number * 60 + 30)
            self.see(v)
            self.rep.full(number, v, self.book, [])
            told.append(self.rep.text(number, v, self.book))
        ids = [int(i) for i in re.findall(r'#(\d+)', ' '.join(told))]
        self.assertEqual(ids, list(range(1, 16)))
        self.assertIn('REPORT 2, 1:30 to 2:30', told[1])

    def test_order_and_rule_changes_are_told_once(self):
        self.book.orders = [order(1, 'Farm', why='short 20 timber'), order(2, 'Mine', 'under way')]
        self.book.rules_on, self.book.said = {'citizens': {}}, {'citizens': Said(word='18 of 30')}
        first = self.text(view(t=60))
        self.assertIn('orders: 1 waiting: Farm, short 20 timber | 2 under way: Mine', first)
        self.assertIn('rules: citizens 18 of 30', first)
        self.book.orders[0].why = 'short 5 timber'          # only the amount moved
        second = self.text(view(t=120), 2)
        self.assertIn('orders: 2 open', second)
        self.assertIn('rules: 1 running', second)
        self.book.orders[1].state = 'done'
        self.book.said['citizens'] = Said(word='19 of 30')
        third = self.text(view(t=180), 3)
        self.assertIn('orders: 2 done: Mine | 1 more open', third)
        self.assertIn('rules: citizens 19 of 30', third)
        self.assertNotIn('Mine', self.text(view(t=240), 4))

    def test_a_stuck_rule_says_its_reason_once(self):
        self.book.rules_on = {'upgrades': {}, 'scholars': {}, 'citizens': {}}
        self.book.said = {'upgrades': Said(stuck='no Temple yet'), 'scholars': Said(stuck='no University')}
        first = self.text(view(t=60))
        self.assertIn('rules: upgrades stuck: no Temple yet | scholars stuck: no University | 1 more running', first)
        second = self.text(view(t=120), 2)
        self.assertEqual(second.split('\n')[2:], ['rules: still stuck: upgrades, scholars | 1 more running',
                                                  'nothing new'])
        self.book.said['scholars'] = Said(stuck='no wealth')
        third = self.text(view(t=180), 3)
        self.assertIn('rules: scholars stuck: no wealth | still stuck: upgrades | 1 more running', third)
        self.assertNotIn('nothing new', third)

    def test_counts_alone_are_nothing_new(self):
        self.book.orders = [order(1, 'Mine', 'under way')]
        self.text(view(t=60))
        self.assertEqual(self.text(view(t=120), 2).split('\n')[2:], ['orders: 1 open', 'nothing new'])

    def test_a_long_why_is_shortened(self):
        for why in ('under attack ' * 124, 'x' * 1600):
            out = self.text(view(t=60), why=why)
            lines = out.split('\n')
            self.assertLessEqual(len(out), planreport.LIMIT)
            self.assertIn(', early: ' + why[:5], lines[0])
            self.assertTrue(lines[0].endswith('...'))
            self.assertLessEqual(len(lines[0]), 300)
            self.assertIn('pop 10/50', lines[1])

    def test_a_remark_is_told_once(self):
        self.rep.remark('events were lost')
        self.rep.remark('events were lost')
        out = self.text(view(t=60, events=[died(5)]))
        self.assertEqual(out.split('\n')[2], 'events were lost')
        self.assertEqual(out.count('events were lost'), 1)
        self.assertNotIn('lost\nevents', self.text(view(t=120), 2))
        self.assertNotIn('events were', self.text(view(t=180), 3))

    def test_a_remark_in_the_full_report(self):
        self.rep.remark('the game was read incompletely')
        v = self.see(view(t=60))
        out = self.rep.full(1, v, self.book, ['order 8 was already done'])
        self.assertEqual(out.split('\n')[2:4], ['the game was read incompletely', 'changed: order 8 was already done'])
        self.assertNotIn('incompletely', self.rep.text(2, v, self.book))

    def test_a_remark_outlasts_the_limit(self):
        self.book.orders = [order(i, 'Barracks in Washington', 'failed', 'gone') for i in range(1, 201)]
        self.rep.remark('events were lost')
        out = self.text(view(t=60))
        self.assertLessEqual(len(out), planreport.LIMIT)
        self.assertEqual(out.split('\n')[2], 'events were lost')
        left = int(re.search(r'\((\d+) more left out, \1 of them failed orders\)$', out).group(1))
        self.assertEqual(out.count(' failed: ') + left, 200)

    def test_full_keeps_a_failure_the_check_found(self):
        self.book.orders = [order(9, 'Temple', 'failed', 'the builders died')]
        v = self.see(view(t=60, units=[unit(i) for i in range(2000)]))
        out = self.rep.full(1, v, self.book, ['order 9 failed: the builders died'])
        self.assertLessEqual(len(out), planreport.FULL_LIMIT)
        self.assertIn('\nchanged: order 9 failed: the builders died\n', out)
        self.assertEqual(out.count('the builders died'), 1)
        self.assertNotIn('Temple', self.rep.text(2, v, self.book))

    def test_quiet_report_is_short(self):
        self.text(view(t=60))
        self.assertEqual(self.text(view(t=120), 2).split('\n'), [
            'REPORT 2, 1:00 to 2:00',
            '2:00 Ancient Age | food 500 timber 500 wealth 500 knowledge 500 metal 500 oil 500 | pop 10/50, 0 idle '
            '| 1 city | army 0',
            'nothing new'])

    def test_the_levels_of_the_lines(self):
        v = replace(view(t=60), techs={'military': 1, 'civic': 0, 'commerce': 1, 'science': 2})
        self.assertIn('1:00 Ancient Age | Science 2, Commerce 1, Civic 0, Military 1 | food', self.text(v))

    def test_only_your_own_events(self):
        out = self.text(view(t=60, events=[died(5), event('died', id=6, who=1, name='Hoplites'),
                                           event('finished', 2001, who=1, name='Fort'),
                                           event('tech', name='Science 1', b=0),
                                           event('swapped', 7, name='Merchant'),
                                           event('trained', 8, name='Citizen', b=2000), died(8)]))
        self.assertIn('trained: 1 Citizen | lost: Citizen #5, Merchant #7, Citizen #8', out)
        for absent in ('Hoplites', 'Fort', 'researched'):
            self.assertNotIn(absent, out)

    def test_idle_lists(self):
        units = [unit(1), unit(2, idle=False, job='move', goal=(5, 5)), unit(3, type='Hoplites'),
                 unit(4, type='Hoplites'), unit(5, type='Bowmen', group='guard'),
                 unit(6, type='Scholar', military=False), unit(7, type='Hoplites', idle=False, job='inside')]
        buildings = [house(2001), house(2002, queued=2), house(2003, built=False), house(2004, 'Library'),
                     house(2005, 'Stable', queued=None), house(2006, 'Dock'), dict(house(2007, 'Sea Yard'), type_index=0x1B2),
                     house(2008, 'Anchorage')]
        out = self.text(view(t=60, units=units, buildings=buildings))
        self.assertEqual(out.split('\n')[2:], [
            'unfinished: Barracks #2003, nobody builds it',
            'Citizens 2: 1 moving, 1 idle',
            'Washington: moving to (5, 5) (1)',
            'idle Citizens 1: #1 at (10, 10), no free work',
            'idle military 3: 2 Hoplites near Washington (#3 4) | 1 Bowmen near Washington (#5)',
            'idle others 1: Scholar #6 at (10, 10)',
            'army 4: 1 Hoplites inside',
            'nothing queued: Barracks #2001, Dock #2006, Sea Yard #2007, Anchorage #2008'])

    def test_citizens_just_given_work_are_not_idle(self):
        def gather(*ids):
            return Said([plan.Want({'verb': 'gather', 'ids': list(ids), 'target': 2011}, {}, 'gather')])
        self.book.rules_on = {'work': {}}
        self.book.said = {'work': gather(1)}
        sent = order(1, 'build Farm', 'under way')
        sent.named = {2}
        self.book.orders = [sent]
        v = view(t=60, units=[unit(1), unit(2), unit(3)])
        out = self.text(v).split('\n')
        self.assertIn('1 idle | 1 city', out[1])
        self.assertIn('Citizens 3: 2 moving, 1 idle', out)
        self.assertIn('Washington: moving (2)', out)
        self.assertIn('idle Citizens 1: #3 at (10, 10), no free work', out)
        # a rule that did not run since keeps its last answer: it gave nobody work this time
        self.assertIn('Citizens 3: 3 idle', self.text(view(t=61, units=[unit(1), unit(2), unit(3)]), 2))
        self.book.said = {'work': gather(1, 2, 3)}
        out = self.text(view(t=62, units=[unit(1), unit(2), unit(3)]), 3)
        self.assertNotIn('idle Citizens', out)
        self.assertIn(' 0 idle | ', out)

    def test_a_merchant_just_sent_is_not_idle(self):
        self.book.rules_on = {'merchants': {}}
        self.book.said = {'merchants': Said([plan.Want({'verb': 'move', 'ids': [1], 'x': 60, 'y': 61}, {}, 'Merchant')])}
        out = self.text(view(t=60, units=[unit(1, type='Merchant'), unit(2, type='Merchant')]))
        self.assertIn('\nidle Merchants 1: #2 at (10, 10)\n', out)

    def test_a_full_army_leaves_its_buildings_empty(self):
        towns = [house(2001), house(2005, 'Stable'), house(2006, 'Dock')]
        self.book.rules_on = {'army': {'mix': {'Hoplites': 1}}}
        self.book.said = {'army': Said(word='3 of 12, short of food')}
        self.assertIn('nothing queued: Barracks #2001, Stable #2005, Dock #2006', self.text(view(t=60, buildings=towns)))
        self.book.said = {'army': Said()}
        self.assertIn('nothing queued: Dock #2006', self.text(view(t=61, buildings=towns)))
        self.book.said = {'army': Said(stuck='no building offers Bowmen now')}
        self.assertIn('nothing queued: Barracks #2001', self.text(view(t=62, buildings=towns)))
        self.book.rules_on, self.book.said = {'army': {}}, {}            # it has not run yet
        self.assertIn('nothing queued: Barracks #2001', self.text(view(t=63, buildings=towns)))

    def test_limit_counts_what_it_cuts(self):
        self.book.orders = [order(i, 'Barracks in Washington', 'failed', 'site blocked (3 spots tried)')
                            for i in range(1, 6)]
        out = self.text(view(t=60, events=[died(i) for i in range(100, 180)]))
        self.assertLessEqual(len(out), planreport.LIMIT)
        lines = out.split('\n')
        self.assertTrue(lines[0].startswith('REPORT 1,'))
        self.assertIn('pop 10/50', lines[1])
        for i in range(1, 6):
            self.assertIn('%d failed: Barracks in Washington, site blocked (3 spots tried)' % i, out)
        left = int(re.fullmatch(r'\((\d+) more left out\)', lines[-1]).group(1))
        shown = re.findall(r'Citizen #(\d+)', out)
        self.assertEqual(len(shown) + left, 80)
        self.assertEqual(shown, [str(i) for i in range(100, 100 + len(shown))])
        self.assertNotIn('#', self.text(view(t=120), 2))        # what was cut counts as told

    def test_failed_orders_alone_shorten_their_reasons(self):
        self.book.orders = [order(i, 'Barracks', 'failed', 'the site is blocked by ' + 'water ' * 20)
                            for i in range(1, 21)]
        out = self.text(view(t=60))
        self.assertLessEqual(len(out), planreport.LIMIT)
        for i in range(1, 21):
            self.assertIn('%d failed: Barracks' % i, out)
        self.assertNotIn('left out', out)
        self.assertEqual(set(re.findall(r'[a-z]*\.\.\.', out)) - {'water...', 'the...', 'by...'}, set())

    def test_failed_orders_that_cannot_fit_are_counted(self):
        self.book.orders = [order(i, 'Barracks in Washington', 'failed', 'gone') for i in range(1, 201)]
        out = self.text(view(t=60))
        self.assertLessEqual(len(out), planreport.LIMIT)
        left = int(re.search(r'\((\d+) more left out, \1 of them failed orders\)$', out).group(1))
        self.assertEqual(out.count(' failed: ') + left, 200)

    def test_full_has_everything(self):
        self.book.orders = [order(3, 'Farm', why='short 6 timber'), order(4, 'move to (1, 2)', 'under way'),
                            order(8, 'Mine', 'done'), order(9, 'Temple', 'failed', 'the builders died')]
        self.book.rules_on = {'budget': {'keep': {'food': 100}}, 'citizens': {'to': 30},
                              'custom': {'code': 'x' * 500}}
        self.book.said = {'citizens': Said(word='18 of 30')}
        v = self.see(view(t=180, units=[unit(14), unit(15, idle=False), unit(20, type='Hoplites')],
                          buildings=[house(2011, 'Farm'), house(2012, 'Farm', built=False), house(2016)],
                          events=[died(12)]))
        out = self.rep.full(5, v, self.book, ['order 8 was already done'])
        for part in ('FULL REPORT 5, 3:00\n3:00 Ancient Age', '\nchanged: order 8 was already done\n',
                     'rules: budget (keep {"food": 100}) | citizens (to 30): 18 of 30 | custom (code ...)\n',
                     'orders: 3 waiting: Farm, short 6 timber | 4 under way: move to (1, 2) | 9 failed: Temple, '
                     'the builders died\n',
                     'cities: Washington (20, 20)\n',
                     'buildings: Farm #2011 #2012 (unfinished); Barracks #2016\n',
                     'Citizens 2: 1 busy otherwise, 1 idle\n',
                     'Washington: busy otherwise (#15)\n', 'idle Citizens 1: #14 at (10, 10), no free work\n',
                     'idle military 1: 1 Hoplites near Washington (#20)\narmy 1: all idle'):
            self.assertIn(part, out)
        after = self.rep.text(6, v, self.book)
        self.assertIn('lost: Citizen #12', after)               # the full report does not take the events
        self.assertNotIn('Temple', after)                       # but what it listed is told
        self.assertNotIn('Mine', after)
        self.assertNotIn('18 of 30', after)

    def test_full_of_an_empty_match(self):
        v = view(t=0)
        v.cities = []
        out = self.rep.full(0, self.see(v), self.book, [])
        self.assertEqual(out.split('\n')[2:], ['rules: none', 'orders: none'])

    def test_full_limit(self):
        v = self.see(view(t=60, units=[unit(i) for i in range(2000)]))
        out = self.rep.full(1, v, self.book, [])
        self.assertLessEqual(len(out), planreport.FULL_LIMIT)
        self.assertGreater(len(out), planreport.FULL_LIMIT - 100)
        left = int(re.search(r'\((\d+) more left out\)$', out).group(1))
        idle = next(line for line in out.split('\n') if line.startswith('idle Citizens '))
        self.assertEqual(re.findall(r'#(\d+)', idle), [str(i) for i in range(2000 - left)])

    def test_counts_without_ids_in_the_report(self):
        units, buildings = test_roster.town()
        v = test_roster.view(units, buildings, t=60)
        out = self.text(v)
        for line in roster.lines(v, ids=False):
            self.assertIn(line, out.split('\n'))
        full = self.rep.full(2, v, self.book, [])
        for line in test_roster.EXAMPLE:
            self.assertIn(line, full.split('\n'))

    def test_the_roster_gives_way_before_orders_results(self):
        units, buildings = test_roster.town()
        self.book.orders = [order(i, 'Barracks in Washington', 'done') for i in range(1, 36)]
        out = self.text(test_roster.view(units, buildings, t=60))
        self.assertLessEqual(len(out), planreport.LIMIT)
        for i in range(1, 36):
            self.assertIn('%d done: Barracks' % i, out)
        self.assertIn('more left out', out)
        self.assertNotIn('Hoplites near Boston', out)             # what is at work is cut first
        self.assertIn('idle Citizens 1: #12 at (24, 58)', out)


class AsBeforeTest(Base):
    """The roster lines that stand as the last report wrote them are named in one line."""

    def town(self, t, **change):
        units, buildings = test_roster.town()
        return replace(test_roster.view(units, buildings, t=t), **change)

    def last(self, out):
        return next((line for line in out.split('\n') if line.startswith('as before: ')), '')

    def test_three_reports_of_the_same_view(self):
        first, second, third = (self.text(self.town(60 * n), n) for n in (1, 2, 3))
        roster_lines = roster.lines(self.town(60), ids=False)
        self.assertEqual(self.last(first), '')
        for line in roster_lines:
            self.assertIn(line, first.split('\n'))
        for out in (second, third):
            self.assertLess(len(out), len(first))
            self.assertEqual(self.last(out), 'as before: Citizens, Washington, Boston, idle Citizens, army')
            self.assertFalse(set(roster_lines) & set(out.split('\n')))
            self.assertIn('pop ', out.split('\n')[1])

    def test_only_the_city_that_changed_comes_back(self):
        self.text(self.town(60))
        v = self.town(120)
        v = replace(v, buildings=[dict(b, room=6) if b['type'] == 'Mine' else b for b in v.buildings])
        out = self.text(v, 2)
        self.assertIn('Boston: Mine 5 of 6', out.split('\n'))
        self.assertNotIn('\nWashington: ', out)
        self.assertEqual(self.last(out), 'as before: Citizens, Washington, idle Citizens, army')

    def test_a_line_that_is_gone_is_not_named_and_comes_back_whole(self):
        v = self.town(60)
        self.text(v)
        busy = replace(self.town(120), units=[u for u in v.units if u['job'] != 'idle'])
        out = self.text(busy, 2)
        self.assertNotIn('idle', self.last(out))
        self.assertNotIn('\nidle ', out)
        self.assertIn('\nidle Citizens 1: #12 at (24, 58)', self.text(self.town(180), 3))

    def test_the_report_after_a_full_one_is_whole(self):
        self.text(self.town(60))
        self.rep.full(2, self.see(self.town(90)), self.book, [])
        out = self.text(self.town(120), 3)
        self.assertEqual(self.last(out), '')
        for line in roster.lines(self.town(120), ids=False):
            self.assertIn(line, out.split('\n'))
        self.assertNotEqual(self.last(self.text(self.town(180), 4)), '')

    def test_what_the_limit_cut_is_written_the_next_time(self):
        self.book.orders = [order(i, 'Barracks in Washington', 'done') for i in range(1, 36)]
        first = self.text(self.town(60))
        self.assertIn('more left out', first)
        self.assertNotIn('Hoplites near Boston', first)
        second = self.text(self.town(120), 2)
        self.assertIn('Hoplites near Boston', second)
        self.assertNotIn('army', self.last(second))
        self.assertIn('idle', self.last(second))
        self.assertIn('army', self.last(self.text(self.town(180), 3)))

    def test_when_the_names_do_not_fit_the_lines_are_written_the_next_time(self):
        self.text(self.town(60))
        self.book.orders = [order(i, 'Barracks in Washington', 'failed', 'gone') for i in range(1, 201)]
        out = self.text(self.town(120), 2)
        self.assertLessEqual(len(out), planreport.LIMIT)
        self.assertEqual(self.last(out), '')
        self.assertRegex(out, r'\(\d+ more left out, \d+ of them failed orders\)$')
        out = self.text(self.town(180), 3)
        for line in roster.lines(self.town(180), ids=False):
            self.assertIn(line, out.split('\n'))

    def test_each_idle_class_is_a_line_of_its_own(self):
        soldiers = [unit(3, type='Hoplites'), unit(4, type='Hoplites')]
        self.text(view(t=60, units=[unit(1), *soldiers]))
        out = self.text(view(t=120, units=[unit(1), soldiers[0], dict(soldiers[1], idle=False, job='guard')]), 2)
        self.assertIn('\nidle military 1: 1 Hoplites near Washington (#3)\narmy 2: 1 Hoplites', out)
        self.assertEqual(self.last(out), 'as before: Citizens, idle Citizens')

    def test_nothing_but_names_is_nothing_new(self):
        v = view(t=60, units=[unit(1)])
        self.assertNotIn('nothing new', self.text(v))
        self.assertEqual(self.text(replace(v, t=120), 2).split('\n')[2:], ['as before: Citizens, idle Citizens', 'nothing new'])


if __name__ == '__main__':
    unittest.main()
