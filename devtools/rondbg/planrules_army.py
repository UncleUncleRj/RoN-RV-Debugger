"""planrules_army: the pack's unit rules (army scout). Behaviour: docs/standing-orders.md, section 6.

A unit name stands for its whole line (Ask.root), so "Hoplites" keeps meaning what they are upgraded to. Neither rule
moves a unit: `army` sets gather points and fills the named group, `scout` switches auto-explore on once.
planrules_fight.py is what sends soldiers.
"""
from groupops import GroupOps
from plan import Want
from planrule import (POP_FULL, Rule, Wait, free, heard, no_maker, number, said, train, train_replies, waits,
                      worse)
from planshared import offers, open_queues, queue_sent, queued


FIRST_AGE, EACH_AGE = 12, 6     # soldiers in the first age, and more with each age, when no number is given


def _roots(ask, units):
    """{type: its line} of the units' types, each asked once."""
    return {t: ask.root(t) for t in {u['type_index'] for u in units}}


def _root_of(ask, name):
    """The line of a unit name, None when the game knows no such unit."""
    index = ask.resolve(name, 'train')
    return None if index is None else ask.root(index)


def _offered_units(view, ask):
    """{line: (the unit's name as offered now, the buildings that offer it)}."""
    return {ask.root(e['type']): (e['name'], b) for e, b in offers(view, ask) if e['kind'] == 'unit'}


def _replies(view, memo):
    """The answers to the last sends: what went into a queue, and what became of the rest (train: train_replies)."""
    for want, kind in memo.get('replies', ()):
        args = want.args
        verb = args.get('verb') or args.get('op')
        if verb == 'train':
            if kind == 'ok':
                queue_sent(memo, view.t, args['ids'][0], args['type'])
        elif verb == 'rally':
            key = 'rally', args['ids'][0]
            heard(memo, view.t, key, 'the gather point of #%d' % args['ids'][0], kind)
            if kind == 'ok':
                memo.setdefault('rallied', {})[args['ids'][0]] = args['x'], args['y']
        elif verb == 'group':
            heard(memo, view.t, 'group', 'the group %s' % args['name'], kind)
            if kind == 'ok':
                memo.setdefault('joined', set()).update(memo.pop('joining', ()))
        elif verb == 'auto-explore':
            key = 'explore', args['ids'][0]
            heard(memo, view.t, key, 'auto-explore for #%d' % args['ids'][0], kind)
            if kind == 'ok':
                memo.setdefault('explored', set()).add(args['ids'][0])


def _targets(mix, to):
    """{name: how many of `to` in the proportions of mix}, the largest remainders rounded up."""
    total = sum(mix.values())
    exact = {n: to * w / total for n, w in mix.items()}
    out = {n: int(v) for n, v in exact.items()}
    for name in sorted(exact, key=lambda n: out[n] - exact[n])[:to - sum(out.values())]:
        out[name] += 1
    return out


def army(view, ask, cfg, memo):
    """Trains to `to` in the proportions of `mix` {unit: share}; new units join `group` and gather at `rally` [x, y].
    What lives and what is queued counts. Without `to` the army grows with the ages: 12, and 6 more in each."""
    if cfg['to'] is None:
        cfg = dict(cfg, to=FIRST_AGE + EACH_AGE * view.age_index)
    _replies(view, memo)
    train_replies(view, memo, lambda name: any(u['type'] == name for u in view.units))
    roots = {name: _root_of(ask, name) for name in cfg['mix']}
    unknown = [name for name, root in roots.items() if root is None]
    lines = {name: root for name, root in roots.items() if root is not None}
    of_line = {root: name for name, root in lines.items()}
    root_of = _roots(ask, view.units)
    members = {u['id']: of_line.get(root_of[u['type_index']]) for u in view.units if u['military']}
    have = {name: sum(m == name for m in members.values()) for name in lines}
    offered = _offered_units(view, ask)
    mine = queued(memo, view)
    for names in mine.values():
        for queued_name in names:
            name = of_line.get(_root_of(ask, queued_name))
            if name:
                have[name] += 1
    makers = {b['id']: b for root in lines.values() for b in offered.get(root, ('', ()))[1]}
    # what waits there that this rule did not queue fills a place, of no type it can tell
    others = sum(max(b['queued'] - len(mine.get(b['id'], ())), 0) for b in makers.values())
    total = sum(have.values()) + others
    wants, funds = [], free(view)
    names = {name for name, _b in offered.values()}         # a train refusal is kept by (building, name)
    keys = _rally(view, cfg, memo, makers, wants) | _join(view, cfg, memo, members, wants)
    why = 'no unit type named %s' % ', '.join(unknown) if unknown else ''
    lacking = cfg['to'] - total
    targets = _targets({n: cfg['mix'][n] for n in lines}, cfg['to']) if lines else {}
    for name, root in lines.items():
        if root not in offered and lacking > 0 and have[name] < targets[name]:
            why = worse(why, no_maker(view, ask, memo, name, root))
    if lacking > 0 and view.pop >= view.pop_cap:
        why = worse(why, POP_FULL)
    open_names = [n for n in lines if lines[n] in offered]
    room, used, full = min(lacking, view.pop_cap - view.pop), set(), False
    while room > 0:
        short = [n for n in open_names if have[n] < targets[n]]
        if not short:
            break
        name = min(short, key=lambda n: (have[n] / targets[n], -cfg['mix'][n]))
        unit_name, buildings = offered[lines[name]]
        free_queues = [b for b in open_queues(view, mine, buildings) if b['id'] not in used]
        if not free_queues:
            full = True
            open_names.remove(name)
            continue
        want, no = train(view, ask, memo, funds, free_queues[0]['id'], (unit_name,))
        if want is None:
            why = worse(why, no)
            if no.startswith('short of'):
                break                               # the others wait, or the proportions go
            open_names.remove(name)
            continue
        wants.append(want)
        used.add(free_queues[0]['id'])
        have[name] += 1
        room -= 1
    word = ''
    if lacking > 0 or why:
        word = '%d of %d' % (sum(m is not None for m in members.values()), cfg['to'])
        why = why or (Wait('the queues are full') if full else '')
        note = why
        if note and not wants:
            word += ', ' + note
    return said(view, memo, wants, word, why, live=lambda key: key in keys or key[1] in names)


