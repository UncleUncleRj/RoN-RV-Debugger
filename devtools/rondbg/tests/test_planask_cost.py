"""What a tick of the plan costs the game: the calls to it that one step of the runner makes late in a match, with the
whole pack on. The rules and the Book are the real ones, and so is GameAsk with the daemon's reads under it, down to
the game's jobs; the match is test_plansoak_all's, made large. The game counts what it is asked. A call of the Frida
script takes about half a millisecond at best, and the tick holds the lock direct orders wait for."""
import collections
import statistics
import struct
import time
import unittest
from unittest import mock

import test_plansoak_all as soak  # noqa: E402  (sets the path)
from _order_fixtures import daemon  # noqa: E402
import buttons  # noqa: E402
import dumpwriter  # noqa: E402
import planrun  # noqa: E402
import planrules  # noqa: E402
from _pack_fixtures import BUILDINGS, ROOTS, TECHS, UNITS, unit  # noqa: E402
from daemon import Daemon  # noqa: E402
from ordertables import BUILD_LAST, RES_NAMES, UNIT_FIRST, UNIT_LAST  # noqa: E402
from orderwords import WHY  # noqa: E402

KINDS = ('Barracks', 'Farm', 'University', 'Market', 'Temple', 'Library', 'Tower')
TYPES = 900                                     # how many types the game has
SEAT_READS = 4                                  # reads of Daemon._seat
MOST = 80                                       # calls to the game in one step
USUAL = 25                                      # and in most of them
SECONDS = 60


class Late(soak.Match):
    """195 units and 53 buildings in two cities; everything pays."""

    def __init__(self):
        super().__init__()
        for i in range(50):
            self.put(KINDS[i % len(KINDS)], 10 + i, 10, i % 2)
        for i in range(5, 196):
            u = unit(i, 'Citizen' if i % 2 else 'Umpakati')
            u.update(idle=False, job='gather' if i % 2 else 'other', at=2002 if i % 2 else None)
            self.units[i] = u
        self.next_unit, self.pop_cap = 196, 260


class LateGame:
    """The running game: its status, its memory and its jobs, each call counted by kind."""

    def __init__(self, match):
        self.match, self.calls, self.pid, self.run, self.base, self.sym = match, collections.Counter(), 9, None, 0, None
        self.names = {i: n for table in (UNITS, BUILDINGS) for n, i in table.items()}
        self.names.update({t: n for n, (t, _line, _level) in TECHS.items()})
        self.types = {n: i for i, n in self.names.items()}
        self.rpc = mock.Mock(status=self.status)

    def alive(self):
        return True

    def status(self):
        self.calls['status'] += 1
        return {'playing': True, 'frame': self.match.t * 15, 'paused': False, 'mp': False, 'modal': False, 'matches': 1}

    def ctx(self):
        return mock.Mock(read=self.read, _replace=lambda read: mock.Mock(read=read))

    def read(self, addr, n):
        self.calls['read'] += 1
        return self.memory(addr, n)

    @staticmethod
    def memory(_addr, n):
        return struct.pack('<i', TYPES)[:n]

    def job(self, kind, args, _ms):
        self.calls['job ' + kind] += 1
        return getattr(self, '_' + kind)(args)

    def _options(self, args):
        ids = args['groups'][0]['ids']
        if ids[0] < 2000:
            entries = [{'code': 0, 'type': m['type'], 'disabled': 0} for m in self.match.menu()] if not args['mode_data'] \
                else []
        elif self.match.buildings[ids[0]]['type'] == 'Market':
            entries = [{'code': code, 'type': i, 'price': 120, 'disabled': 0} for code in (57, 60) for i in (0, 1)]
            entries += [self._button(q) for q in self.match.queueable(ids[0])]
        else:
            entries = [self._button(q) for q in self.match.queueable(ids[0])]
        return {'groups': [{'ids': ids, 'entries': entries}]}

    @staticmethod
    def _button(q):
        return {'code': 47 if q['kind'] == 'unit' else 48, 'type': q['type'], 'disabled': 0, 'gx': 0, 'gy': 0,
                'check': {'avail': 0 if q['why'] == WHY['avail'] else 4, 'researched': False, 'pay': True,
                          'researching': q['why'] == WHY['researching'], 'can_queue': True, 'queue_fail': 0,
                          'cost': [q['cost'].get(r, 0) for r in RES_NAMES]}}

    def _costs(self, args):
        prices = {t: self.match.price(self.names[t], '') or {'food': 60} for t in args['types']}
        return {'costs': {str(t): [p.get(r, 0) for r in RES_NAMES] for t, p in prices.items()},
                'stock': [self.match.stock.get(r, 0) for r in RES_NAMES]}

    def _call(self, args):
        state = self.match.states.get(self.names.get(args['values'][1]))
        done = args['va'] == planrun.planask.ordertables.FN['has_tech']
        return {'ret': str(int(state == ('done' if done else 'under way')))}

    def _tile(self, _args):
        return {}

    def _sites(self, args):
        return {'codes': [0] * len(args['tiles'])}


