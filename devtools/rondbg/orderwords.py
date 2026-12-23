"""The order tool's words: refusal lines, why a building cannot queue, costs and the stock in text.

Part of the order tool (orders.py). The 'order' job answers with a refusal code when a check the game makes just
before the command says no; refusal() turns that code into the one line the reply gives, with the cost against your
stock for 'pay' and each building's own reason for a refused train or research. queue_why() and the cost helpers
give the same words to `options` and `can` (buttons.py, buttonops.py) and to the diplomacy refusals (diplomacy.py).
"""
from ordertables import RES_LETTERS, RES_NAMES, RETRY_S

# the one line for a target that is not there, or (In sight) not seen: the same words, so a refusal never tells
# whether a hidden object exists
HIDDEN = 'target %s: nothing there that you can see (dead, gone, or not in sight)'

UNREAD = 'cannot be read now'        # ends a refusal that the next try may not give

# the job's refusal codes -> one line ({t}: the type's name, {o}: the object)
REFUSED = {
    'not_accepted': 'the game takes no orders now (CommandManager::check_accept_issue said no: a replay, or not '
                    'connected online)',
    'no_valid': 'none of these can take the order now (dead, not yours, or not the leader of its squad)',
    'pay': 'too few resources for {t}',
    'avail': '{t} is not available to you (prerequisites, age or nation)',
    'researched': '{t} is already researched',
    'researching': '{t} is being researched (it is in a queue of yours)',
    'can_queue': 'none of these buildings can queue {t} now (wrong building, queue full, or too few resources)',
    'full': 'building {o} is full: no room for more gatherers',
    'city_limit': '{t}: you are at your city limit; the next level of Civic research raises it',
    'no_type': 'type {t} does not exist',
    'unchecked': 'the check for {t} could not be made (an unknown function in its place), so nothing was sent',
    'package_full': 'this turn\'s command package stayed full (0x200 bytes) for %g s: try again' % RETRY_S,
    'dropped': 'the game kept the group but dropped the command (the package was full)',
    'spell_invalid': '{t}: the game would not cast it now (GroupOut::validate_spell said no, as on a click: the '
                     "target's kind, side or place; the game's reason is in its message log)",
    'size_mismatch': 'the package grew by a size no layout explains, so the order is not called sent',
    'finished': 'the building is finished, or that cannot be read: the cancel was not sent (a disband would raze it)',
    'disband_invalid': 'the game would not disband this (GroupOut::validate_disband said no, as on a click: one '
                       'building at a time, a City Center with buildings left, a raze already under way, or a '
                       "building that cannot be razed now; the game's reason is in its message log)",
    'trade_invalid': 'the game would not set up this trade route (Console::verify_trade said no, as on a click: an '
                     "enemy's city, no city of yours on the route, or its routes are full; the game's reason is in "
                     'its message log)',
    'peace': 'that tile is the territory of a player you are at peace with: the game bombards only enemy or neutral '
             'ground you are at war with (declare war first, or pick another tile)',
    'not_map_unit': 'the target is not a unit on the map (inside a building or ship, or not a unit): the game follows '
                    'only units it can see on the map',
    'target_gone': 'the target is gone (dead or no longer there)',
    'no_garrison': '{o} takes no garrison (BuildTypeData::get_garrison_limit is 0): flee to a building that holds '
                   'units (a City Center, a fort, a tower)',
    'no_carry': 'the target cannot carry aircraft (ObjectData::can_carry): transfer to an Airbase or a carrier of '
                'yours',
}


# why a building cannot queue a type now (the read `can`), in the words the order refusals use
WHY = {'avail': 'not available to you yet', 'researched': 'already researched', 'researching': 'being researched',
       'pay': 'too few resources', 'full': "the building's queue is full", 'here': 'not available here now',
       'other': 'cannot be queued now', 'building': 'the building is still being built'}


def queue_why(it):
    """One 'can' job item -> None (can be queued now) or the reason, checked in the order refusals check."""
    if it.get('active') is False:      # a construction site: can_make says no first, whatever else holds
        return WHY['building']
    if it.get('researched'):
        return WHY['researched']
    if it.get('avail') != 4:
        return WHY['avail']
    if it.get('researching'):
        return WHY['researching']
    if it.get('pay') is False:
        return WHY['pay']
    if not it.get('can_queue'):
        return {1: WHY['here'], 2: WHY['full'], 5: WHY['pay']}.get(it.get('queue_fail'), WHY['other'])
    return None


