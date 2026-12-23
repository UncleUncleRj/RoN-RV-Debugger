"""planrules_recover: the pack's rule `recover`: after an attack the Citizens who hid in buildings go back to work.
Behaviour: docs/standing-orders.md, section 6.

Pure, as planrules.py. What is damaged is the rule `repair`'s, and Citizens who died are the rule `citizens`'s to
replace.
"""
import roster
from plan import Want
from planrule import Rule, heard, refused_lately, said, waits
from planshared import threatened
from plansites import home as home_of

CALM_S = 10.0           # game seconds without an enemy soldier near until they come out


def recover(view, ask, cfg, memo):
    """Citizens hiding in buildings come out once the enemy soldiers are gone.
    That is 10 s without one near."""
    for want, kind in memo.get('replies', ()):
        for i in want.args['ids']:
            heard(memo, view.t, i, want.text, kind)
    houses = {b['id']: b for b in view.buildings}
    hidden = {}                                 # city -> the Citizens inside its buildings
    for u in view.units:
        if roster.is_citizen(u) and u['job'] == 'inside' and u['at'] in houses and not u.get('taken'):
            hidden.setdefault(home_of(view, houses[u['at']]), []).append(u)
    since = memo.setdefault('calm', {})         # city -> game time no enemy has been near since
    for city in set(since) - set(hidden):
        del since[city]
    wants = []
    for city, units in hidden.items():
        if any(threatened(view, houses[u['at']]['x'], houses[u['at']]['y']) for u in units):
            since.pop(city, None)
        elif view.t - since.setdefault(city, view.t) >= CALM_S:
            wants += _call_out(view, memo, units)
    live = {u['at'] for units in hidden.values() for u in units} | {u['id'] for units in hidden.values() for u in units}
    quiet = {'the all clear'}                   # refused where no alarm was raised: they are called out one by one
    return said(view, memo, wants, '%d Citizens hide' % sum(map(len, hidden.values())) if hidden else '', '',
                live=live.__contains__, quiet=quiet)


def _call_out(view, memo, units):
    """[Want]: the all clear, which sends them all back to what they did; refused, no alarm holds them, and each is told
    to come out."""
    house = min(u['at'] for u in units)
    if not refused_lately(memo, view.t, house):
        return [] if waits(memo, view.t, house) else [
            Want({'verb': 'all-clear', 'ids': [house]}, {}, 'the all clear')]
    ids = sorted(u['id'] for u in units if not waits(memo, view.t, u['id']))
    return [Want({'verb': 'come-out', 'ids': ids}, {}, 'Citizens out of the buildings')] if ids else []


RULES = {'recover': Rule(recover)}
