"""planrun.py: when the runner's reports go out, over minutes of a match; the clock is the test's."""
import unittest
from unittest import mock

from test_planops import Case  # noqa: E402  (sets the path)
from test_plan import event  # noqa: E402

PLAY_CHECK = 'PLAY CHECK at %d:00: C4 6 Farms are empty'


class TimesTest(Case):
    def run_to(self, start, end, places=lambda t: (), quiet=False):
        """[(t, its lines)] of the reports the agent gets at once, one step a second; places(t): the tiles hit then.
        quiet: it answers each with nothing for the plan."""
        told, more = [], {}
        for t in range(start, end + 1):
            self.at(t, events=[dict(event('attacked', id=1, b=7), a=1, x=x, y=x) for x in places(t)])
            lines, more = self.plan(**more), {}
            if lines != 'pending':
                self.assertNotIn('OUT OF SYNC', lines[0])
                told.append((t, lines))
                more = {} if quiet else {'hold': False}
        return told

    def test_a_siege_of_five_minutes(self):
        self.shake()
        told = self.run_to(1, 330, lambda t: (22,) if t >= 20 else ())
        self.assertEqual([(t, bool(self.why(lines))) for t, lines in told],
                         [(20, True), (80, False), (140, False), (200, False), (260, False), (320, False)])
        for _t, lines in told:                              # the regular ones carry it
            self.assertIn('Washington under attack', '\n'.join(lines))

    def test_a_siege_between_long_sync_times_wakes_once_a_minute(self):
        self.plan(handshake={'every': 300})
        told = self.run_to(1, 200, lambda t: (22,) if t >= 20 else ())
        self.assertEqual([(t, bool(self.why(lines))) for t, lines in told], [(20, True), (80, True), (140, True), (200, True)])

    def test_an_attack_elsewhere_meanwhile_wakes_at_once(self):
        self.shake()
        told = self.run_to(1, 60, lambda t: (22, 90) if t >= 45 else (22,) if t >= 20 else ())
        self.assertEqual([t for t, _lines in told], [20, 45])
        self.assertIn('at (90, 90)', self.why(told[1][1]))

    def test_an_early_report_puts_the_next_one_off(self):
        self.shake()
        told = self.run_to(1, 360, lambda t: (22,) if t == 236 else ())
        self.assertEqual([(t, bool(self.why(lines))) for t, lines in told],
                         [(60, False), (120, False), (180, False), (236, True), (296, False), (356, False)])

    def test_quiet_answers_put_the_reports_off(self):
        self.shake()
        told = self.run_to(1, 600, quiet=True)
        self.assertEqual([t for t, _lines in told], [60, 180, 360, 540])
        self.assertEqual([lines[0] for _t, lines in told], [
            'REPORT 2, 0:00 to 1:00',
            'REPORT 3, 1:00 to 3:00, quiet: every 120 s until something happens or you give orders',
            'REPORT 4, 3:00 to 6:00, quiet: every 180 s until something happens or you give orders',
            'REPORT 5, 6:00 to 9:00, quiet: every 180 s until something happens or you give orders'])

    def test_an_attack_in_a_quiet_gap_wakes_at_once_and_ends_it(self):
        self.shake()
        told = self.run_to(1, 480, lambda t: (22,) if t == 236 else (), quiet=True)
        self.assertEqual([(t, bool(self.why(lines))) for t, lines in told],
                         [(60, False), (180, False), (236, True), (296, False), (416, False)])
        self.assertNotIn('quiet', told[3][1][0])
        self.assertIn('quiet: every 120 s', told[4][1][0])

    def test_a_siege_answered_quietly_still_costs_a_report_a_minute(self):
        self.shake()
        told = self.run_to(1, 330, lambda t: (22,) if t >= 20 else (), quiet=True)
        self.assertEqual([t for t, _lines in told], [20, 80, 140, 200, 260, 320])

    def test_the_quiet_sync_also_holds_while_the_match_is_not_read(self):
        self.shake()
        with mock.patch.object(self.d, '_plan_blind', lambda: True):
            told = self.run_to(1, 200, quiet=True)
        self.assertEqual([t for t, _lines in told], [60, 180])
        self.assertTrue(told[1][1][0].endswith(', quiet: every 120 s until something happens or you give orders'))

    def test_a_handshake_says_when_its_next_report_comes(self):
        self.shake()
        for args, said in (({'every': 60}, '4:56'), ({}, '4:57'), ({'every': 30}, '4:28')):
            with self.subTest(args):
                self.at(self.d._plan.view.t + (236 if not self.d._plan.view.t else 1))
                self.assertIn('the next report at %s' % said, self.plan(handshake=args)[1])
                self.assertEqual(self.d._plan.desk.next_due, self.d._plan.view.t + self.d._plan.desk.every)

    def test_the_play_check_keeps_its_own_times(self):
        """Every two minutes from 1:00, whatever put the reports off: an early one of its own tells it."""
        for quiet in (False, True):
            with self.subTest(quiet=quiet):
                due = [60, 180, 300]

                def check():
                    t = self.d._plan._t
                    return PLAY_CHECK % (due.pop(0) // 60) if due and t >= due[0] else None
                self.g.rpc.now['frame'] = 0
                self.d._plan = None
                self.shake()
                with mock.patch.object(self.d, '_play_check_wake', check):
                    told = self.run_to(1, 330, lambda t: (22,) if t == 40 else (), quiet)
                self.assertEqual([(t, minute) for t, lines in told for minute in (1, 3, 5) if PLAY_CHECK % minute in
                                  '\n'.join(lines)], [(70, 1), (190, 3), (310, 5)])


if __name__ == '__main__':
    unittest.main()
