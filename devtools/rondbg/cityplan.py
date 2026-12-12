"""cities: one of each building in every city (docs/buttons.md, part G).

What a city can still have comes from the game's own build menu: a Citizen's options on the build pages (Options
mode 1, BUILD_OPTIONS; mode_data 0 economy, 1 military, 2 wonders; UnitOut::make_options), whose entries carry the
building type and the dimmed flag (type_avail < 4, or the city limit). Each building's city is BuildData::city
(+0x72). A type the city has none of is missing; Wonders are the player's, not the city's, and founding a city
(Small City) is not a building of the city: both are listed apart.
"""

CITY_TYPE = 0x19E                   # Small City: the build menu's "found a new city" (do_city_gather's city type)
WONDER_PAGE = 2


def offered(menu, type_name):
    """menu: {page: [entries]} -> [{'type', 'name', 'page', 'disabled'}] in the menu's order, each type once."""
    out, seen = [], set()
    for page in sorted(menu):
        for e in menu[page]:
            t = e.get('type', -1)
            if t is None or t < 0 or t in seen:
                continue
            seen.add(t)
            out.append({'type': t, 'name': type_name(t) or 'type %d' % t, 'page': page,
                        'disabled': bool(e.get('disabled'))})
    return out


def city_plan(city, buildings, offer):
    """-> {'has': {name: count}, 'missing': [{'name', 'type'}], 'not_yet': [names]} for one city: buildings whose
    BuildData::city is the city's index; missing = offered types (not Wonders, not a new city) with no copy there."""
    mine = [b for b in buildings if b.get('city') == city['index']]
    has, types = {}, set()
    for b in mine:
        has[b['type']] = has.get(b['type'], 0) + 1
        types.add(b.get('type_index'))
    missing, not_yet = [], []
    for o in offer:
        if o['page'] == WONDER_PAGE or o['type'] == CITY_TYPE or o['type'] in types:
            continue
        if o['disabled']:
            not_yet.append(o['name'])
        else:
            missing.append({'name': o['name'], 'type': o['type']})
    return {'has': has, 'missing': missing, 'not_yet': not_yet}


def wonders(offer):
    """-> (Wonders you can build now, Wonders not yet), by name."""
    w = [o for o in offer if o['page'] == WONDER_PAGE]
    return [o['name'] for o in w if not o['disabled']], [o['name'] for o in w if o['disabled']]


def has_text(has):
    """{name: count} -> 'Barracks, 2 Farm, Granary': by name, a count only when over one."""
    return ', '.join(('%d %s' % (n, name)) if n > 1 else name for name, n in sorted(has.items()))
