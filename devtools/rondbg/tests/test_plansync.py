"""plansync.py: the published reports, the runner's stamp, the wait and the out-of-sync test."""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plansync  # noqa: E402


class Clock:
    """A wall clock the test moves; `step` moves it on by itself at every read."""

    def __init__(self):
        self.wall = 1000.0
        self.step = 0.0

    def __call__(self):
        self.wall += self.step
        return self.wall


def never():
    return False


class DeskTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.desk = plansync.Desk(self.clock)

    def take(self):
        return self.desk.collect(0, never)

    def test_times_count_from_the_agents_word(self):
        self.desk.set_every(60, 7)
        self.assertEqual(self.desk.next_due, 67)
        self.assertFalse(self.desk.due(66.9))
        self.assertTrue(self.desk.due(67))
        self.assertEqual(self.desk.publish('a', 68, False), 1)
        self.assertEqual(self.desk.next_due, 127)
        self.assertEqual(self.desk.number, 1)
        self.desk.publish('late', 300, False)
        self.assertEqual(self.desk.next_due, 307)

    def test_default_times_start_at_the_first_stamp(self):
        self.desk.stamp(130, False)
        self.assertEqual(self.desk.next_due, 190)
        self.desk.stamp(195, False)
        self.assertEqual(self.desk.next_due, 190)

    def test_an_early_report_puts_the_next_one_off(self):
        self.desk.set_every(60, 0)
        self.desk.publish('at 3:00', 180, False)
        self.assertEqual(self.desk.next_due, 240)
        self.desk.publish('attack', 236, True)
        self.assertEqual(self.desk.next_due, 296)
        self.desk.publish('at 4:56', 296, False)
        self.assertEqual(self.desk.next_due, 356)       # and not 5:00

    def test_put_off_never_brings_the_next_one_nearer(self):
        self.desk.set_every(60, 100)
        self.desk.put_off(90)
        self.assertEqual(self.desk.next_due, 160)
        self.desk.put_off(110)
        self.assertEqual(self.desk.next_due, 170)

    def test_a_run_of_early_ones_gives_no_late_line_and_the_regular_one_is_on_time(self):
        for every in (10, 60):
            with self.subTest(every):
                self.setUp()
                self.desk.set_every(every, 0)
                due = 0
                for start in (0, 9 + every):
                    for t in (start + 1, start + 5, start + 9):
                        self.desk.stamp(t, False)
                        self.assertFalse(self.desk.due(t))
                        self.desk.publish('early', t, True)
                        self.assertEqual(self.take()['kind'], 'report')
                        self.assertEqual(self.take()['kind'], 'pending')
                        due = t + every
                        self.assertEqual(self.desk.next_due, due)
                    self.desk.stamp(due, False)
                    self.assertTrue(self.desk.due(due))
                    self.desk.publish('regular', due, False)
                    self.assertEqual((self.take()['texts'], self.desk.next_due), (['regular'], due + every))

    def test_now_publishes_early_and_collects(self):
        self.desk.set_every(60, 0)
        self.assertEqual(self.desk.now('a', 31), {'kind': 'report', 'numbers': [1], 'texts': ['a']})
        self.assertEqual(self.desk.next_due, 91)

    def test_two_missed_come_together(self):
        self.desk.set_every(60, 0)
        self.desk.publish('a', 60, False)
        self.desk.publish('b', 120, False)
        self.desk.stamp(125, False)
        self.assertEqual(self.take(), {'kind': 'report', 'numbers': [1, 2], 'texts': ['a', 'b']})
        self.assertEqual(self.take(), {'kind': 'pending'})

    def test_only_the_last_reports_are_kept(self):
        for i in range(plansync.KEEP + 3):
            self.desk.publish(str(i), 60.0 * i, False)
        self.assertEqual(self.take()['numbers'], list(range(4, plansync.KEEP + 4)))

    def test_late_report(self):
        self.desk.set_every(60, 0)
        self.desk.stamp(63, False)
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.desk.stamp(64, False)
        late = {'kind': 'late', 'line': 'OUT OF SYNC: report 1 was due at 1:00; none yet'}
        self.assertEqual(self.take(), late)
        self.assertEqual(self.take(), late)
        self.desk.publish('a', 65, False)
        self.assertEqual(self.take()['numbers'], [1])

    def test_late_report_gives_the_trouble(self):
        self.desk.set_every(60, 0)
        self.desk.stamp(64, False, 'the game does not answer')
        self.assertEqual(self.take()['line'],
                         'OUT OF SYNC: report 1 was due at 1:00; none yet (the game does not answer)')

    def test_stale_stamp(self):
        self.desk.set_every(60, 0)
        self.desk.publish('a', 60, False)
        self.take()
        self.desk.stamp(70, False)
        self.clock.wall += 6
        self.assertEqual(self.take(), {
            'kind': 'late',
            'line': 'OUT OF SYNC: report 2 was due at 2:00; the last is 1, from 1:00 (the runner stopped)'})
        self.desk.stamp(70, False, 'the game does not answer')
        self.clock.wall += 6
        self.assertTrue(self.take()['line'].endswith('from 1:00 (the game does not answer)'))

    def test_no_stamp_is_given_time_from_the_first_wait(self):
        self.clock.wall += 100
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.clock.wall += 4
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.clock.wall += 2
        self.assertEqual(self.take()['line'],
                         'OUT OF SYNC: report 1 was due at 1:00; none yet (the runner stopped)')
        self.desk.reset('a new match')
        self.clock.wall += 100
        self.take()
        self.assertEqual(self.take(), {'kind': 'pending'})

    def test_no_stamp_goes_late_across_short_waits(self):
        self.clock.wall += 100
        self.clock.step = 0.5
        start = self.clock.wall
        for _ in range(10):
            got = self.desk.collect(2, never)
            if got['kind'] != 'pending':
                break
        self.assertEqual(got['kind'], 'late')
        self.assertTrue(5 < self.clock.wall - start < 9, self.clock.wall - start)

    def stamps(self, seconds, *args):
        for _ in range(seconds):
            self.clock.wall += 1
            self.desk.stamp(*args)

    def test_lasting_trouble_is_out_of_sync(self):
        self.desk.set_every(60, 0)
        self.stamps(5, 45, False, 'the game does not answer')
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.stamps(2, 45, False, 'the game does not answer')
        self.assertEqual(self.take(), {
            'kind': 'late',
            'line': 'OUT OF SYNC: report 1 was due at 1:00; none yet (the game does not answer)'})

    def test_a_good_stamp_clears_the_trouble(self):
        self.desk.set_every(60, 0)
        self.stamps(4, 45, False, 'the game does not answer')
        self.stamps(1, 45, False)
        self.stamps(4, 45, False, 'the game does not answer')
        self.assertEqual(self.take(), {'kind': 'pending'})

    def test_stale_is_found_while_asleep(self):
        desk = plansync.Desk()
        stale = plansync.STALE_S
        plansync.STALE_S = 0.2
        try:
            desk.stamp(1, False)
            start = time.time()
            self.assertEqual(desk.collect(10, never)['kind'], 'late')
            self.assertLess(time.time() - start, 1.0)
        finally:
            plansync.STALE_S = stale

    def test_pause_is_not_out_of_sync(self):
        self.desk.set_every(60, 0)
        for _ in range(600):
            self.clock.wall += 1
            self.desk.stamp(45, True)
        self.assertEqual(self.take(), {'kind': 'pending'})

    def test_wait_ends_as_pending(self):
        self.desk.stamp(1, False)
        self.clock.step = 1.0
        self.assertEqual(self.desk.collect(3, never), {'kind': 'pending'})

    def test_stop_ends_at_once_and_keeps_the_reports(self):
        self.desk.publish('a', 60, False)
        self.assertEqual(self.desk.collect(30, lambda: True), {'kind': 'pending'})
        self.assertEqual(self.take()['numbers'], [1])

    def sleeper(self):
        got = []
        self.desk.stamp(1, False)
        thread = threading.Thread(target=lambda: got.append(self.desk.collect(30, never)), daemon=True)
        thread.start()
        time.sleep(0.05)
        return thread, got

    def test_publish_ends_a_sleeping_collect(self):
        thread, got = self.sleeper()
        self.desk.publish('a', 60, False)
        thread.join(1)
        self.assertEqual(got, [{'kind': 'report', 'numbers': [1], 'texts': ['a']}])

    def test_reset_ends_a_sleeping_collect(self):
        thread, got = self.sleeper()
        self.desk.reset('a new match')
        thread.join(1)
        self.assertEqual(got, [{'kind': 'reset', 'line': 'a new match'}])

    def test_reset_with_two_sleepers_tells_one_and_leaves_the_other_waiting(self):
        got = []
        self.desk.stamp(1, False)
        stop = threading.Event()
        threads = [threading.Thread(target=lambda: got.append(self.desk.collect(30, stop.is_set)), daemon=True)
                   for _ in range(2)]
        for thread in threads:
            thread.start()
        time.sleep(0.05)
        self.desk.reset('a new match')
        time.sleep(0.25)
        self.assertEqual(got, [{'kind': 'reset', 'line': 'a new match'}])
        stop.set()
        for thread in threads:
            thread.join(1)
        self.assertEqual(got[1:], [{'kind': 'pending'}])

    def test_reset_starts_over_and_is_told_once(self):
        self.desk.set_every(30, 0)
        self.desk.publish('old', 30, False)
        self.clock.wall += 100
        self.desk.reset('a new match')
        self.assertEqual(self.take(), {'kind': 'reset', 'line': 'a new match'})
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.assertEqual(self.desk.number, 0)
        self.desk.stamp(1, False)
        self.assertEqual(self.desk.next_due, 61)
        self.assertEqual(self.desk.publish('new', 61, False), 1)

    def test_a_batch_is_kept_until_its_call_is_known_to_have_arrived(self):
        for n in (1, 2):
            self.desk.publish('r%d' % n, n, True)
        self.assertEqual(self.desk.collect(0, never, 5)['texts'], ['r1', 'r2'])
        self.assertEqual(self.desk.unhanded, 0)
        self.desk.publish('r3', 3, True)
        self.desk.settle(4, 6)                                     # an older answer came through, that one did not
        self.assertEqual(self.desk.collect(0, never, 6)['texts'], ['r1', 'r2', 'r3'])
        self.desk.settle(6, 7)
        self.assertEqual(self.desk.collect(0, never, 7)['kind'], 'pending')
        self.desk.settle(None, 8)                               # nothing was handed over since
        self.assertEqual(self.desk.unhanded, 0)

    def test_only_the_last_call_takes_reports(self):
        self.desk.publish('r1', 1, True)
        self.desk.settle(None, 5)
        self.desk.settle(None, 6)
        self.assertEqual(self.desk.now('r2', 2, 5)['kind'], 'pending')
        self.assertEqual(self.desk.now('r3', 2, 5, discard=True)['kind'], 'pending')
        self.assertEqual(self.desk.collect(0, never, 5)['kind'], 'pending')
        self.assertEqual(self.desk.drain(5), [])
        self.assertEqual(self.desk.collect(0, never, 6)['texts'], ['r1', 'r2', 'r3'])
        self.desk.settle(None, 5)                               # comes late: call 6 has them
        self.assertEqual(self.desk.unhanded, 0)
        self.desk.publish('r4', 3, True)
        self.assertEqual(self.desk.collect(0, never, 6)['kind'], 'pending')     # one answer ends a call
        self.desk.settle(None, 7)
        self.assertEqual(self.desk.now('r5', 4, 7)['texts'], ['r1', 'r2', 'r3', 'r4', 'r5'])
        self.desk.settle(7, 8)
        self.desk.publish('r6', 5, True)
        self.assertEqual(self.desk.now('r7', 6, 8, discard=True)['texts'], ['r7'])

    def test_a_lost_batch_outlives_the_match(self):
        self.desk.publish('r1', 1, True)
        self.desk.collect(0, never, 5)
        self.desk.reset('over')
        self.desk.settle(None, 6)
        self.assertEqual(self.desk.drain(6), ['r1'])
        self.desk.settle(6, 7)
        self.assertEqual(self.desk.drain(7), [])

    def answered(self, t, call, quiet=True):
        """The report published on time at t goes out with `call`, and the next call answers it: the next sync time."""
        self.assertTrue(self.desk.due(t))
        self.desk.stamp(t, False)
        self.desk.publish('on time', t, False)
        self.assertEqual(self.desk.next_due, t + self.desk.every)       # an answer puts it off, not the report
        self.assertEqual(self.desk.collect(0, never, call)['kind'], 'report')
        self.desk.settle(call, call + 1, quiet)
        return self.desk.next_due

    def quiet_twice(self):
        """Reports at 60 and 180, both answered quietly: the next one is due at 360."""
        self.setUp()
        self.desk.set_every(60, 0)
        self.assertEqual([self.answered(60, 1), self.answered(180, 2)], [180, 360])

    def test_quiet_answers_stretch_the_gap_to_three_times(self):
        self.quiet_twice()
        self.assertEqual(self.desk.quiet, 180)
        self.assertEqual([self.answered(360, 3), self.answered(540, 4)], [540, 720])

    def test_the_stretched_gap_stays_under_the_longest(self):
        for every, gaps in ((120, [240, 300, 300]), (300, [300, 300])):
            with self.subTest(every):
                self.setUp()
                self.desk.set_every(every, 0)
                t = every
                for call, gap in enumerate(gaps, 1):
                    self.assertEqual(self.answered(t, call) - t, gap)
                    self.assertEqual(self.desk.quiet, gap if gap > every else 0)
                    t += gap

    def test_a_call_with_something_for_the_plan_ends_the_streak(self):
        self.quiet_twice()
        self.assertEqual(self.answered(360, 3, quiet=False), 420)
        self.assertEqual(self.desk.quiet, 0)
        self.assertEqual(self.answered(420, 4), 540)                # from one again

    def test_such_a_call_within_the_gap_brings_the_next_one_nearer(self):
        self.quiet_twice()
        self.desk.stamp(200, False)
        self.desk.settle(None, 4)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (240, 0))

    def test_and_after_the_plain_time_it_is_due_at_once_not_late(self):
        self.quiet_twice()
        self.desk.stamp(300, False)
        self.desk.settle(None, 4)
        self.assertEqual(self.desk.next_due, 300)
        self.assertEqual(self.take(), {'kind': 'pending'})

    def test_an_early_report_ends_the_streak(self):
        for t in (200, 300, 359):
            with self.subTest(t):
                self.quiet_twice()
                self.desk.stamp(t, False)
                self.desk.publish('attack', t, True)
                self.assertEqual((self.desk.next_due, self.desk.quiet), (t + 60, 0))
                self.assertEqual(self.desk.collect(0, never, 3)['texts'], ['attack'])       # at once
                self.desk.settle(3, 4, True)                        # and a quiet answer to it counts for nothing
                self.assertEqual(self.desk.next_due, t + 60)
                self.assertEqual(self.answered(t + 60, 4), t + 180)

    def test_sync_times_a_resync_and_a_new_match_end_the_streak(self):
        self.quiet_twice()
        self.desk.set_every(30, 200)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (230, 0))
        self.quiet_twice()
        self.desk.put_off(200)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (260, 0))
        self.quiet_twice()
        self.desk.reset('a new match')
        self.assertEqual((self.desk.next_due, self.desk.quiet), (60, 0))

    def test_one_report_counts_once_and_only_when_it_arrived(self):
        self.desk.set_every(60, 0)
        self.assertEqual(self.answered(60, 1), 180)
        self.desk.settle(None, 3, True)
        self.assertEqual(self.desk.next_due, 180)
        self.desk.publish('b', 180, False)
        self.desk.collect(0, never, 3)
        self.desk.settle(1, 4, True)                                # the answer of call 3 was lost
        self.assertEqual((self.desk.next_due, self.desk.unhanded), (240, 1))
        self.desk.collect(0, never, 4)
        self.desk.settle(4, 5, True)
        self.assertEqual(self.desk.next_due, 360)

    def test_an_order_outside_plan_is_no_quiet_answer(self):
        self.desk.set_every(60, 0)
        self.desk.publish('a', 60, False)
        self.desk.collect(0, never, 1)
        self.desk.acted()                       # a program's order between the report and the empty call
        self.desk.settle(1, 2, True)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (120, 0))
        self.quiet_twice()
        self.desk.acted()
        self.assertEqual(self.desk.quiet, 0)

    def test_a_quiet_answer_to_an_early_report_that_came_meanwhile(self):
        self.desk.set_every(60, 0)
        self.desk.publish('a', 60, False)
        self.desk.collect(0, never, 1)
        self.desk.publish('attack', 62, True)
        self.desk.settle(1, 2, True)
        self.assertEqual(self.desk.next_due, 122)

    def test_a_slow_quiet_agent_gets_the_later_times_too(self):
        """The next report waits already when it answers: the streak grows, and no time comes nearer."""
        self.desk.set_every(60, 0)
        self.desk.publish('a', 60, False)
        self.desk.collect(0, never, 1)
        self.desk.publish('b', 120, False)
        self.desk.settle(1, 2, True)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (180, 0))
        self.desk.collect(0, never, 2)
        self.desk.settle(2, 3, True)
        self.assertEqual((self.desk.next_due, self.desk.quiet), (300, 180))

    def test_a_quiet_call_after_the_match(self):
        self.desk.publish('r1', 60, False)
        self.desk.collect(0, never, 5)
        self.desk.reset('over')
        self.desk.settle(None, 6, True)
        self.assertEqual(self.desk.drain(6), ['r1'])
        self.desk.settle(6, 7, True)
        self.assertEqual(self.desk.next_due, 60)

    def test_bounds(self):
        for bad in (9.9, 301, 0, -60, float('nan')):
            with self.assertRaises(ValueError):
                self.desk.set_every(bad, 0)
        self.desk.set_every(10, 0)
        self.desk.set_every(300, 0)
        self.assertEqual(self.desk.next_due, 300)


if __name__ == '__main__':
    unittest.main()
