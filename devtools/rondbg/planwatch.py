"""planwatch.py: what in a view should wake the agent (docs/standing-orders.md, "Waking the agent").

Pure: Watch.see() holds each view and the book against the one before. The view has only what the player may know, so
nothing else can wake. An attack is told by the event of the hit; as a backstop, health lost between two views counts
as one too when the next view brings no event for it either (the events of a view are drained before its health is
read). Lines worth telling that should not wake anybody are taken with remarks().
"""
import math

import roster
from planclaims import OPEN
from planwakes import Wake
from planwords import PASSING, verb_of
from units import FIRST_BUILDING_ID

HIT_S = 7.0             # an event explains lost health this long: the hook tells one hit per victim in 5 s
ATTRITION_S = 60.0      # attrition is told at most this often
ARMY = 3                # this many enemy soldiers are an army
NEAR = 8                # tiles outside the city's circle that count as near it
AWAY_S = 30.0           # an army not seen near the city for this long is a new one when it comes back
OFFERS_S = 15.0         # how often a Senate is asked what it offers
SENATE = 'Senate'
UNSEEN = 'attacker not seen'


def _count(things):
    """'2 Hoplites, 1 Bowmen' of things with a type."""
    counts = {}
    for x in things:
        counts[x['type']] = counts.get(x['type'], 0) + 1
    return ', '.join('%d %s' % (n, roster.plural(name, n)) for name, n in counts.items())


