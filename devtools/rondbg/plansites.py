"""plansites.py: the plan's work on building sites: the one a build order names, and cancelling one.

Part of the plan book (plan.py). Pure: it reads a plan.View.
"""
import math

import planpick
import planstates
from planwords import SITE_VERBS, describe, target_of, verb_of

# the building types that follow one another
LINES = (('Stable', 'Auto Plant'), ('Siege Factory', 'Factory'), ('Dock', 'Anchorage', 'Shipyard'),
         ('Tower', 'Keep', 'Stockade', 'Bunker'), ('Fort', 'Castle', 'Fortress', 'Redoubt'))
ONE_A_NATION = ('Senate',)
# BUILD_FLAGS j in the game's buildingrules.xml: a city takes one
ONE_A_CITY = ('University', 'Granary', 'Lumber Mill', 'Smelter', 'Refinery', 'Library', 'Market', 'Temple', 'Senate')
RAMP = 0.15             # a type costs more with each one you have: the most reckoned for one sent just before
CREW = {0x1A1: 1, 0x1A2: 4, 0x1A3: 4}   # type -> the Citizens its site takes: they gather there once it stands


def line(name):
    return next((ln for ln in LINES if name in ln), (name,))


def in_menu(name, menu):
    """What the build menu calls the building `name` now, when it holds a later or earlier one of its line instead (a
    Fort is a Castle, a Fortress, a Redoubt with the ages); None when the menu has it by its name, or none of them.
    menu: the names the menu holds."""
    word = str(name).strip().lower()
    mine = next((ln for ln in LINES if word in (n.lower() for n in ln)), ())
    there = {str(n).lower() for n in menu}
    if not mine or word in there:
        return None
    return next((n for n in mine if n.lower() in there), None)


def own_building(o, ask):
    """An order to build by a name the menu holds no more takes the one of the line that it does hold; its text says
    both."""
    wanted = o.args.get('type')
    if o.args.get('army') or verb_of(o.args) != 'build' or wanted is None or len(line(str(wanted).strip().title())) < 2:
        return
    now = in_menu(wanted, [m['name'] for m in ask.menu()])
    if now:
        o.args = dict(o.args, type=now)
        o.text = describe(dict(o.args, type='%s (%s here)' % (wanted, now)))


def home(view, b):
    """The city a building counts for: its own, else (outside every circle) the nearest."""
    if any(c['index'] == b['city'] for c in view.cities):
        return b['city']
    return nearest(view, b['x'], b['y'])


def nearest(view, x, y):
    """The index of the city nearest the tile, None with no city."""
    best = min(view.cities, key=lambda c: math.dist((x, y), (c['tx'], c['ty'])), default=None)
    return best and best['index']


def reach(view, x, y):
    """The cities a building at the tile may count for: the nearest and those whose circle it is in."""
    return {nearest(view, x, y)} | {c['index'] for c in view.cities
                                    if math.dist((x, y), (c['tx'], c['ty'])) <= c['radius']}


def named_site(args, view):
    """((player, id), known, the site) of an order with a building as its target. known False: nothing is
    known of it; known and no site: it is gone."""
    key = target_of(args, view.me)
    if key[0] == view.me:
        return key, True, next((b for b in view.buildings if b['id'] == key[1]), None)
    return key, key in view.ally_sites, view.ally_sites.get(key)


def first_seen(o, site):
    """Whether site is the one order o named. The first sighting is kept: the game gives a gone building's number to
    another, which differs in type or tile."""
    at = site['x'], site['y']
    if o.site_at is None:
        o.index, o.site_name, o.site_at = site.get('type_index'), site['type'], at
    return (o.index, o.site_name, o.site_at) == (site.get('type_index'), site['type'], at)


def see(orders, view):
    """Keep what the site is that each waiting order joins or stops, while it is in view: a race lost later is then
    told by the wonder's name, and another building under its number is not taken for it."""
    for o in orders:
        if o.state == 'waiting' and verb_of(o.args) in ('build', *SITE_VERBS) and o.args.get('target') is not None:
            site = named_site(o.args, view)[2]
            if site:
                first_seen(o, site)


def finished(args, view):
    """Whether the site a build names by target stands finished."""
    if args.get('target') is None:
        return False
    site = named_site(args, view)[2]
    return bool(site) and site.get('built') is not False


def join(o, args, view):
    """plan.Book's preparing of a build with a target, Citizens to a site already there: the site's tile, None while
    it is not known. o: the order."""
    key, known, site = named_site(args, view)
    if not known:                       # else the order tool checks it
        return None
    if site is None or not first_seen(o, site):
        raise planpick.Failed(planstates.race_lost(view, o.index, o.site_name) or '#%d is gone' % key[1])
    if site.get('built') is not False:
        raise planpick.Failed('#%d is already finished; use repair' % key[1])
    return site['x'], site['y']


def ramped(cost, sent):
    """What one more building costs after `sent` others of the type at the same moment, which its price does not count."""
    return {r: math.ceil(v * (1 + RAMP * sent)) for r, v in cost.items()} if sent else cost


def standing(view, index, city):
    """For a build the city has no spot for: why it waits when one of the type is going up there; planpick.There when
    one stands. '' otherwise, and for the types a city takes several of."""
    here = [b for b in view.buildings if b['type_index'] == index and b['type'] in ONE_A_CITY and home(view, b) == city]
    if any(b['built'] is not False for b in here):
        raise planpick.There(planpick.STANDS)
    return '#%d is going up there' % here[0]['id'] if here else ''


def percent_of(view, site):
    """How far your building site is, None when that is not known."""
    percent = site.get('percent')
    if percent is None:
        percent = next((w['percent'] for w in view.wonders if w['who'] == view.me and w['id'] == site['id']), None)
    return percent


def paid_back(percent):
    return 'the %snot built is paid back' % ('part ' if percent is None else '%d%% ' % (100 - percent))


def cancel_site(number, tr, view, buildings, used):
    """(the disband's arguments, how the report names what it cancels) for an undone build's site while it stands
    unfinished; None when there is nothing to cancel. buildings: id -> building."""
    planstates.find_site(tr, view, used)
    site = buildings.get(tr.site)
    # the id may be another building's by now: the game gives a gone one's number again
    if not site or site.get('built') is not False or not planstates.is_site(tr, site):
        return None
    percent = percent_of(view, site)
    how = 'cancelled%s, %s' % ('' if percent is None else ' at %d%%' % percent, paid_back(percent))
    return ({'verb': 'disband', 'ids': [tr.site], 'unfinished': True},
            'order %d dropped: %s #%d %s' % (number, site['type'], tr.site, how))
