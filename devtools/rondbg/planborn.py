"""planborn: which of the ids an order holds are still the units it was given. The game gives a dead unit's number to
a later one; `born` (unitwatch.py) tells the two apart.

Part of the plan book (plan.py). Pure: it reads a plan.View.
"""
from planwords import ids_of


def still(order, ids, view):
    """The ids that are not another unit's by now; one the view does not show stays."""
    born = {u['id']: u.get('born') for u in view.units}
    return [i for i in ids if i not in born or order.born.get(i, born[i]) == born[i]]


def keep(orders, view):
    """Note each open order's units the first time a view shows them, and take from those under way the units whose
    number is another's now."""
    born = {u['id']: u.get('born') for u in view.units}
    for o in orders:
        if o.state not in ('waiting', 'under way'):
            continue
        for i in (set(ids_of(o.args) or ()) | o.named | (o.track.units if o.track else set())) & born.keys():
            o.born.setdefault(i, born[i])
        if o.track:
            o.track.units = set(still(o, o.track.units, view))


def sent(order, ids, view):
    """The order goes out to `ids` as they are in this view; those it named keep what was first seen of them."""
    born = {u['id']: u.get('born') for u in view.units}
    if not ids_of(order.args):
        order.born = {}
    for i in ids:
        if i in born:
            order.born.setdefault(i, born[i])
