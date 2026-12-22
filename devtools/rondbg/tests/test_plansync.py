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

    def test_times_are_multiples(self):
        self.desk.set_every(60, 7)
        self.assertEqual(self.desk.next_due, 60)
        self.assertFalse(self.desk.due(59.9))
        self.assertTrue(self.desk.due(60))
        self.assertEqual(self.desk.publish('a', 61, False), 1)
        self.assertEqual(self.desk.next_due, 120)
        self.assertEqual(self.desk.number, 1)

    def test_default_times_start_at_the_first_stamp(self):
        self.desk.stamp(130, False)
        self.assertEqual(self.desk.next_due, 180)
        self.desk.stamp(185, False)
        self.assertEqual(self.desk.next_due, 180)

    def test_early_keeps_the_times(self):
        self.desk.set_every(60, 0)
        self.desk.publish('attack', 31, True)
        self.assertEqual(self.desk.next_due, 60)

    def test_now_publishes_early_and_collects(self):
        self.desk.set_every(60, 0)
        self.assertEqual(self.desk.now('a', 31), {'kind': 'report', 'numbers': [1], 'texts': ['a']})
        self.assertEqual(self.desk.next_due, 60)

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

    def test_no_stamp_is_given_time(self):
        self.clock.wall += 4
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.clock.wall += 2
        self.assertEqual(self.take()['line'],
                         'OUT OF SYNC: report 1 was due at 1:00; none yet (the runner stopped)')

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

    def test_reset_starts_over_and_is_told_once(self):
        self.desk.set_every(30, 0)
        self.desk.publish('old', 30, False)
        self.clock.wall += 100
        self.desk.reset('a new match')
        self.assertEqual(self.take(), {'kind': 'reset', 'line': 'a new match'})
        self.assertEqual(self.take(), {'kind': 'pending'})
        self.assertEqual(self.desk.number, 0)
        self.desk.stamp(1, False)
        self.assertEqual(self.desk.next_due, 60)
        self.assertEqual(self.desk.publish('new', 60, False), 1)

    def test_bounds(self):
        for bad in (9.9, 301, 0, -60, float('nan')):
            with self.assertRaises(ValueError):
                self.desk.set_every(bad, 0)
        self.desk.set_every(10, 0)
        self.desk.set_every(300, 0)
        self.assertEqual(self.desk.next_due, 300)


if __name__ == '__main__':
    unittest.main()
