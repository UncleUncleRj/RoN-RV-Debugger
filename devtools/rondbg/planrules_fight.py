"""planrules_fight: the pack's fighting rules (defend focus). Behaviour: docs/standing-orders.md, section 6.

`defend` keeps one Fight for each city in trouble: the army that attacks it, wherever that stands, and your soldiers
sent against it, until none of that army is left near and the city has been quiet. It runs before the order list and
may take soldiers from the list's orders. `focus` gives soldiers on their way to attack the targets that matter most.
"""
import math
from dataclasses import dataclass, field

import planfight
from board import SCOUTS
from plan import Want
from planfight import distance, fighter, hostile, rank, support, tile
from planrule import POP_FULL, RETRY_S, Rule, Wait, built, free, heard, said, train, train_replies, waits, worse
from planrules_army import _root_of
from planshared import NEAR_ENEMY, open_queues, queue_sent, queued, slug
from plansites import home as home_of
from planrules import CITY_CENTERS
from planwatch import ARMY, NEAR
from planwords import PASSING, ViewError

QUIET_S = 15.0          # game seconds without an attacker or a hit until a city is safe
LEASH = 30              # tiles past a city's circle its attackers are followed
SAME_ARMY = 6           # tiles: an enemy soldier this near an attacker belongs to it
UNSEEN_S = 10.0         # game seconds an attacker out of sight is still looked for where it was
AT_HAND = 25            # tiles: free soldiers this near the attackers all go, however few those are
LEAST = 6               # soldiers sent at least, against a single one too
ODDS = 2                # and from farther away for each of theirs
CLOSE = 16              # tiles: this near the enemy a soldier gets a target of its own, farther away it attack-moves
MOVED = 6               # tiles the enemy moves until those on their way are sent anew
RESEND_S = 5.0          # game seconds a soldier has to follow an order
ORDERED_FAR = 40        # tiles: soldiers under an order count as this much farther away
PRESSED = 4             # military buildings nearest the fight that train for it
MAKERS = ('Barracks', 'Stable', 'Auto Plant')
FOOT = 'Barracks'
AGAINST_HORSE, AGAINST_FOOT = 'Hoplites', 'Bowmen'      # the lines of heavy and of light infantry
GROUP = 'defend-'
BACK = 'army'           # the group for defenders who had none
FOCUS_NEAR = 12         # tiles a general or Supply Wagon may be from soldiers who are sent at it
FOCUS_MOST = 8          # soldiers sent at one


TO = 'to'


@dataclass
class Fight:
    foes: dict = field(default_factory=dict)        # (player, id) -> (game time last seen, tile)
    blind: tuple = None                             # (game time, tile) of the last hit by one who is not seen
    last: float = 0.0                               # game time there was last an attacker or a hit
    mine: dict = field(default_factory=dict)        # your unit -> its `born`
    goals: dict = field(default_factory=dict)       # your unit -> (what it was sent to, when): a foe's key (player, id)
                                                    # or (TO, x, y)
    came: dict = field(default_factory=dict)        # your unit -> the group it was in
    alarmed: bool = False                           # the Citizens were told to hide



# -- the attackers --------------------------------------------------------------------------------------------------------
def _place(view, x, y):
    """The index of the city whose surroundings the tile is in, or that a building of yours close to it counts for."""
    near = [(math.dist((x, y), (c['tx'], c['ty'])) - c['radius'], c['index']) for c in view.cities]
    if near and min(near)[0] <= NEAR:
        return min(near)[1]
    close = [b for b in view.buildings if max(abs(b['x'] - x), abs(b['y'] - y)) <= NEAR_ENEMY]
    return home_of(view, min(close, key=lambda b: math.dist((x, y), tile(b)))) if close else None


