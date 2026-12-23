"""planrules_tech: the pack's technology rules (research upgrades pop-cap). Behaviour: docs/standing-orders.md,
section 6.

A technology is bought at the price its button shows. `research` and `pop-cap` save: they want what they cannot pay
yet, and the Book keeps that money back.
"""
from plan import Want
from planclaims import LIBRARY
from planrules import CITY_CENTERS
from planrule import (POP_FULL, Rule, Wait, absent, dead, free, heard, number, paused, said, short_of, spend,
                      waits, worse)
from planshared import offers, open_queues
from orderwords import WHY
from planwords import PASSING
from planwatch import SENATE
from sitereads import WONDER_FIRST, WONDER_LAST

LINES = ('science', 'commerce', 'civic', 'military')
EARLY = ('science', 'commerce', 'civic')     # their level 1 comes before the first age: it opens the Market, the Temple and
                                            # the second city, and an age is saved for a long time
LONG_S = 120.0          # a wait longer than this lets the next in turn go first
AGE_LONG_S = 600.0      # and for the next age, which is worth more of a wait


def _verb(entry, building):
    """The order that buys what a button offers. A line's upgrade is pressed by its button: its type is the unit's,
    which an order to research does not take."""
    if entry['kind'] == 'upgrade':
        return {'verb': 'use', 'ids': [building['id']], 'button': entry.get('button') or 'upgrade to %s' % entry['name']}
    return {'verb': 'research', 'ids': [building['id']], 'type': entry['name']}


def tech_replies(view, memo):
    for want, kind in memo.get('replies', ()):
        name = want.text
        heard(memo, view.t, name, name, kind, name)
        if kind != 'held':                                  # refusals in a row
            memo['run'] = 0 if kind == 'ok' else memo.get('run', 0) + 1
        if kind == 'ok' and name in memo.get('lines', ()):
            memo['going'] = name


def _too_long(view, memo, name, cost, funds, most):
    """Whether the money takes over `most` game seconds to come, or does not come."""
    lack = {r: v - max(funds.get(r, 0), 0) for r, v in cost.items() if v > max(funds.get(r, 0), 0)}
    since = memo.setdefault('since', {}).setdefault(name, view.t)
    if not view.per_min:
        return view.t - since >= LONG_S
    return any(view.per_min.get(r, 0) <= 0 or v / view.per_min[r] * 60 > most for r, v in lack.items())


def _candidates(view, ask, order, ages):
    """([(entry, buildings, is a line)], the names of `order` there are none of, the next age's name) in the order of
    preference: level 1 of the lines EARLY while the next age is the first one, the age, the technologies named, then the
    next of each line, the lowest level first (ties by the order given). A Library shows every level of a line, the
    researched and the locked ones too: the next is the lowest that is not researched."""
    found = offers(view, ask, leave_out=(SENATE,))
    library = {}                                    # line -> (level, entry, buildings)
    for entry, buildings in found:
        if entry['kind'] == 'tech' and buildings[0]['type'] == LIBRARY:
            line = ask.tech_line(entry['type'])
            word = line and line[0].lower()
            if line and entry['why'] != WHY['researched'] and (word not in library or line[1] < library[word][0]):
                library[word] = line[1], entry, buildings
    out = []
    if ages and 'age' in library:
        out.append((library['age'][1], library['age'][2], False))
    lines, unknown = [], []
    for place, wanted in enumerate(order):
        word = wanted.strip().lower()
        if word in LINES:
            if word in library:
                level, entry, buildings = library[word]
                lines.append((level, place, (entry, buildings, True)))
            continue
        index = ask.resolve(wanted, 'research')
        hit = next(((e, b) for e, b in found if e['kind'] == 'tech' and
                    (e['type'] == index or e['name'].lower() == word)), None)
        if hit:
            out.append((hit[0], hit[1], False))
        elif index is None:
            unknown.append(wanted)
    age = library['age'][1]['name'] if 'age' in library else None
    lines = [(place, c, level == 1 and order[place].strip().lower() in EARLY)
             for level, place, c in sorted(lines, key=lambda x: x[:2])]
    first = ages and 'age' in library and library['age'][0] == 1
    return ([c for _place, c, early in lines if first and early] + out +
            [c for _place, c, early in lines if not (first and early)]), unknown, age


def _taken(view, entry):
    """Whether the list or another rule has claimed, sent or is researching it."""
    return entry['name'] in view.claimed or entry['type'] in view.claimed