class Handle:
    """dumpwriter.Reader: the game's memory without a call to its script."""

    def __init__(self, _pid):
        pass

    def __call__(self, addr, n):
        return LateGame.memory(addr, n)

    def close(self):
        pass


class Reader:
    """planview.ViewReader's place: what it reads costs the game nothing here."""

    def __init__(self, d):
        self.d, self.lost_events, self.rows, self.job_ms = d, False, [], 0.0

    def read(self, sites=()):
        return self.d.game.match.view_now()

    def close(self):
        pass


def seat(g):
    for _ in range(SEAT_READS):
        g.ctx().read(0, 4)
    return 0, 0


def units_of(d, g, _who, strict=False):
    """Two reads a unit, as units._objects."""
    units = list(d.game.match.units.values())
    for _ in range(2 * len(units)):
        g.read(0, 4)
    return [dict(u) for u in units]


def ranked(d, g, _w, free, _name, _centre, _radius):
    spots = [s for places in (g.match.spots, g.match.far) for s in sum(places.values(), [])]
    return [{'tile': t} for t in free if t in spots]


def site_world(d, g, me):
    g.job('tile', {}, 0)
    return {'tiles_x': 100, 'tiles_y': 100}, [dict(c, who=0) for c in g.match.view_now().cities]


class CostTest(unittest.TestCase):
    def setUp(self):
        self.match = Late()
        self.g = LateGame(self.match)
        self.d = daemon(self.g)
        self.addCleanup(lambda: [p.stop() for p in self.d._patches])
        techs = mock.Mock(line_of=self._line, bases=lambda name: set())
        patches = dict(_me=lambda s, g: seat(g)[1] + 1, _seat=staticmethod(seat), _units_of=units_of,
                       _site_world=site_world, _rank_spots=ranked, _type_info=lambda s, g, p: {'xs': 2, 'ys': 2},
                       _type_from=lambda s, g, t: ROOTS.get(t), _type_graft=lambda s, g, t: None,
                       _type_where=lambda s, g, t: BUILDINGS['Barracks'], _techs=lambda s, g: techs,
                       option_names=lambda s: {47: 'OPTION_TRAIN', 48: 'OPTION_RESEARCH'},
                       type_name=lambda s, g, i, shown=True: self.g.names.get(i),
                       _plan_dispatch=self.dispatch, _play_check_wake=lambda s: '')
        for name, fn in patches.items():
            self.patch(Daemon, name, fn)
        self.patch(dumpwriter, 'Reader', Handle)
        self.patch(planrun.planview, 'ViewReader', Reader)
        self.patch(planrun.plancamera.Camera, 'step', lambda *a: None)
        self.runner = planrun.Runner(self.d, self.d._match_key(self.g), planrules.all_rules())
        self.runner.ask.now = lambda: self.match.t          # answers grow old as they do beside a running match
        self.assertEqual(self.runner.book.change(rules=soak.RULES), [])

    def patch(self, *what):
        p = mock.patch.object(*what)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def _line(base):
        _t, line, level = TECHS[base]
        return (line, None, level) if line else None

    def dispatch(self, send, _key):
        self.match.carry_out(send.want)
        return {'ok': True, 'data': {'lines': ['sent'], 'sent': send.want.args.get('ids') or []}}

    def steps(self, seconds):
        """[(calls by kind, sends, seconds the tick took)] of each step."""
        out = []
        real = self.runner.book.tick
        took = []

        def tick(*a, **kw):
            began = time.perf_counter()
            sends = real(*a, **kw)
            took[:] = [len(sends), time.perf_counter() - began, dict(self.g.calls)]
            return sends
        self.patch(self.runner.book, 'tick', tick)
        for _ in range(seconds):
            self.g.calls.clear()
            self.runner.step()
            self.assertIsNone(self.runner._trouble)
            out.append((dict(self.g.calls), *took))
            self.match.second()
        return out

    def test_a_late_tick_asks_the_game_little(self):
        self.assertEqual((len(self.match.units), len(self.match.buildings), len(self.runner.book.rules_on)),
                         (195, 53, 14))
        steps = self.steps(SECONDS)
        asked = [sum(calls.values()) for calls, *_more in steps]
        self.assertLessEqual(max(asked), MOST, steps[asked.index(max(asked))][0])
        self.assertLessEqual(statistics.median(asked), USUAL)
        self.assertGreater(sum(sends for _calls, sends, *_more in steps), 10)       # and the rules did their work


if __name__ == '__main__':
    unittest.main()
