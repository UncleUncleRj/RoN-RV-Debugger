"""planreserve: what a finished `collect` of the plan's list saved up stays with the order that comes after it: no rule
and no other order spends it before that one has gone out, whatever that one still waits for.

Part of the plan book (plan.py). Pure. have: what is left to spend in this tick. Behaviour: docs/standing-orders.md,
"Collecting for an order: the goal".
"""


def _take(have, amounts):
    for r, n in amounts.items():
        have[r] -= n


def _heir(number, orders, but=None):
    """The next order, `but` apart, that waits for order `number` and is not on its way out."""
    return next((o for o in orders if o.after == number and o.state == 'waiting' and not o.pending and o is not but),
                None)


def _less(amounts, cost):
    """What the cost leaves of the amounts."""
    left = {r: n - cost.get(r, 0) for r, n in amounts.items()}
    return {r: n for r, n in left.items() if n > 0}


def _give(heir, amounts):
    has = heir.reserve or {}
    heir.reserve = {r: has.get(r, 0) + amounts.get(r, 0) for r in {**has, **amounts}}


def give(collect, amounts, orders, have):
    """The collect is done: the order after it gets the amounts, which nothing else may spend from now on."""
    heir = _heir(collect.number, orders)
    if heir:
        _give(heir, amounts)
        _take(have, amounts)


def hold(orders, have):
    """At the start of a tick: every reserve is kept back; one whose order is gone passes to the next that waits for the
    same collect. What the stock does not hold any more, for something past the list spent it, is reserved no more."""
    for o in orders:
        if o.reserve and o.state != 'waiting':
            left, o.reserve = _less(o.reserve, o.price) if o.state in ('under way', 'done') else o.reserve, None
            heir = _heir(o.after, orders)
            if heir:
                _give(heir, left)
    for o in orders:
        if o.reserve:
            o.reserve = {r: min(n, max(have[r], 0)) for r, n in o.reserve.items()}
            _take(have, o.reserve)


def purse(o, have):
    """What the order may spend at its turn: what is left, and its reserve whole, whatever was claimed before it."""
    return {r: max(n, 0) + o.reserve.get(r, 0) for r, n in have.items()} if o.reserve else have


def settle(o, orders, have, before, left):
    """After its turn, with its purse as it was before and as it is left: [(who it is kept for, amounts)] of what stays
    kept back for it, or, once it goes out, for the next that waits for the same collect. An order that claims its price
    has that kept back by the claim; what it does not need goes to that next one now, or stays with it."""
    if not o.reserve:
        return []
    for r in have:                                  # the reserve is back, and what it spent or claimed is gone
        have[r] += o.reserve.get(r, 0) - (before[r] - left[r])
    keeper, amounts = o, o.reserve
    if o.claim:
        amounts, heir = _less(o.reserve, o.claim), _heir(o.after, orders, but=o)
        if heir and amounts:
            o.reserve = {r: n - amounts.get(r, 0) for r, n in o.reserve.items()}
            _give(heir, amounts)
            keeper = heir
    elif o.pending or o.state != 'waiting':
        keeper, amounts = _heir(o.after, orders), _less(o.reserve, o.price) if o.pending else o.reserve
    if not keeper or not amounts:
        return []
    _take(have, amounts)
    return [('%s (order %d)' % (keeper.text, keeper.number), amounts)]
