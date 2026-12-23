"""planrun.py: when the runner's reports go out, over minutes of a match; the clock is the test's."""
import unittest
from unittest import mock

from test_planops import Case  # noqa: E402  (sets the path)
from test_plan import event  # noqa: E402

PLAY_CHECK = 'PLAY CHECK at %d:00: C4 6 Farms are empty'


class TimesTest(Case):
    def run_to(self, start, end, places=lambda t: ()):
        """[(t, its lines)] of the reports the agent gets at once, one step a second; places(t): the tiles hit then."""
        told = []
        for t in range(start, end + 1):
            self.at(t, events=[dict(event('attacked', id=1, b=7), a=1, x=x, y=x) for x in places(t)])
            lines = self.plan()
            if lines != 'pending':
                self.assertNotIn('OUT OF SYNC', lines[0])
                told.append((t, lines))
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

    def test_a_handshake_says_when_its_next_report_comes(self):
        self.shake()
        for args, said in (({'every': 60}, '4:56'), ({}, '4:57'), ({'every': 30}, '4:28')):
            with self.subTest(args):
                self.at(self.d._plan.view.t + (236 if not self.d._plan.view.t else 1))
                self.assertIn('the next report at %s' % said, self.plan(handshake=args)[1])
                self.assertEqual(self.d._plan.desk.next_due, self.d._plan.view.t + self.d._plan.desk.every)

    def test_the_play_check_keeps_its_own_times(self):
        """Every two minutes from 1:00, whatever put the reports off: an early one of its own tells it."""
        due = [60, 180, 300]

        def check():
            t = self.d._plan._t
            return PLAY_CHECK % (due.pop(0) // 60) if due and t >= due[0] else None
        self.shake()
        with mock.patch.object(self.d, '_play_check_wake', check):
            told = self.run_to(1, 330, lambda t: (22,) if t == 40 else ())
        self.assertEqual([(t, minute) for t, lines in told for minute in (1, 3, 5) if PLAY_CHECK % minute in
                          '\n'.join(lines)], [(70, 1), (190, 3), (310, 5)])


if __name__ == '__main__':
    unittest.main()