def _attackers(view, fights, armies):
    """Work into the fights who attacks: every enemy soldier near a city or a building of yours, whoever has hit one
    from farther away, and those that stand with them. armies: the enemy's soldiers by (player, id)."""
    def fight(city):
        found = fights.setdefault(city, Fight())
        found.last = view.t
        return found

    known = {key: city for city, f in fights.items() for key in f.foes}
    for key, e in armies.items():
        city = known.get(key, None)
        city = _place(view, e['x'], e['y']) if city is None else city
        if city is not None:
            fight(city).foes[key] = view.t, tile(e)
    others = {(e['who'], e['id']) for e in view.enemies} - set(armies)
    for e in view.events:
        if e['kind'] != 'attacked' or e['who'] != view.me - 1 or not e.get('by_unseen') and e['a'] in (-1, e['who']):
            continue
        city, key = _place(view, e['x'], e['y']), (e['a'] + 1, e['b'])
        if city is None or key in others and not e.get('by_unseen'):
            continue                                    # aircraft, ships, towers and Scouts are not an army's to chase
        if key in armies and not e.get('by_unseen'):
            fight(city).foes[key] = view.t, tile(armies[key])
        else:
            fight(city).blind = view.t, (e['x'], e['y'])
    for f in fights.values():
        spots = [spot for _at, spot in f.foes.values()]
        for key, e in armies.items():
            if key not in f.foes and any(math.dist(tile(e), s) <= SAME_ARMY for s in spots):
                f.foes[key] = view.t, tile(e)


def _forget(view, fights, armies):
    """Let go of attackers who are dead, out of sight for long or driven off beyond the leash."""
    cities = {c['index']: c for c in view.cities}
    for city, f in fights.items():
        c = cities.get(city)
        for key, (at, spot) in list(f.foes.items()):
            away = c and math.dist(spot, (c['tx'], c['ty'])) > c['radius'] + LEASH
            if away or view.t - at > UNSEEN_S or key not in armies and _in_sight(view, spot):
                del f.foes[key]
        if f.blind and (view.t - f.blind[0] > QUIET_S or f.foes):
            f.blind = None


def _in_sight(view, spot):
    """Whether a soldier of yours stands where an attacker was last seen: it is not there any more."""
    return any(u['military'] and math.dist(tile(u), spot) <= SAME_ARMY for u in view.units)


# -- the defenders --------------------------------------------------------------------------------------------------------
def _muster(view, f, others, seen, spot):
    """Take soldiers into the fight: all who are free AT_HAND, and from farther away the nearest until there are ODDS for
    each attacker. others: units of the other fights."""
    alive = {u['id']: u for u in view.units if fighter(u)}
    for i in [i for i, born in f.mine.items() if i not in alive or alive[i].get('born') != born]:
        for kept in (f.mine, f.goals, f.came):
            kept.pop(i, None)
    most = max(LEAST, ODDS * len(seen))
    ready = [u for i, u in alive.items() if i not in f.mine and i not in others and not u.get('taken')]
    away = {u['id']: math.dist(tile(u), spot) + (ORDERED_FAR if u.get('ordered') else 0) for u in ready}
    for u in sorted(ready, key=lambda u: (away[u['id']], u['id'])):
        if away[u['id']] > AT_HAND and len(f.mine) >= most:
            break
        f.mine[u['id']] = u.get('born')
        f.came[u['id']] = u.get('group')
    return [alive[i] for i in f.mine], most


def _orders(view, f, mine, seen, spot, resting):
    """[Want] for the defenders whose order is not the one they follow: those close to the enemy at a target of their
    own, the others by an attack-move to where it is."""
    ready = [u for u in mine if not u.get('taken') and view.t >= resting.get(u['id'], 0)]
    close = [u for u in ready if any(distance(u, e) <= CLOSE for e in seen.values())]
    before = {i: goal for i, (goal, _at) in f.goals.items()}
    aims = planfight.teams(close, seen, before, True)
    sent = {}
    for u in ready:
        goal = aims.get(u['id'], (TO, *spot))
        old, at = f.goals.get(u['id'], (None, -math.inf))
        if view.t - at < RESEND_S and (goal == old or goal[0] == TO):
            continue
        if goal[0] == TO:
            if u['idle'] and not seen and math.dist(tile(u), spot) <= MOVED:
                continue                                # it stands where the enemy was
            if not u['idle'] and old and old[0] == TO and math.dist(old[1:], spot) <= MOVED:
                continue                                # and this one is on its way there
        elif goal == old and not u['idle']:
            continue
        sent.setdefault(goal, []).append(u['id'])
        f.goals[u['id']] = goal, view.t
    return [_attack(goal, ids, seen) for goal, ids in sorted(sent.items(), key=lambda s: str(s[0]))]


def _attack(goal, ids, seen):
    if goal[0] == TO:
        x, y = int(goal[1]), int(goal[2])
        return Want({'verb': 'attack', 'ids': ids, 'x': x, 'y': y}, {}, 'attack towards (%d, %d)' % (x, y))
    return Want({'verb': 'attack', 'ids': ids, 'target': '%d:%d' % goal}, {},
                'attack %s %d:%d' % (seen[goal]['type'], *goal))


