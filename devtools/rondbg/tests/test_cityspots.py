"""Where the next city goes: cityspots.py's ranking, and `sites`, an order and the plan asking for it."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_state  # noqa: F401,E402
import cityspots  # noqa: E402
import planask  # noqa: E402
import tiles  # noqa: E402
from _order_fixtures import FakeGame, ME, daemon  # noqa: E402
from daemon import Daemon  # noqa: E402

TREE, MOUNTAIN, WATER = 0x30, 0x2, 0x20
SIZE = (240, 240)
HOME = {'who': ME - 1, 'index': 0, 'name': 'Athens', 'tx': 100, 'ty': 100, 'radius': 20}
RIVAL = {'who': ME, 'index': 0, 'name': 'Amsterdam', 'tx': 200, 'ty': 200, 'radius': 20}


def land(x, y):
    """A forest in the west, a mountain in the north-west, water in the east."""
    if x > 130:
        return WATER
    if 30 <= x <= 45 and 95 <= y <= 125:
        return TREE
    return MOUNTAIN if 30 <= x <= 50 and 70 <= y <= 85 else 0


def grounds(free, own):
    return {t: cityspots.ground(land(*t)) for t in cityspots.looked_at(free, own, SIZE)}


class RankTest(unittest.TestCase):
    def test_the_ground_asked_about(self):
        past = cityspots.candidates([HOME], SIZE)
        self.assertTrue(all(cityspots.NEAREST <= d <= cityspots.FARTHEST for d in past.values()))
        self.assertTrue(all(x % cityspots.GRID == y % cityspots.GRID == 0 for x, y in past))
        self.assertLess(len(past), 1000)
        second = dict(HOME, index=1, tx=150)
        both = cityspots.candidates([HOME, second], SIZE)
        self.assertNotIn((140, 100), both)                  # far enough from Athens, inside the second city
        self.assertIn((140, 100), past)

    def test_forest_mountain_and_open_ground_win(self):
        free = [(56, 96), (100, 148), (144, 100)]
        past = cityspots.candidates([HOME], SIZE)
        got = cityspots.rank(free, past, grounds(free, [HOME]), [HOME])
        self.assertEqual([s['tile'] for s in got], [(56, 96), (100, 148), (144, 100)])
        self.assertGreater(got[0]['holds']['forest'], 100)
        self.assertGreater(got[0]['holds']['mountain'], 60)
        self.assertRegex(cityspots.says(got[1]), r'^no forest, no mountain, open ground \d+$')

    def test_the_nearer_of_two_alike(self):
        free = [(100, 164), (100, 140)]
        past = cityspots.candidates([HOME], SIZE)
        self.assertEqual(cityspots.rank(free, past, {}, [HOME])[0]['tile'], (100, 140))


class SitesGame(FakeGame):
    free = {(56, 96), (100, 148)}

    def job(self, kind, args, deadline_ms):
        self.jobs.append((kind, args))
        if kind == 'sites':
            return {'codes': [0 if tuple(t) in self.free else 0x14 for t in args['tiles']]}
        return super().job(kind, args, deadline_ms)


class SitesTest(unittest.TestCase):
    def setUp(self):
        self.g = SitesGame()
        self.d = daemon(self.g)
        self.addCleanup(lambda: [p.stop() for p in self.d._patches])
        self.g.read, self.g.base = (lambda a, n: b''), 0x400000
        self.known = None
        world = {'tiles_x': SIZE[0], 'tiles_y': SIZE[1]}
        sight = lambda g, me, objects, want, bounds: (          # noqa: E731
            {}, {t: t[0] >= 60 for t in want}, {}, None)
        for p in (mock.patch.object(Daemon, '_site_world', lambda self, g, me: (world, [dict(HOME), dict(RIVAL)])),
                  mock.patch.object(tiles, 'mask_box', lambda r, w, *box: land),
                  mock.patch.object(Daemon, 'build_type_index', lambda self, g, name: 0x19E),
                  mock.patch.object(Daemon, '_filtered', lambda self: self_.filtered),
                  mock.patch('sight.check_all', sight),
                  mock.patch.object(Daemon, 'type_name', lambda self, g, i, shown=True: 'Small City')):
            p.start()
            self.addCleanup(p.stop)
        self_ = self
        self.filtered = False

    def test_sites_needs_no_tile_for_a_city(self):
        rep = self.d.handle({'op': 'sites', 'args': {'type': 'Small City'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        self.assertEqual(rep['data']['sites'][0]['tile'], [56, 96])
        self.assertIn('(56, 96): 44 from your nearest city; its circle: forest', '\n'.join(rep['data']['lines']))
        self.assertTrue(all(len(a['tiles']) <= 600 for k, a in self.g.jobs if k == 'sites'))

    def test_what_is_not_explored_does_not_count(self):
        self.filtered = True
        rep = self.d.handle({'op': 'sites', 'args': {'type': 'Small City'}})
        self.assertEqual({s['holds']['forest'] for s in rep['data']['sites']}, {0})

    def test_an_order_without_a_tile_takes_the_best_spot(self):
        with mock.patch.object(Daemon, 'order_type_index', lambda self, g, name, kind: 0x19E), \
                mock.patch('_order_fixtures.FakeWorld.type_index', lambda self, name, kind: 0x19E):
            rep = self.d.handle({'op': 'order', 'args': {'verb': 'build', 'ids': '3', 'type': 'Small City'}})
        self.assertTrue(rep['ok'], rep.get('error'))
        order = [a for k, a in self.g.jobs if k == 'order'][0]
        self.assertEqual(order['args'][:2], [56 * 192 + 96, 96 * 192 + 96])

    def test_no_room_says_why(self):
        self.g.free = set()
        rep = self.d.handle({'op': 'sites', 'args': {'type': 'Small City'}})
        self.assertIn('no room: BLOCKED_CITY_DISTANCE', '\n'.join(rep['data']['lines']))

    def test_the_plan_asks_once_and_passes_over_what_was_refused(self):
        ask = planask.GameAsk(self.d)
        with mock.patch.object(planask.GameAsk, 'resolve', lambda self, name, verb: 0x19E), \
                mock.patch.object(planask, 'direct', mock.MagicMock()) as near, \
                mock.patch.object(planask.GameAsk, '_now_playing', lambda self: (self_.g, 1)):
            self_ = self
            near.return_value.__enter__.return_value = self.g
            self.assertEqual(ask.site('Small City', None), (56, 96))
            self.assertEqual(ask.site('Small City', None, skip=((57, 97),)), (100, 148))
            self.assertIsNone(ask.site('Small City', None, skip=((56, 96), (100, 148))))
        self.assertEqual(len([k for k, _a in self.g.jobs if k == 'sites']), 2)      # one question, in two jobs


if __name__ == '__main__':
    unittest.main()
