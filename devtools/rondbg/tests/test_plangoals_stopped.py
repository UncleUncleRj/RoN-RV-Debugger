"""Goals and the sites the agent stopped: nobody is sent to a paused one, and a cancelled one is not put up again."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import planreport  # noqa: E402
from _goal_fixtures import MINE, ORDER, GoalBase, cutters, mine, unit  # noqa: E402

THERE, ELSEWHERE = (18, 20), (26, 26)       # the tile of the site, and one more
MONEY = {'timber': 500}


class StoppedTest(GoalBase):
    """The order lacks metal, and a Mine stands half built: with the rule `work` off only the goal looks after it."""

    def setUp(self):
        super().setUp()
        self.ask.spots = {0: [THERE, ELSEWHERE]}

    def stop(self, verb):
        """The site's builder is there when the agent stops the work: [args] of that tick."""
        self.order({'verb': verb, 'target': MINE}, ORDER)
        builder = unit(1, idle=False, job='build', builds=(1, MINE))
        return [args for _owner, args in self.sends(self.match(units=[builder, *cutters(4, 2)], treasury=MONEY,
                                                               buildings=[mine(built=False)]))]

    def after(self, seconds, *buildings):
        """What the goal builds in each second from t 1, with the builder idle: [target or tile]."""
        return [args.get('target') or (args['x'], args['y']) for t in range(1, seconds + 1)
                for owner, args in self.sends(self.match(t=float(t), units=[unit(1), *cutters(4, 2)], treasury=MONEY,
                                                         buildings=buildings))
                if owner == 'goal work' and args['verb'] == 'build']

    def test_a_goal_leaves_what_was_paused_or_cancelled(self):
        first = self.stop('pause-build')
        self.assertEqual([a['verb'] for a in first], ['halt'])              # and nobody is sent in the same tick
        self.assertEqual(self.after(3, mine(built=False))[:1], [THERE])     # one more, which the game places
        self.setUp()
        first = self.stop('cancel-build')
        self.assertIn('disband', [a['verb'] for a in first])
        put_up = [(a['x'], a['y']) for a in first if a['verb'] == 'build']
        self.assertEqual(put_up + self.after(3), [ELSEWHERE])

    def test_neither_is_a_way_to_get_it(self):
        """Without another place for a Mine the order fails, however good the stopped site was."""
        for verb, left, spots in (('pause-build', [mine(built=False)], []), ('cancel-build', [], [THERE])):
            with self.subTest(verb):
                self.setUp()
                self.ask.spots = {0: spots}
                self.stop(verb)
                self.assertEqual(self.after(40, *left), [])
                self.assertEqual((self.book.orders[1].state, self.book.orders[1].why),
                                 ('failed', 'no way to get metal: no Market, no Mine and no site for one'))

    def test_a_site_it_sent_someone_to_is_not_told_as_left(self):
        self.order()
        v = self.match(units=cutters(4), treasury=MONEY, buildings=[mine(built=False)])
        reporter = planreport.Reporter()
        self.sends(v)
        reporter.note(v, self.book)
        self.assertNotIn('nobody builds it', reporter.text(1, v, self.book))


if __name__ == '__main__':
    unittest.main()
