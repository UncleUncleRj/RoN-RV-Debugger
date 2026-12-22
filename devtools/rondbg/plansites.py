"""plansites.py: the plan's work on building sites: which Citizens go to one, and cancelling one.

Part of the plan book (plan.py). Pure: it reads a plan.View.
"""
import math

import planpick
import planstates
from ordertables import RES_NAMES
from planwords import target_of, verb_of


def builders(view, tile, taken):
    """Citizens for a build nobody was named for: 1 to 2 idle ones, else those gathering what is most plentiful."""
    free = [u for u in view.units if u['type'] == 'Citizen' and u['id'] not in taken]
    pool = [u for u in free if u.get('idle')]
    if not pool:
        most = max(RES_NAMES, key=lambda r: view.treasury.get(r, 0))
        pool = [u for u in free if u.get('gathers') == most] or free
    pool = sorted(pool, key=lambda u: math.dist((u['x'], u['y']), tile))
    return [u['id'] for u in pool[:2]]


def joiners(view, site, spot, count, taken):
    """Up to count Citizens more for a site: idle ones first, then the nearest to spot (None: not known), none that
    builds there already. site: (player, id)."""
    free = [u for u in view.units if u['type'] == 'Citizen' and u['id'] not in taken and not u.get('inside') and
            u.get('builds') != site]
    free.sort(key=lambda u: (not u.get('idle'), math.dist((u['x'], u['y']), spot) if spot else 0))
    return [u['id'] for u in free[:count]]


def _named_site(args, view):
    """((player, id), known, the site) of a build with a target. known False: nothing is known of it; known and no
    site: it is gone."""
    key = target_of(args, view.me)
    if key[0] == view.me:
        return key, True, next((b for b in view.buildings if b['id'] == key[1]), None)
    return key, key in view.ally_sites, view.ally_sites.get(key)


def _first_seen(o, site):
    """Whether site is the one order o named. The first sighting is kept: the game gives a gone building's number to
    another, which differs in type or tile."""
    at = site['x'], site['y']
    if o.site_at is None:
        o.index, o.site_name, o.site_at = site.get('type_index'), site['type'], at
    return (o.index, o.site_name, o.site_at) == (site.get('type_index'), site['type'], at)


def see(orders, view):
    """Keep what each waiting join order's site is while it is in view: a race lost later is then told by the
    wonder's name, and another building under its number is not taken for it."""
    for o in orders:
        if o.state == 'waiting' and verb_of(o.args) == 'build' and o.args.get('target') is not None:
            site = _named_site(o.args, view)[2]
            if site:
                _first_seen(o, site)


def finished(args, view):
    """Whether the site a build names by target stands finished."""
    if args.get('target') is None:
        return False
    site = _named_site(args, view)[2]
    return bool(site) and site.get('built') is not False


def join(o, args, view, taken):
    """plan.Book's preparing of a build with a target, Citizens to a site already there: (args, cost, why it cannot
    go yet). o: the order; taken: unit ids it may not have."""
    key, known, site = _named_site(args, view)
    if known:                       # else the order tool checks it
        if site is None or not _first_seen(o, site):
            raise planpick.Failed(planstates.race_lost(view, o.index, o.site_name) or '#%d is gone' % key[1])
        if site.get('built') is not False:
            raise planpick.Failed('#%d is already finished; use repair' % key[1])
    if not args.get('ids'):
        spot = (site['x'], site['y']) if site else None
        args['ids'] = joiners(view, key, spot, int(args.get('count') or 1), taken)
        if not args['ids']:
            return args, {}, 'no Citizen free'
    return args, {}, ''


def cancel_site(number, tr, view, buildings, used):
    """(the disband's arguments, how the report names what it cancels) for an undone build's site while it stands
    unfinished; None when there is nothing to cancel. buildings: id -> building."""
    planstates.find_site(tr, view, used)
    site = buildings.get(tr.site)
    # the id may be another building's by now: the game gives a gone one's number again
    if not site or site.get('built') is not False or not planstates.is_site(tr, site):
        return None
    percent = next((w['percent'] for w in view.wonders if w['who'] == view.me and w['id'] == tr.site), None)
    if percent is None:
        how = 'cancelled, the part not built is paid back'
    else:
        how = 'cancelled at %d%%, the %d%% not built is paid back' % (percent, 100 - percent)
    return ({'verb': 'disband', 'ids': [tr.site], 'unfinished': True},
            'order %d dropped: %s #%d %s' % (number, site['type'], tr.site, how))
