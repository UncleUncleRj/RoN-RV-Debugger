"""plancrews: each city's builders: Citizens who only build and repair, so that nobody is called away from a farm, a camp
or a mine for it. The rule `builders`, and who is one. Behaviour: docs/standing-orders.md, section 6.

Who builds what is chosen where every order's Citizens are (planpickunits.pick): the builders of the city first, then
those free elsewhere. The rule finds the builders, names their groups, and brings those with nothing to do together at
the sites that are left anywhere in the nation. Pure, as planrules.py.
"""
import math
from dataclasses import replace

import planpickunits
import roster
from plan import Want
from planrule import Rule, heard, number, said, waits
from planshared import slug, threatened

PER = 2                 # builders a city
FROM = 8                # Citizens there are before the first is made a builder: until then all gather
SHARE = 3               # at most one Citizen in this many is one
DRAFT_S = 45.0          # game seconds a city waits for an idle Citizen before one who gathers is made its builder
SPARE_S = 4.0           # game seconds a builder is free before it leaves for another city's site
SITE_MOST, WONDER_MOST = 5, 10          # builders and others on one site at most
GATHERED = (0x1A1, 0x1A2, 0x1A3)        # farms, camps and mines: built by those who will gather there
GROUP = 'builders'


def _short(view, crew, per, citizens):
    """[city] that lack a builder, one entry for each, the city with the fewest first."""
    most = len(citizens) // SHARE if len(citizens) >= FROM and not planpickunits.opening(view) else 0
    have = {c['index']: sum(city == c['index'] for _born, city in crew.values()) for c in view.cities}
    out = []
    for n in range(per):
        out += [c for c in view.cities if have[c['index']] <= n and not threatened(view, c['tx'], c['ty'])]
    return out[:max(most - len(crew), 0)]


def _recruit(view, memo, crew, per):
    """New builders for the cities that lack some: an idle Citizen near, or after DRAFT_S one who gathers."""
    citizens = [u for u in view.units if roster.is_citizen(u)]
    held = {u['id'] for u in citizens if u['id'] in crew or u.get('taken') or u.get('inside') or
            threatened(view, u['x'], u['y'])}
    since, short = memo.setdefault('short', {}), _short(view, crew, per, citizens)
    for index in set(since) - {c['index'] for c in short}:
        del since[index]
    plain = replace(view, builders={})                  # those just found are held
    for c in short:
        waited = view.t - since.setdefault(c['index'], view.t)
        idle = [u for u in citizens if u['id'] not in held and u['idle']]
        near = (c['tx'], c['ty'])
        if idle:
            found = [min(idle, key=lambda u: (math.dist((u['x'], u['y']), near), u['id']))['id']]
        elif waited >= DRAFT_S:
            found = planpickunits.pick(plain, near, 1, {}, held, set(view.sought), kind='citizen')[0]
        else:
            continue
        for i in found:
            held.add(i)
            crew[i] = next(u.get('born') for u in citizens if u['id'] == i), c['index']


def _elsewhere(view, crew, u):
    """Whether the builder is at a site outside its city, or on its way there."""
    if not u.get('builds') or u['builds'][0] != view.me:
        return bool(u.get('builds'))
    site = next((b for b in view.buildings if b['id'] == u['builds'][1]), None)
    return bool(site) and planpickunits.city_at(view, site['x'], site['y']) != crew[u['id']][1]


def _sites(view, memo):
    """{site: how many more it takes} of what is going up anywhere, Wonders too."""
    on = {}
    for u in view.units:
        if u.get('builds') and u['builds'][0] == view.me:
            on[u['builds'][1]] = on.get(u['builds'][1], 0) + 1
    wonders = {w['id'] for w in view.wonders if w['who'] == view.me}
    out = {}
    for b in view.buildings:
        room = (WONDER_MOST if b['id'] in wonders else SITE_MOST) - on.get(b['id'], 0)
        if b['built'] is False and room > 0 and b['type_index'] not in GATHERED and \
                b['id'] not in view.paused_sites and not waits(memo, view.t, b['id']) and \
                not threatened(view, b['x'], b['y']):
            out[b['id']] = room
    return out


def _lend(view, memo, crew):
    """[Want] that brings the builders who have been free for SPARE_S to the sites that take more, the nearest first."""
    spare, sites = memo.setdefault('spare', {}), _sites(view, memo)
    ready = [u for u in view.units if u['id'] in crew and u['idle'] and not u.get('taken')]
    for i in set(spare) - {u['id'] for u in ready}:
        del spare[i]
    where, sent = {b['id']: b for b in view.buildings if b['id'] in sites}, {}
    for u in ready:
        if view.t - spare.setdefault(u['id'], view.t) < SPARE_S or not sites:
            continue
        home = crew[u['id']][1]
        site = min(sites, key=lambda i: (planpickunits.city_at(view, where[i]['x'], where[i]['y']) != home,
                                         math.dist((u['x'], u['y']), (where[i]['x'], where[i]['y'])), i))
        sent.setdefault(site, []).append(u['id'])
        sites[site] -= 1
        if not sites[site]:
            del sites[site]
    return [Want({'verb': 'build', 'ids': ids, 'target': site}, {},
                 '%d builders to %s #%d' % (len(ids), where[site]['type'], site)) for site, ids in sent.items()], sent


def _groups(view, memo, crew, sent):
    """[Want] that names them: @builders-CITY at home, @builders the ones at work together away from it."""
    names = {c['index']: '%s-%s' % (GROUP, slug(c['name'])) for c in view.cities}
    off = {i: site for site, ids in sent.items() for i in ids}
    wrong = {}
    for u in view.units:
        if u['id'] not in crew:
            continue
        away = _elsewhere(view, crew, dict(u, builds=(view.me, off[u['id']])) if u['id'] in off else u)
        name = GROUP if away else names.get(crew[u['id']][1])
        if name and u.get('group') != name:
            wrong.setdefault(name, []).append(u['id'])
    return [Want({'op': 'group', 'name': name, 'ids': ids, 'add': True}, {}, 'group %s' % name)
            for name, ids in sorted(wrong.items()) if not waits(memo, view.t, ('group', name))]


def builders(view, ask, cfg, memo):
    """From the second city on, `per` Citizens a city only build and repair.
    What the list and the other rules put up is theirs. In the opening everyone gathers. Those with nothing to do at home work together on what is left to build anywhere, Wonders too."""
    for want, kind in memo.get('replies', ()):
        group = want.args.get('op') == 'group'
        heard(memo, view.t, ('group', want.args['name']) if group else want.args['target'], want.text, kind)
    cities = {c['index'] for c in view.cities}
    crew = memo['crew'] = {i: (next(u.get('born') for u in view.units if u['id'] == i), city)
                           for i, city in planpickunits.crews(memo, view).items() if city in cities}
    _recruit(view, memo, crew, cfg['per'])
    lent, sent = _lend(view, memo, crew)
    wants = _groups(view, memo, crew, sent) + lent
    ready = sum(u['id'] in crew and u['idle'] for u in view.units)
    word = '%d, %d with nothing to build' % (len(crew), ready) if crew and ready else ''
    return said(view, memo, wants, word, '', live=lambda key: True)


RULES = {'builders': Rule(builders, {'per': PER}, kinds={'per': number})}
