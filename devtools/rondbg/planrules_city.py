"""planrules_city: the pack's rule `cities`: one more city as soon as the game allows it. Behaviour:
docs/standing-orders.md, section 6.

Pure, as planrules.py. Where it goes is the engine's to rank (cityspots.py, through Ask.site).
"""
import planpause
import planpick
import planpickunits
from cityplan import CITY_TYPE
from plan import SPOTS, Want
from planclaims import pay_s
from planrule import Rule, Wait, dead, free, heard, said, short_of, shown, waits, worked_on
from planshared import near_enemy

BUILDERS = 4            # builders or idle Citizens it takes; with neither, planpickunits.BUILDERS from their work
SAVE_S = 30.0           # game seconds of income its price may be away to be kept back


def _replies(view, memo):
    """Works the answers to the last sends into memo. memo['tiles']: those refused; the next is tried at once, and after
    SPOTS of them in a row not for a while (planrule.waits)."""
    tiles, tries = memo.setdefault('tiles', []), memo.setdefault('tries', 0)
    for want, kind in memo.get('replies', ()):
        if want.args.get('target') is not None:
            heard(memo, view.t, ('join', want.args['target']), want.text, kind)
            continue
        tile = want.args['x'], want.args['y']
        if kind == 'blocked':
            tiles.append(tile)
            memo['tries'] = tries = tries + 1
            if tries < SPOTS:
                continue
        if kind != 'held':
            memo['tries'] = tries = 0
        heard(memo, view.t, CITY_TYPE, want.args['type'], kind, want.args['type'],
              have=any(b['type_index'] == CITY_TYPE for b in view.buildings))
        if kind == 'ok' and view.cities:
            memo.setdefault('sites', {})[want.args['type'], view.cities[0]['index']] = view.t, tile
    shown(view, memo)


def _hands(view, tile):
    held = {u['id'] for u in view.units if u.get('taken') or near_enemy(view, u['x'], u['y'])}
    return planpickunits.pick(view, tile, None, {}, held, set(view.sought), kind='citizen', few=BUILDERS,
                              builds=True)[0]


def _spot(view, ask, name, tiles):
    """(the best tile with no enemy near, why there is none)."""
    skip, near = list(tiles), ''
    for _ in range(SPOTS):
        tile = ask.site(name, None, skip=tuple(skip))
        if tile is None:
            break
        if not near_enemy(view, *tile):
            return tile, ''
        skip.append(tile)
        near = Wait('an enemy is near')
    return None, near or 'you may found one more city, but no spot near yours takes it'


def _found(view, ask, memo, name):
    """(wants, why none) for a new site."""
    if dead(memo, name) or waits(memo, view.t, CITY_TYPE):
        return [], ''
    cost = ask.price(name, 'build')
    if cost is None:
        return [], 'the price of %s cannot be read' % name
    short = short_of(free(view), cost)
    if short and pay_s(view, free(view), cost) > SAVE_S:
        return [], short
    tile, why = _spot(view, ask, name, memo['tiles'])
    if tile is None:
        return [], why
    ids = _hands(view, tile)
    if not ids:
        return [], Wait('no Citizen free')
    return [Want({'verb': 'build', 'ids': ids, 'type': name, 'x': tile[0], 'y': tile[1]}, cost, name)], short


def cities(view, ask, cfg, memo):
    """Founds one more city as soon as the game allows it, at the best spot near yours, one at a time."""
    _replies(view, memo)
    sites = [b for b in view.buildings if b['type_index'] == CITY_TYPE and b['built'] is False]
    on, wants, why = worked_on(view), [], ''
    left = [b for b in sites if b['id'] not in on | view.paused_sites | view.listed_sites and
            not near_enemy(view, b['x'], b['y']) and not waits(memo, view.t, ('join', b['id']))]
    offer = next((m for m in ask.menu() if m['type'] == CITY_TYPE and m['why'] != planpick.WHY['other']), None)
    # an order of the list for one comes first, and one the agent cancelled is not put up again
    listed = any(ask.resolve(n, 'build') == CITY_TYPE for n in view.planned)
    barred = any(s['type_index'] == CITY_TYPE for s in planpause.cancelled(view, 'cities'))
    if left:
        ids = _hands(view, (left[0]['x'], left[0]['y']))
        wants = [Want({'verb': 'build', 'ids': ids, 'target': left[0]['id']}, {},
                      'Citizens to %s #%d' % (left[0]['type'], left[0]['id']))] if ids else []
        why = '' if ids else Wait('no Citizen free')
    elif offer and not (sites or memo.get('sites') or listed or barred):
        wants, why = _found(view, ask, memo, offer['name'])
    live = {('join', b['id']) for b in sites} | ({CITY_TYPE} if offer else set())
    return said(view, memo, wants, '', why, saves=True, live=live.__contains__)


RULES = {'cities': Rule(cities, saves=True)}