def cost_dict(cost):
    """[6 amounts] -> {'food': 50, ...} without the zeros; None when not read."""
    if not cost:
        return None
    return {RES_NAMES[i]: int(v) for i, v in enumerate(cost[:6]) if v}


def cost_text(cost):
    """{'food': 50, 'timber': 20} -> '50f 20t'; 'free' when empty, 'cost not read' for None."""
    if cost is None:
        return 'cost not read'
    if not cost:
        return 'free'
    return ' '.join('%d%s' % (v, RES_LETTERS[RES_NAMES.index(k)]) for k, v in cost.items())


def refusal(code, type_name=None, obj=None, res=None, needs=''):
    """One refusal line. needs: the technologies that are missing (needops.py), said in place of the general words. res: the job's result; for 'pay' its cost and stock say what is short (unit and building
    costs rise with how many you have, so a cost is never guessed from a list)."""
    line = 'refused: ' + REFUSED.get(code, 'the order job said %s' % code).format(t=type_name or '?', o=obj)
    if needs and code == 'avail':
        line = 'refused: %s needs %s' % (type_name or '?', needs)
    elif needs and code == 'city_limit':
        line = 'refused: %s: you are at your city limit; %s raises it' % (type_name or '?', needs)
    if code == 'pay' and res:
        line += pay_detail(res.get('cost'), res.get('stock'))
    if code in ('pay', 'can_queue') and res:
        detail = queue_detail(res.get('buildings'), res.get('sent'), code, type_name)
        if code == 'can_queue' and detail:      # each building's reason replaces the list of possible ones
            line = 'refused: none of these buildings can queue %s now' % (type_name or '?')
        line += detail
    return line


# can_queue's reason (BuildData::queue_fail) for one building, as the order job reads it (hooks/orders.js orderQueueWhy)
QUEUE_WHY = {1: 'does not make {t} (another building makes it, or it is not available here)',
             2: 'has a full queue (a University: at most 7 Scholars inside and queued)',
             5: 'cannot pay for it'}


def queue_detail(buildings, ids, code, type_name=None):
    """Why each building of a refused train or research cannot queue it: ': #2049 is still being built (...)'.
    buildings: the job's per-building reads in the order of ids ({'building', 'active', 'fail'}). For 'pay' only the
    unfinished ones are named: the resources are short anyway, but a construction site would refuse even when paid.
    '' when there is nothing to add."""
    if not buildings:
        return ''
    ids = list(ids or [])
    t = type_name or 'it'
    parts = []
    for i, b in enumerate(buildings):
        who = '#%s' % ids[i] if i < len(ids) else 'building %d' % (i + 1)
        if not b.get('building'):
            why = 'is not a building' if code == 'can_queue' else None
        elif b.get('active') is False:
            why = 'is still being built (a construction site trains and researches nothing until it is finished)'
        elif code == 'can_queue' and isinstance(b.get('fail'), int):
            why = QUEUE_WHY.get(b['fail'], 'cannot queue it now (reason %d)' % b['fail']).format(t=t)
        else:
            why = None                  # nothing read to say: the generic line stays
        if why:
            parts.append('%s %s' % (who, why))
    if not parts:
        return ''
    return ('; and ' if code == 'pay' else ': ') + '; '.join(parts)


def pay_detail(cost, stock):
    """': costs 135f, you have 120f (short 15f)' from the job's cost and stock (6 amounts each); '' when unread."""
    if not cost:
        return ''
    need = [(i, int(v)) for i, v in enumerate(cost[:6]) if v]
    if not need:
        return ''
    text = ': costs %s' % ' '.join('%d%s' % (v, RES_LETTERS[i]) for i, v in need)
    if stock:
        text += ', you have %s' % ' '.join('%d%s' % (int(stock[i]), RES_LETTERS[i]) for i, _v in need)
        short = [(i, v - int(stock[i])) for i, v in need if int(stock[i]) < v]
        if short:
            text += ' (short %s)' % ' '.join('%d%s' % (d, RES_LETTERS[i]) for i, d in short)
    return text