def _named(view, memo, name, ids):
    """[Want] that puts these units into the group, unless it was refused lately."""
    if not ids or waits(memo, view.t, ('group', name)):
        return []
    return [Want({'op': 'group', 'name': name, 'ids': sorted(ids), 'add': True}, {}, 'group %s' % name)]


def _disband(view, memo, f):
    """The defenders go back to the groups they came from."""
    back = {}
    for u in view.units:
        if u['id'] in f.mine and (u.get('group') or '').startswith(GROUP):
            came = f.came.get(u['id']) or BACK
            back.setdefault(BACK if came.startswith(GROUP) else came, []).append(u['id'])
    return [w for name, ids in sorted(back.items()) for w in _named(view, memo, name, ids)]


# -- more of them ---------------------------------------------------------------------------------------------------------
def _choice(ask, building, foes):
    """The unit to train in the building against these: from a Barracks heavy infantry against horse and armor, else
    light infantry; from the others, and when there is none of that line, the one that costs most."""
    entries = [e for e in ask.queueable(building['id']) if e['kind'] == 'unit' and e['type'] and
               (e['ok'] or e['why'] in PASSING) and
               e['name'] not in SCOUTS and not e['name'].startswith(planfight.AIR_ONLY)]
    if building['type'] == FOOT:
        mounted = sum(e.get('cat') in (planfight.CAVALRY, planfight.ARMOR) for e in foes)
        line = _root_of(ask, AGAINST_HORSE if mounted * 2 > len(foes) else AGAINST_FOOT)
        entries = [e for e in entries if ask.root(e['type']) == line] or entries
    return max(entries, key=lambda e: (sum((e['cost'] or {}).values()), e['name']), default={}).get('name')


def _alarm(view, f, city, seen):
    """[Want] that hides the Citizens of the city, once a fight, when an army stands inside its circle; the rule
    `recover` calls them out again."""
    if f.alarmed or city is None or sum(math.dist(tile(e), (city['tx'], city['ty'])) <= city['radius']
                                        for e in seen.values()) < ARMY:
        return []
    center = next((b for b in built(view, *CITY_CENTERS) if b['city'] == city['index']), None)
    f.alarmed = True
    return [Want({'verb': 'alarm', 'ids': [center['id']]}, {}, 'the alarm in %s' % city['name'])] if center else []


def _train(view, ask, memo, spot, foes, lacking, funds):
    """([Want] for up to `lacking` more soldiers from the military buildings nearest the fight, why no more)."""
    wants, why, mine = [], '', queued(memo, view)
    near = sorted((b for b in built(view, *(ask.resolve(n, 'build') for n in MAKERS))),
                  key=lambda b: (math.dist(tile(b), spot), b['id']))[:PRESSED]
    if not near:
        return [], 'no Barracks, Stable or Auto Plant to train at'
    if view.pop >= view.pop_cap:
        return [], POP_FULL
    for b in open_queues(view, mine, near)[:min(lacking, view.pop_cap - view.pop)]:
        try:
            name = _choice(ask, b, foes)
        except ViewError:
            continue
        if name:
            want, no = train(view, ask, memo, funds, b['id'], (name,))
            wants += [want] if want else []
            why = worse(why, no)
    return wants, why


# -- the rules ------------------------------------------------------------------------------------------------------------
def _answers(view, memo):
    resting = memo.setdefault('resting', {})            # unit -> until when it is left alone after a refusal
    for want, kind in memo.get('replies', ()):
        args = want.args
        if args.get('verb') == 'train':
            if kind == 'ok':
                queue_sent(memo, view.t, args['ids'][0], args['type'])
        elif args.get('op') == 'group':
            heard(memo, view.t, ('group', args['name']), 'the group %s' % args['name'], kind)
        elif kind != 'ok' and args.get('verb') == 'attack':
            for i in args['ids']:
                for f in memo['fights'].values():
                    f.goals.pop(i, None)
                if kind != 'held':
                    resting[i] = view.t + RETRY_S
    train_replies(view, memo, lambda name: any(u['type'] == name for u in view.units))


