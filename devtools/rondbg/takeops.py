"""TakeOps: a direct order's units by description: your units read as `roster` reads them, and chosen as the plan
chooses them (planpickunits)."""
import planpickunits
from ordertables import RES_NAMES
from ordertargets import target_of


class TakeOps:
    def _plan_holds(self):
        """(unit ids, resources) a take leaves alone for the plan: its orders' units and what they are short of.
        Without a plan nothing is held."""
        return set(), set()

    def _plan_ordered(self, ids, frame, site=None, build=None):
        """Units of yours an order was sent for, for the plan: its orders lose them. site: your building they are to
        build or repair; build: (type index, its name, x, y) of a new one. Without a plan nobody asks."""

    def _take_view(self, g, me):
        """_roster_view with your treasury, which says what there is most of."""
        view = self._roster_view()
        view.treasury = dict(zip(RES_NAMES, self._stock(g, me) or ()))
        return view

    def _take_units(self, g, me, args, take):
        """(ids, words) of the units for an order with args (planpickunits.choose's). Refused when none fits."""
        view = self._take_view(g, me)
        if 'type' in take:
            def resolve(name):
                try:
                    return self.order_type_index(g, name, 'unit')
                except ValueError:
                    return None
            why = planpickunits.unknown_type(view, take['type'], resolve)
            if why:
                raise ValueError(why)
        held, short = self._plan_holds()
        ids, words = planpickunits.choose(view, args, take, held, short, self._their_tile(g, me, args.get('target')))
        if not ids:
            raise RuntimeError(words)
        return ids, words

    def _their_tile(self, g, me, target):
        """The tile of another player's PLAYER:ID target, None when it is not one."""
        who, oid = target_of({'target': target}, me)
        if who in (None, me):
            return None
        found = self._order_world(g, me, self.sight != 'engine').object(who, oid)
        return (found['x'], found['y']) if found else None