class Watch:
    def __init__(self):
        self._last = None               # the view before
        self._orders = {}               # number -> state
        self._stuck = {}                # rule -> why, as last seen
        self._health = {}               # unit or building -> (health, its maximum)
        self._hits = {}                 # victim's id -> game time an event last told a hit on it
        self._doubts = []               # hits only the health told: the next view may bring their events
        self._attrition = None          # game time attrition was last told
        self.worn = {}                  # victim's id -> game time of its last hit, while that was attrition's
        self._armies = {}               # city index -> game time an army was last seen near it
        self._started = set()           # (player, wonder type) known to have been started
        self._lost = set()              # indices of cities told as lost and still in the view
        self._asked = None              # game time the Senate was last asked
        self._offered = set()           # governments told as open to choose
        self._remarks = []

    def remarks(self):
        lines, self._remarks = self._remarks, []
        return lines

    def see(self, view, book):
        """[Wake] of what is new in this view."""
        first, last = self._last is None, self._last or view
        wakes = self._cities(view, last) + self._attacks(view)
        if view.age_index > last.age_index:
            wakes.append(Wake('soon', '%s Age reached' % view.age))
        if view.techs.get('civic', 0) > last.techs.get('civic', 0):
            wakes.append(Wake('soon', 'Civic %d: you may found one more city' % view.techs['civic']))
        wakes += self._list(book) + self._rules(book) + self._enemies(view) + self._wonders(view, last, book, first)
        self._last = view
        return wakes

    # -- attacks --------------------------------------------------------------------------------------------------
    def _attacks(self, view):
        own = {x['id']: x for x in [*view.units, *view.buildings]}
        hits, worn, told = [], [], set()    # (victim or None, tile, attacking player or None, attacker's id)
        for e in view.events:
            if e['kind'] != 'attacked' or e['who'] != view.me - 1:
                continue
            self._hits[e['id']] = view.t
            told.add(e['id'])
            unseen = e.get('by_unseen')
            if e['a'] == e['who'] and not unseen:
                continue                            # your own fire
            hit = own.get(e['id']), (e['x'], e['y']), None if unseen else e['a'] + 1, e['b']
            if e['a'] < 0 and not unseen:
                worn.append(hit)
                self.worn[e['id']] = view.t
            else:
                hits.append(hit)
                self.worn.pop(e['id'], None)
        if worn and (self._attrition is None or view.t - self._attrition >= ATTRITION_S):
            self._attrition = view.t
            self._remarks.append('attrition: %d of your units lose%s health at (%d, %d)' % (
                len(worn), 's' if len(worn) == 1 else '', *worn[0][1]))
        hits += [h for h in self._doubts if h[0]['id'] not in told]
        self._doubts = self._weakened(view)
        places = {}
        for hit in hits:
            places.setdefault(self._city_at(view, hit[1]) or ('' if hit[0] is None else self._kind(hit[0])),
                              []).append(hit)
        return [self._attack(view, place, them) for place, them in places.items()]

    @staticmethod
    def _kind(victim):
        return '%s #%d' % (victim['type'], victim['id']) if victim['id'] >= FIRST_BUILDING_ID else 'units'

    def _attack(self, view, place, hits):
        what = place
        if place == 'units':
            what = _count({h[0]['id']: h[0] for h in hits}.values())
        enemies = {(e['who'], e['id']): e for e in view.enemies}
        seen = {h[2:]: enemies[h[2:]] for h in hits if h[2:] in enemies}
        nations = {view.nations.get(h[2]) or 'player %d' % h[2] for h in hits if h[2]}
        by = '%s, seen' % _count(seen.values()) if seen else ', '.join(sorted(nations)) or UNSEEN
        return Wake('attack', '%s under attack (%s) at (%d, %d)' % (what or 'your side', by, *hits[0][1]),
                    ('attack', place), size=len(seen))

    @staticmethod
    def _city_at(view, tile):
        return next((c['name'] for c in view.cities if math.dist(tile, (c['tx'], c['ty'])) <= c['radius']), None)

    def _weakened(self, view):
        """Hits no event told yet: health lost since the view before. Not on a site, whose health is its progress."""
        found, health = [], {}
        for x in [*view.units, *view.buildings]:
            if x.get('hp') is None or x.get('built') is False:
                continue
            key = x['id'], x['type_index'], x.get('born')
            health[key] = x['hp'], x.get('max_hp')
            before = self._health.get(key)
            if before and before[1] == x.get('max_hp') and x['hp'] < before[0] and \
                    view.t - self._hits.get(x['id'], -HIT_S) >= HIT_S:
                found.append((x, (x['x'], x['y']), None, -1))
        self._health = health
        return found

    # -- cities, the list and the rules ---------------------------------------------------------------------------
    def _cities(self, view, last):
        """A city lost: told by its event, or by its being gone, whichever comes first (cities are read seldom). By
        its index: the name can change."""
        there = {c['index'] for c in view.cities}
        wakes = []
        known = {c['index']: c['name'] for c in last.cities}
        for e in view.events:
            if e['kind'] == 'city' and e['b'] == view.me - 1 and e['a'] != e['b'] and e['id'] in known:
                self._lost.add(e['id'])
                wakes.append(Wake('now', '%s was lost to the %s' % (known[e['id']], view.nations.get(e['a'] + 1) or
                                                                    'enemy')))
        for index, name in known.items():
            if index not in there and index not in self._lost:
                wakes.append(Wake('now', '%s was lost' % name))
        self._lost &= there
        return wakes

    def _list(self, book):
        before, self._orders = self._orders, {o.number: o.state for o in book.orders}
        wakes = []
        closed = [o for o in book.orders if o.state not in OPEN and before.get(o.number, 'waiting') in OPEN]
        for o in closed:
            if o.state == 'failed':
                wakes.append(Wake('soon', 'order %d failed: %s%s' % (o.number, o.text, ', ' + o.why if o.why else ''),
                                  told=True))
        if any(o.state != 'dropped' for o in closed) and not any(o.state in OPEN for o in book.orders):
            wakes.append(Wake('soon', 'the order list is empty'))
        return wakes

    def _rules(self, book):
        wakes = [Wake('soon', text) for text in book.take_wakes()]
        stuck = {name: said.stuck for name, said in book.said.items() if said.stuck}
        wakes += [Wake('soon', 'rule %s stuck: %s' % (name, why), ('stuck', name), True)
                  for name, why in stuck.items() if name not in self._stuck]
        self._stuck = stuck
        return wakes

    # -- the others -----------------------------------------------------------------------------------------------
    def _enemies(self, view):
        wakes = []
        for c in view.cities:
            near = [e for e in view.enemies if e['military'] and e['id'] < FIRST_BUILDING_ID and
                    math.dist((e['x'], e['y']), (c['tx'], c['ty'])) <= c['radius'] + NEAR]
            if len(near) < ARMY:
                continue
            if view.t - self._armies.get(c['index'], -AWAY_S) >= AWAY_S:
                wakes.append(Wake('soon', 'an enemy army near %s: %s' % (c['name'], _count(near)),
                                  ('army', c['index'])))
            self._armies[c['index']] = view.t
        return wakes

    def _wonders(self, view, last, book, first):
        """A rival that starts or completes a wonder, and whether you build it too."""
        wakes = []

        def tell(who, did, wonder, tense):
            text = '%s %s %s' % ('the %s' % view.nations[who] if who in view.nations else
                                 'player %d' % who if who else 'another player', did, wonder['name'])
            index, name = wonder['type_index'], wonder['name'].lower()
            number = next((o.number for o in book.orders if o.state in OPEN and verb_of(o.args) == 'build' and
                           (o.index == index or str(o.args.get('type')).lower() == name)), None)
            if any(w['who'] == view.me and w['type_index'] == index for w in [*view.wonders, *last.wonders]):
                yours = '%s building' % tense
            elif number is not None:
                yours = 'have ordered (order %d)' % number
            else:
                yours = '%s not building' % tense
            wakes.append(Wake('soon', '%s, which you %s' % (text, yours)))

        for w in view.wonders:
            key = w['who'], w['type_index']
            if w['who'] == view.me or key in self._started:
                continue
            self._started.add(key)
            if not first:
                tell(w['who'], 'started', w, 'are')
        names = {w['type_index']: w for w in last.wonders}
        for index, who in view.built_wonders.items():
            if index not in last.built_wonders and who != view.me and index in names:
                tell(who, 'completed', names[index], 'were')
        return wakes

    def offers(self, view, ask):
        """[Wake] when a Senate offers a government not told yet, one that is only short of money included. Asks the
        game, so it looks only now and then; the ask's ViewError is the caller's."""
        senates = [b for b in view.buildings if b['type'] == SENATE and b['built'] is not False]
        if not senates or self._asked is not None and view.t - self._asked < OFFERS_S:
            return []
        self._asked = view.t
        names = [q['name'] for q in ask.queueable(senates[0]['id'])
                 if q['kind'] == 'tech' and (q['ok'] or q['why'] in PASSING)]
        new = [n for n in names if n not in self._offered]
        self._offered.update(new)
        return [Wake('soon', 'a government can be chosen: %s' % ', '.join(new))] if new else []