def _buy_one(view, ask, memo, order, ages):
    """The next technology of `order`: (wants, word, why it cannot, the names still tried for)."""
    tech_replies(view, memo)
    candidates, unknown, age = _candidates(view, ask, order, ages)
    why = 'no technology named %s' % ', '.join(unknown) if unknown else ''
    live = {entry['name'] for entry, _b, _line in candidates}
    if not candidates:
        finished = any(b['type'] == LIBRARY and b['built'] is not False for b in view.buildings)
        missing = '' if finished else absent(view, ask, memo, 'no finished Library', LIBRARY)
        return [], why, why or missing, live
    going = memo.get('going')
    going = going if going and (ask.research(going) == 'under way' or waits(memo, view.t, going)) else None
    memo.setdefault('lines', set()).update(entry['name'] for entry, _b, is_line in candidates if is_line)
    funds, held, busy = free(view), None, ''
    refusals = memo.setdefault('refused', {})
    # what was never refused first, then the one refused longest ago
    for entry, buildings, is_line in sorted(candidates, key=lambda c: refusals.get(c[0]['name'], -1)):
        name = entry['name']
        state = None if dead(memo, name) else ask.research(name)
        if dead(memo, name) or state == 'done':
            continue
        if state == 'under way' or _taken(view, entry):
            busy = busy or '%s under way' % name
            continue
        if is_line and going:
            busy = busy or '%s under way' % going
            continue
        if paused(memo, view.t) or waits(memo, view.t, name):
            continue
        if not entry['ok'] and entry['why'] not in PASSING:
            why = worse(why, '%s: %s' % (name, entry['why']))
            continue
        room = open_queues(view, {}, buildings)
        if not room:
            busy = busy or 'the queues are full'
            continue
        cost = entry['cost']
        if not cost:
            why = worse(why, 'the price of %s cannot be read' % name)
            continue
        short = short_of(funds, cost)
        want = Want(_verb(entry, room[0]), cost, name)
        # the age is saved for longer: the later rules would spend its food again and again. But not without end, or a
        # resource that only trickles in would stop all other research
        if short and _too_long(view, memo, name, cost, funds, AGE_LONG_S if name == age else LONG_S):
            held = held or (name, short)
            continue
        if not short:
            memo.get('since', {}).pop(name, None)
        if held:
            if short:
                continue                            # only what can be bought now goes ahead
            return [want], '%s ahead of %s (%s)' % (name, held[0], held[1]), '', live
        return [want], 'saving for %s' % name if short else '', '', live
    if held:
        why = Wait('%s: %s' % held)
    if busy and not unknown:
        why = Wait(busy)        # with something under way, what else is not to be had now may follow
    return [], busy or why, why, live


def _quiet(memo, wants, why):
    """A single refusal since something last went through waits its turn while something else is bought, saved for or
    under way: it is not stuck yet."""
    if memo.get('run') != 1 or not wants and not isinstance(why, Wait):
        return ()
    return set(memo.get('refusing', ())) - {w.text for w in wants}


def research(view, ask, cfg, memo):
    """One technology at a time: the next age as soon as it is offered, else the next of `order`."""
    wants, word, why, live = _buy_one(view, ask, memo, cfg['order'], cfg['ages'])
    return said(view, memo, wants, word, why, saves=True, live=live.__contains__, quiet=_quiet(memo, wants, why))


def pop_cap(view, ask, cfg, memo):
    """Military research when the population is within `margin` of the limit."""
    if view.pop_cap - view.pop > cfg['margin']:
        tech_replies(view, memo)
        return said(view, memo, [], '', '', live=lambda key: False)
    bought = memo.get('bought')                     # (name, the limit) as it was bought
    wants, word, why, live = _buy_one(view, ask, memo, ['military'], False)
    if bought and ask.research(bought[0]) == 'done' and view.pop_cap <= bought[1]:
        most = "the population limit is at the match's maximum"
        full = most if view.pop >= view.pop_cap else ''                 # nothing raises it
        return said(view, memo, [], most, full, live=lambda key: False)
    if wants:
        memo['bought'] = wants[0].text, view.pop_cap
    return said(view, memo, wants, word, why, saves=True, live=live.__contains__)


def upgrades(view, ask, cfg, memo):
    """Buys what finished buildings offer beside units, one a building; a government is the agent's to choose."""
    tech_replies(view, memo)
    skip = {s.strip().lower() for s in cfg['skip']}
    found = [(e, b) for e, b in offers(view, ask, leave_out=(SENATE, LIBRARY))
             if e['kind'] in ('tech', 'upgrade') and e['name'].lower() not in skip and
             not WONDER_FIRST <= e['type'] <= WONDER_LAST and           # a Wonder is the agent's to weigh
             e['type'] not in CITY_CENTERS]                 # a city grows by itself: its button is never lit
    live = {e['name'] for e, _b in found}
    wants, why = buy_offers(view, memo, found)
    return said(view, memo, wants, '' if wants else why, why, live=live.__contains__)


def buy_offers(view, memo, found):
    """([Want] for those of `found` (planshared.offers) that can be paid, one a building, why not the rest)."""
    funds, used, wants, why = free(view), set(), [], ''
    for entry, buildings in found:
        name = entry['name']
        if dead(memo, name) or _taken(view, entry) or any(w.text == name for w in wants):
            continue
        if waits(memo, view.t, name):       # one the game refuses holds up none of the others
            continue
        if not entry['ok'] and entry['why'] not in PASSING:
            continue
        room = [b for b in open_queues(view, {}, buildings) if b['id'] not in used]
        if not room:
            why = worse(why, Wait('the queues are full'))
            continue
        cost = entry['cost']
        short = short_of(funds, cost) if cost else 'the price of %s cannot be read' % name
        if short:
            why = worse(why, short)
            continue
        spend(funds, cost)
        used.add(room[0]['id'])
        wants.append(Want(_verb(entry, room[0]), cost, name))
    return wants, why


def _order(setting, value):
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError('%s is a list of %s or technology names' % (setting, ', '.join(LINES)))
    return value


def _ages(setting, value):
    if not isinstance(value, bool):
        raise ValueError('%s is true or false, not %r' % (setting, value))
    return value


def _skip(setting, value):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError('%s is a list of technology names' % setting)
    return value


RULES = {
    'research': Rule(research, {'order': list(LINES), 'ages': True}, saves=True,
                     kinds={'order': _order, 'ages': _ages}),
    'upgrades': Rule(upgrades, {'skip': []}, kinds={'skip': _skip}),
    'pop-cap': Rule(pop_cap, {'margin': 8}, saves=True, kinds={'margin': number}),
}
