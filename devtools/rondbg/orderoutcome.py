"""After the turn: the line saying what was sent, and what the engine did, from reads before and after.

Part of the order tool (orders.py). The daemon's order op (orderops.py) sends each job, then gives sent_line() for
what went out and, once the turn has run, outcome_line() (units' orders or buildings' queues read before and after)
or state_outcome() (the field a job's 'read' names, such as a mask bit or a formation). stock_change() words a
Market trade from the treasury read before and after.
"""
from ordertables import FORMS, RES_NAMES, SPECS

# a state read's name in the outcome line
STATE_WORDS = {'auto_explore': 'auto-explore', 'repeat_air': 'repeat', 'repeat_base': 'repeat',
               'transport': 'can board ships (UNIT_CAN_TRANSPORT)', 'casting': 'casting (UNIT_CASTING; Live: the bit)'}


def state_outcome(name, rows, want=None):
    """After the turn: what the engine did, from the reads before and after. rows: [{'id', 'before', 'after'}]
    (after None: the object is gone)."""
    n = len(rows)
    ids = lambda rs: ' '.join(str(r['id']) for r in rs[:12])         # noqa: E731
    if name == 'alive':
        gone = [r for r in rows if r['after'] is None]
        if not gone:
            return ('the engine: nothing: none of the %d was disbanded (the game refused it; its reason is in its '
                    'message log)' % n)
        return 'the engine: %d of %d disbanded (gone: %s)' % (len(gone), n, ids(gone))
    if name == 'building_queue':
        out = []
        for r in rows:
            if r['after'] is None:
                out.append('#%d removed (an unfinished building is cancelled at once)' % r['id'])
            elif r['before'] is not None and r['after'] > r['before']:
                out.append('#%d raze queued (queue %d -> %d)' % (r['id'], r['before'], r['after']))
            else:
                out.append('#%d nothing changed (queue %s)' % (r['id'], r['after']))
        return 'the engine: ' + '; '.join(out)
    if name == 'form':
        names = {}
        for r in rows:
            k = 'gone' if r['after'] is None else (FORMS[r['after']] if 0 <= r['after'] < len(FORMS) else
                                                     'formation %d' % r['after'])
            names[k] = names.get(k, 0) + 1
        moved = [r for r in rows if r['after'] is not None and r['after'] != r['before']]
        line = 'the engine: formation now %s' % ', '.join('%s %d' % kv for kv in sorted(names.items(),
                                                                                         key=lambda kv: -kv[1]))
        return line if moved or want in (None, -1, -3) or any(r['after'] == want for r in rows) else \
            line + ' (nothing changed: the game keeps formations for units on the map only, not for aircraft)'
    if name == 'inside':
        out = [r for r in rows if r['after'] is not None and r['after'] < 0]
        if not out:
            return 'the engine: nothing: still inside (%s)' % ids(rows)
        return 'the engine: %d of %d came out (%s)' % (len(out), n, ids(out))
    if name == 'unit_queue':
        less = [r for r in rows if None not in (r['before'], r['after']) and r['after'] < r['before']]
        if not less:
            return 'the engine: nothing: no queue changed (%s)' % ', '.join(
                '%d: %s' % (r['id'], r['after']) for r in rows[:6])
        return 'the engine: %s' % ', '.join('unit %d queue %d -> %d' % (r['id'], r['before'], r['after'])
                                            for r in less[:6])
    if name == 'alarm':
        done = [r for r in rows if r['after'] is not None and r['after'] == want]
        what = 'alarm raised' if want else 'all clear'
        if not done:
            return 'the engine: nothing: no city changed (%s)' % ids(rows)
        return 'the engine: %s in the cities of %s' % (what, ids(done))
    word = STATE_WORDS.get(name, name)
    have = [r for r in rows if r['after'] is not None and bool(r['after']) == bool(want)]
    if not have:
        return 'the engine: nothing: %s still %s for all %d' % (word, 'off' if want else 'on', n)
    line = 'the engine: %s %s for %d of %d (%s)' % (word, 'on' if want else 'off', len(have), n, ids(have))
    rest = [r for r in rows if r not in have]
    if rest:
        line += '; unchanged: %s' % ids(rest)
    return line


