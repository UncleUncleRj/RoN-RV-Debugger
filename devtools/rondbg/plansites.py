"""plansites.py: the plan's work on building sites: which Citizens go to one, and cancelling one.

Part of the plan book (plan.py). Pure: it reads a plan.View.
"""
import math

import planpick
import planstates
from ordertables import RES_NAMES
from planwords import target_of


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


def join(o, args, view, taken):
    """plan.Book's preparing of a build with a target, Citizens to a site already there: (args, cost, why it cannot
    go yet). o: the order; taken: unit ids it may not have."""
    who, oid = target_of(args, view.me)
    site = None
    if who == view.me:              # an ally's buildings are not in a View: the order tool checks those
        site = next((b for b in view.buildings if b['id'] == oid), None)
        if site is None:
            raise planpick.Failed(planstates.race_lost(view, o.index, o.site_name) or '#%d is gone' % oid)
        if site.get('built') is not False:
            raise planpick.Failed('#%d is already finished; use repair' % oid)
        o.index, o.site_name = site.get('type_index'), site['type']
    if not args.get('ids'):
        spot = (site['x'], site['y']) if site else None
        args['ids'] = joiners(view, (who, oid), spot, int(args.get('count') or 1), taken)
        if not args['ids']:
            return args, {}, 'no Citizen free'
    return args, {}, ''


def cancel_site(number, tr, view, buildings, used):
    """(the disband's arguments, how the report names what it cancels) for an undone build's site while it stands
    unfinished; None when there is nothing to cancel. buildings: id -> building."""
    planstates.find_site(tr, view, used)
    site = buildings.get(tr.site)
    if not site or site.get('built') is not False:
        return None
    percent = next((w['percent'] for w in view.wonders if w['who'] == view.me and w['id'] == tr.site), None)
    if percent is None:
        how = 'cancelled, the part not built is paid back'
    else:
        how = 'cancelled at %d%%, the %d%% not built is paid back' % (percent, 100 - percent)
    return ({'verb': 'disband', 'ids': [tr.site]},
            'order %d dropped: %s #%d %s' % (number, site['type'], tr.site, how))
