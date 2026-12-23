"""planreserve: what a finished `collect` of the plan's list saved up stays with the order that comes after it: no rule
and no other order spends it before that one has gone out, whatever that one still waits for.

Part of the plan book (plan.py). Pure. have: what is left to spend in this tick. Behaviour: docs/standing-orders.md,
"Collecting for an order: the goal".
"""


def _take(have, amounts):
    for r, n in amounts.items():
        have[r] -= n


def _heir(number, orders):
    """The next order that waits for order `number` and is not on its way out."""
    return next((o for o in orders if o.after == number and o.state == 'waiting' and not o.pending), None)


def _rest(o):
    """What an order that went out leaves of its reserve."""
    rest = {r: n - o.price.get(r, 0) for r, n in o.reserve.items()}
    return {r: n for r, n in rest.items() if n > 0}


def give(collect, amounts, orders, have):
    """The collect is done: the order after it gets the amounts, which nothing else may spend from now on."""
    heir = _heir(collect.number, orders)
    if heir:
        heir.reserve = amounts
        _take(have, amounts)


def hold(orders, have):
    """At the start of a tick: every reserve is kept back; one whose order is gone passes to the next that waits for the
    same collect."""
    for o in orders:
        if o.reserve and o.state != 'waiting':
            left, o.reserve = _rest(o) if o.state in ('under way', 'done') else o.reserve, None
            heir = _heir(o.after, orders)
            if heir:
                heir.reserve = left
    for o in orders:
        if o.reserve:
            _take(have, o.reserve)


def purse(o, have):
    """What the order may spend at its turn: what is left, and its reserve whole, whatever was claimed before it."""
    return {r: max(n, 0) + o.reserve.get(r, 0) for r, n in have.items()} if o.reserve else have


def settle(o, orders, have, before, left):
    """After its turn, with its purse as it was before and as it is left: [(who it is kept for, amounts)] of what stays
    kept back for it, or, once it goes out, for the next that waits for the same collect. An order that claims its price
    needs no reserve beside."""
    if not o.reserve:
        return []
    for r in have:                                  # the reserve is back, and what it spent or claimed is gone
        have[r] += o.reserve.get(r, 0) - (before[r] - left[r])
    if o.claim:
        return []
    keeper, amounts = o, o.reserve
    if o.pending or o.state != 'waiting':
        keeper, amounts = _heir(o.after, orders), _rest(o) if o.pending else o.reserve
    if not keeper or not amounts:
        return []
    _take(have, amounts)
    return [('%s (order %d)' % (keeper.text, keeper.number), amounts)]