def defend(view, ask, cfg, memo):
    """The nearest soldiers attack the army at a city until it is gone; trains more.
    Their artillery goes first, then generals and Supply Wagons, then the rest. Too few soldiers: the nearest Barracks,
    Stables and Auto Plants train more. An army inside the city: its Citizens hide. Orders of the list lose the
    soldiers it takes."""
    fights = memo.setdefault('fights', {})
    _answers(view, memo)
    armies = {(e['who'], e['id']): e for e in view.enemies if hostile(e)}
    _attackers(view, fights, armies)
    _forget(view, fights, armies)
    wants, words, whys, wakes = [], [], [], []
    cities, funds = {c['index']: c for c in view.cities}, free(view)
    for city, f in sorted(fights.items(), key=lambda x: (-len(x[1].foes), x[0])):
        name = cities[city]['name'] if city in cities else 'the city'
        if not f.foes and not f.blind:
            if view.t - f.last >= QUIET_S:
                wants += _disband(view, memo, f)
                if f.mine:
                    wakes.append('%s is safe: the attackers are gone' % name)
                del fights[city]
            continue
        seen = {key: armies[key] for key in f.foes if key in armies}
        middle = (cities[city]['tx'], cities[city]['ty']) if city in cities else None
        spots = [tile(e) for e in seen.values()] or [s for _at, s in f.foes.values()] or [f.blind[1]]
        spot = min(spots, key=lambda s: (math.dist(s, middle) if middle else 0, s))
        others = {i for g in fights.values() if g is not f for i in g.mine}
        mine, most = _muster(view, f, others, seen, spot)
        group = GROUP + slug(name)
        wants += _named(view, memo, group, [u['id'] for u in mine if u.get('group') != group])
        wants += _orders(view, f, mine, seen, spot, memo['resting'])
        wants += _alarm(view, f, cities.get(city), seen)
        words.append('%s: %d of yours against %d' % (name, len(mine), len(f.foes)) if f.foes else
                     '%s: %d of yours look for who shot at it' % (name, len(mine)))
        if len(mine) < most:
            more, why = _train(view, ask, memo, spot, list(seen.values()), most - len(mine), funds)
            wants += more
            # outnumbered with none on the way is the agent's to see to; enough of them, though not the odds, is not
            whys += [Wait(why) if len(mine) >= len(f.foes) else why] if why and not more else []
    why = ''
    for one in whys:
        why = worse(why, one)
    answer = said(view, memo, wants, ', '.join(words), why, live=lambda key: bool(fights))
    answer.wake = '; '.join(wakes)
    return answer


def focus(view, ask, cfg, memo):
    """In your attacks, generals and Supply Wagons near are killed first.
    Then the soldiers go on to where they were sent."""
    on = memo.setdefault('on', {})                      # soldier -> (the target's key, when)
    for want, kind in memo.get('replies', ()):
        if kind not in ('ok', 'held') and want.args.get('target'):
            on.update((i, (on.get(i, (None,))[0], view.t + RETRY_S)) for i in want.args['ids'])
    aims = {(e['who'], e['id']): e for e in view.enemies if hostile(e) and support(e)}
    soldiers = [u for u in view.units if fighter(u) and u['job'] == 'attack' and not u.get('taken') and
                not (u.get('group') or '').startswith(GROUP) and (u.get('ordered') or ('march',))[0] == 'march']
    for i in [i for i, (key, _at) in on.items() if key not in aims or all(u['id'] != i for u in view.units)]:
        del on[i]
    wants = []
    for key, e in sorted(aims.items(), key=lambda a: (rank(a[1], False), a[0])):
        room = FOCUS_MOST - sum(k == key for k, _at in on.values())
        near = sorted((u for u in soldiers if u['id'] not in on and distance(u, e) <= FOCUS_NEAR),
                      key=lambda u: (distance(u, e), u['id']))[:max(room, 0)]
        if not near:
            continue
        on.update((u['id'], (key, view.t)) for u in near)
        wants.append(Want({'verb': 'attack', 'ids': [u['id'] for u in near], 'target': '%d:%d' % key}, {},
                          'attack %s %d:%d' % (e['type'], *key)))
        goals = {}
        for u in near:
            if u.get('ordered') and u['ordered'][1]:
                goals.setdefault(tuple(u['ordered'][1]), []).append(u['id'])
        wants += [Want({'verb': 'attack', 'ids': ids, 'x': int(x), 'y': int(y), 'queue': True}, {},
                       'then on to (%d, %d)' % (x, y)) for (x, y), ids in goals.items()]
    word = 'at %s' % ', '.join(sorted({aims[k]['type'] for k, _at in on.values()})) if on else ''
    return said(view, memo, wants, word, '')


RULES = {
    'defend': Rule(defend, first=True, takes=True),
    'focus': Rule(focus, steers=True),
}