def _rally(view, cfg, memo, makers, wants):
    """The gather point of each building that makes the army, once; the keys it tries for."""
    if not cfg['rally']:
        return set()
    spot = tuple(cfg['rally'])
    for b in makers.values():
        if memo.get('rallied', {}).get(b['id']) != spot and not waits(memo, view.t, ('rally', b['id'])):
            wants.append(Want({'verb': 'rally', 'ids': [b['id']], 'x': spot[0], 'y': spot[1]}, {},
                              'gather point of #%d' % b['id']))
    return {('rally', i) for i in makers}


def _join(view, cfg, memo, members, wants):
    """The army's new units without a group into the named one, each once; new: not there at the first run."""
    born = {u['id']: u.get('born') or u['id'] for u in view.units}
    before = memo.setdefault('before', set(born.values()))
    if not cfg['group']:
        return set()
    done = before | memo.get('joined', set())
    new = [u['id'] for u in view.units if members.get(u['id']) and born[u['id']] not in done and
           u.get('group') is None and not u.get('taken')]
    if new and not waits(memo, view.t, 'group'):
        memo['joining'] = {born[i] for i in new}
        wants.append(Want({'op': 'group', 'name': cfg['group'], 'ids': new, 'add': True}, {},
                          'group %s' % cfg['group']))
    return {'group'}


def scout(view, ask, cfg, memo):
    """Keeps one Scout on auto-explore: trains one when none lives or is queued."""
    _replies(view, memo)
    train_replies(view, memo, lambda name: any(u['type'] == name for u in view.units))
    root = _root_of(ask, 'Scout')
    root_of = _roots(ask, view.units)
    scouts = [u for u in view.units if root_of[u['type_index']] == root]
    explored = memo.setdefault('explored', set())
    wants, why, funds, keys, names = [], '', free(view), set(), set()
    for u in scouts:
        key = 'explore', u['id']
        if u['id'] not in explored and not u.get('taken'):
            keys.add(key)
            if not waits(memo, view.t, key):
                wants.append(Want({'verb': 'auto-explore', 'ids': [u['id']], 'on': True}, {},
                                  'auto-explore #%d' % u['id']))
    mine = queued(memo, view)
    ordered = [_root_of(ask, n) for names in mine.values() for n in names] + [ask.root(i) for i in view.training]
    if not scouts and root not in ordered:
        found = _offered_units(view, ask).get(root)
        if not found:
            why = no_maker(view, ask, memo, 'Scout', root)
        else:
            name, buildings = found
            names.add(name)
            room = open_queues(view, mine, buildings)
            if view.pop >= view.pop_cap:
                why = POP_FULL
            elif not room:
                why = Wait('the queues are full')
            else:
                want, why = train(view, ask, memo, funds, room[0]['id'], (name,))
                wants += [want] if want else []
    return said(view, memo, wants, why, why, live=lambda key: key in keys or key[1] in names)


def _mix(setting, value):
    if not isinstance(value, dict) or not value or not all(
            isinstance(k, str) and k.strip() and isinstance(v, int) and not isinstance(v, bool) and v >= 1
            for k, v in value.items()):
        raise ValueError('%s is {unit name: whole number from 1}, such as {"Hoplites": 2, "Bowmen": 1}' % setting)
    return value


def _to(setting, value):
    if not number(setting, value):
        raise ValueError('%s is a whole number from 1, not 0' % setting)
    return value


def _rally_point(setting, value):
    if value is not None and (not isinstance(value, (list, tuple)) or len(value) != 2 or not all(
            isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in value)):
        raise ValueError('%s is a tile [x, y]' % setting)
    return value


def _group(setting, value):
    if value is not None:
        GroupOps._group_name(value)
    return value


RULES = {
    'army': Rule(army, {'mix': None, 'to': None, 'rally': None, 'group': None}, required=('mix',),
                 kinds={'mix': _mix, 'to': _to, 'rally': _rally_point, 'group': _group}),
    'scout': Rule(scout),
}
