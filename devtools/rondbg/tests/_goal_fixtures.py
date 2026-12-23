"""A match for the tests of the goals that collect for an order: the pack's fixtures with a Market that trades, own
gatherers, and the Book ticked with every send answered."""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import plan  # noqa: E402
import planrules  # noqa: E402
import _pack_fixtures as pack  # noqa: E402
from _pack_fixtures import UNITS, house, unit  # noqa: E402
from planwords import GoalMean  # noqa: E402

UNITS.update({'Scholar': 0x34, 'Caravan': 0x3B, 'Merchant': 0x3D})
CITY, CAMP, MINE, FARM, MARKET = 2000, 2001, 2002, 2003, 2010
TRADED = ('food', 'timber', 'metal', 'oil')
INCOME = {'food': 100, 'timber': 100, 'wealth': 0, 'knowledge': 0, 'metal': 0, 'oil': 0}
ORDER = {'verb': 'build', 'type': 'Barracks', 'x': 36, 'y': 20, 'ids': [90]}      # its own Citizen waits for it


def worker(oid, at, gathers, **more):
    return unit(oid, idle=False, job='gather', at=at, gathers=gathers, **more)


def cutters(n, first=1):
    """n Citizens at the camp."""
    return [worker(i, CAMP, 'timber') for i in range(first, first + n)]


class Ask(pack.Ask):
    def __init__(self):
        super().__init__()
        self.lot = {r: 120 for r in TRADED}         # wealth for one lot bought; None: unread
        self.untraded = ()                          # resources there is no button for
        self.unread = ()                            # the questions that fail
        self.asked = []                             # every question that costs the game something
        self.prices['Barracks'] = {'metal': 200}
        self.prices['Scholar'] = {'wealth': 40}

    def _note(self, what):
        self.asked.append(what)
        if what in self.unread:
            raise plan.ViewError('not now')

    def market(self, building_id):
        self._note('market')
        return {'%s %s' % (verb, r): {'price': price, 'ok': True} for verb in ('buy', 'sell')
                for r, price in self.lot.items() if r not in self.untraded}

    def queueable(self, building_id):
        self._note('queueable')
        return super().queueable(building_id)

    def menu(self):
        self._note('menu')
        return super().menu()

    def site(self, *args, **more):
        self._note('site')
        return super().site(*args, **more)


class GoalBase(pack.BookBase):
    def setUp(self):
        self.ask, self.book = Ask(), plan.Book(dict(planrules.all_rules(), spy=self.spy))
        self.seen = None                # the view of the rule `spy`, the last on the list

    def spy(self, view, ask, settings, memo):
        self.seen = view
        return plan.Said()

    def order(self, *orders, rules=()):
        """The orders and rules on, `spy` after them."""
        orders = orders or (ORDER,)
        self.assertEqual(self.book.change(orders=list(orders), rules=[*rules, {'rule': 'spy'}]), [])
        return self.book.orders[-len(orders):]

    def match(self, t=0.0, units=(), buildings=(), treasury=None, income=None, **more):
        """A city and a camp of five, with what is given; no metal, and none coming."""
        stock = dict({'food': 0, 'timber': 0, 'wealth': 0, 'knowledge': 0, 'metal': 0, 'oil': 0}, **(treasury or {}))
        per_min = {} if income == {} else dict(INCOME, **(income or {}))
        routes = more.pop('caravan_max', None)
        v = pack.view(t=t, units=[unit(90, x=36), *units], treasury=stock, per_min=per_min,
                         buildings=[house(CITY, 'Small City'), house(CAMP, "Woodcutter's Camp", 24, 20, room=5),
                                    *buildings], **more)
        return replace(v, caravan_max=routes)

    def sends(self, v, kind='ok'):
        """[(owner, args)] of a tick, each send answered with `kind`: 'ok', an error's text, or 'held'."""
        out = []
        for s in self.book.tick(self.ask.see(v), self.ask):
            ids = s.want.args.get('ids') or []
            self.book.answered(s, {'ok': True, 'data': {'lines': [], 'sent': ids}} if kind == 'ok' else
                               {'ok': False, 'held': 'on hold'} if kind == 'held' else {'ok': False, 'error': kind}, v)
            out.append(('goal %s' % s.owner if isinstance(s.owner, GoalMean) else s.owner, s.want.args))
        return out

    def verbs(self, sends, verb):
        return [args for _owner, args in sends if args.get('verb') == verb]

    def later(self, v, t, **more):
        return replace(v, t=float(t), frame=int(t * 15), **more)


def mine(room=5, **more):
    return house(MINE, 'Mine', 18, 20, room=room, **more)


def market(**more):
    return house(MARKET, 'Market', 22, 24, **more)