def sent_line(job, res, type_name=None):
    """What was sent: frame, command, ids."""
    what = {'move': 'move to', 'attack': 'attack', 'build': 'build'}.get(job['verb'], job['verb'].replace('-', ' '))
    if job['code'] == SPECS['move']['code'] and job['verb'] == 'attack':
        what = 'attack-move to'
    if job.get('label'):
        what = job['label']                 # order use: the button's label ('upgrade to', 'ability', 'sell')
    where = ''
    if job['tile']:
        where = ' tile (%d, %d)' % job['tile']
    if job['target']:
        where += ' %d:%d' % job['target']
    if job['type'] is not None:
        where += ' %s' % (type_name or 'type 0x%X' % job['type'])
    ids = res.get('sent') or ([job['object']] if job['object'] is not None else [])
    dropped = [list(d) for d in res.get('dropped') or []] + [[i, 'not there: dead'] for i in job.get('missing') or []]
    # soldiers of a squad are ordered through its captain (add_group skips the others): say so, or the ids given
    # and the ids sent look like a loss
    squads = ''
    folded = len(job['ids']) - len(ids) - len(res.get('dropped') or [])
    if job['kind'] == 'unit' and job['group'] and folded > 0:
        squads = ' (%d units in %d squads: the game orders a squad through its captain, the whole squad acts)' % (
            len(job['ids']) - len(res.get('dropped') or []), len(ids))
    return '%s%s sent at frame %s: command 0x%02X, %s %s%s%s' % (
        what, where, res.get('frame'), job['code'], 'buildings' if job['kind'] == 'building' else 'units',
        ' '.join(str(i) for i in ids[:30]) + (' ...' if len(ids) > 30 else ''), squads,
        '; left out: %s' % ', '.join('%s (%s)' % (d[0], d[1]) for d in dropped[:8]) if dropped else '')


NOT_READ_BACK = ('stance', 'rally', 'eject', 'city_gather', 'endless', 'buy', 'sell',      # no field read here shows
                 'back-to-work', 'clear-rally', 'scramble')                                 # what these did


def stock_change(before, after):
    """A Market trade's effect, from the treasury read before and after: 'timber 400 -> 300, wealth 50 -> 137'."""
    if not before or not after:
        return 'the treasury could not be read'
    moved = ['%s %d -> %d' % (RES_NAMES[r], before[r], after[r]) for r in range(6) if before[r] != after[r]]
    return ', '.join(moved) if moved else 'nothing: the treasury did not change (the trade was refused)'


def outcome_line(verb, reads):
    """After the turn ran, what the engine did, from pure reads: units' order lists (count, first order's class) or
    buildings' queue counts. reads: [{'id', 'orders', 'first'}] or [{'id', 'queued_before', 'queued'}]."""
    if verb in NOT_READ_BACK:
        return 'the engine: sent (%s is not read back)' % verb
    if verb == 'spell' and reads and not any(took_order(r) for r in reads if 'was' in r):
        # an ability that acts at once (Forced March) leaves no cast order; one that walks or aims leaves a CastOrder
        return ('the engine: sent; no cast order on the caster (an ability that acts at once leaves none): its effect '
                "or the game's refusal shows in the notices and events")
    if not reads:
        return 'the engine: (nothing read back)'
    if 'queued' in reads[0]:
        grew = [r for r in reads if r['queued'] is not None and r['queued_before'] is not None and
                r['queued'] != r['queued_before']]
        if not grew:
            return 'the engine: nothing: no queue changed (%s)' % ', '.join(
                '%s: %s' % (r['id'], r['queued']) for r in reads[:6])
        return 'the engine: %s' % ', '.join('building %s queue %s -> %s' % (r['id'], r['queued_before'], r['queued'])
                                            for r in grew[:6])
    busy = [r for r in reads if r.get('orders')]
    if verb == 'halt':
        return 'the engine: %d of %d halted (no orders left)' % (len(reads) - len(busy), len(reads))

    def kinds_of(rs):
        kinds = {}
        for r in rs:
            k = (r.get('first') or '?') if r.get('orders') else 'idle'
            kinds[k] = kinds.get(k, 0) + 1
        return ', '.join('%s %d' % kv for kv in sorted(kinds.items(), key=lambda kv: -kv[1]))
    if any('was' in r for r in reads):
        # read before and after: a unit took the order when its first order is a new one, or its list grew (a
        # queued order); one still on the order it had (or idle) did not, whatever that order is
        took = [r for r in reads if took_order(r)]
        kept = [r for r in reads if not took_order(r)]
        if not took:
            return ('the engine: nothing: none of the %d took the order (the game dropped it: units that cannot do '
                    'it, a site or target the command refused, or a limit); they still have: %s' % (
                        len(reads), kinds_of(kept)))
        line = 'the engine: %d of %d took the order (%s)' % (len(took), len(reads), kinds_of(took))
        if kept:
            line += '; %d did not (still: %s)' % (len(kept), kinds_of(kept))
        return line
    if not busy:
        return ('the engine: nothing: none of the %d has an order now (the game dropped it: units that cannot do it, '
                'or a target they cannot attack)' % len(reads))
    return 'the engine: %d of %d have an order now (%s)' % (len(busy), len(reads), kinds_of(busy))


def took_order(r):
    """A unit read before ('was': {'orders', 'ptr', 'first'}) and after the command: did it take the order? Yes when
    its first order is another object or class (a freed order's address can be reused), or its list grew."""
    was = r.get('was')
    if not r.get('orders'):
        return False
    if not was or not was.get('orders'):
        return True
    return (r.get('ptr') != was.get('ptr') or ('first' in was and r.get('first') != was.get('first')) or
            r['orders'] > was['orders'])
