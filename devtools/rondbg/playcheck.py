"""The play check (docs/play-check.md): the play rules the engine can check, checked; the others as reminders.

At 1:00 game time and every CHECK_S game seconds after (3:00, 5:00 ...) while the agent plays a match, its next
reply carries a PLAY CHECK block: each checked
rule that is broken now, naming the building, unit or rare resource and the fix, then REMIND_N of the rules the
engine cannot check, in turn. A misplaced building is named once (it cannot be moved; the lesson is the next one);
a state that can be put right (idle Citizens, a rare resource with no Merchant, Caravans under or over the HUD's
maximum) comes back in every block while it lasts. The checks read only your own side and the rare resources on
explored ground in your territory, so they hold with Matrix Vision off. game.playcheck() shows the whole check at
any time. A block that names broken rules waits for the agent's one-line answer in the viewer (the reply tool with
check=true), and
each block also goes to the viewer's feed (Tracker.feed), so the person sees the check and the answer.

What the game does, from the binary (Atlas players.html "Which city a tile belongs to"):
- a building's city (BuildData::city, +0x72) is decided when it is laid, and only where every footprint tile lies
  in a city's circle (BuildTypeData::get_town); otherwise it has none (-1);
- a gathering building works with its own city's bonus: BuildData::calc_gather passes BuildData::city to
  BuildTypeData::calc_gather, which multiplies by that city's CityData::enhancer_amount (the Granary, Lumber Mill
  and Smelter bonuses City::calc_gather sets). With no city it never gets one.

This module is pure (no game reads): checks(world) takes what PlayCheckOps read; Tracker keeps one match's timing.
"""
import math

from board import gametime
from tiles import vector_dist

CHECK_S = 120               # game seconds between blocks: about every 2 game minutes
FIRST_S = 60                # the first block at 1:00 game time, then 3:00, 5:00 ...
REMIND_N = 2                # reminders in a block, in turn through REMINDERS
ITEMS = 3                   # names per rule in a line; the rest as "+N more"
MERCHANT_NEAR = 3           # tiles: a Merchant this near a rare resource works it
OUTSIDE_PAD = 3             # tiles past the radius for a suggested spot (a 4 x 4 building wholly outside)

# Building and unit types by TypeData index (buildingrules.xml / unitrules.xml order, from 0x19E and 0x32) or by the
# type's shown name: either one matches, so a renamed age form or a moved index still counts.
PRODUCTION = {0x1AB: 'Barracks', 0x1AC: 'Stable', 0x1AD: 'Auto Plant', 0x1AE: 'Siege Factory', 0x1AF: 'Factory',
              0x1BF: 'Airbase', 0x208: 'Missile Silo'}         # Docks stay on the coast: not checked
GATHER = {0x1A1: ('Farm', 'Granary'), 0x1A2: ("Woodcutter's Camp", 'Lumber Mill'), 0x1A3: ('Mine', 'Smelter')}
MARKET = {0x1B4: 'Market'}
# unitrules.xml's Market units: the armed kinds (Commerce, or from the start for some nations, the Dutch among them)
# and the Fur Trapper (a nation's Merchant) count too (without them a Dutch match read "Caravans 0 of a maximum 4"
# with four Armed Caravans out)
MERCHANT = {0x3D: 'Merchant', 0x3E: 'Armed Merchant', 0x190: 'Fur Trapper'}
CARAVAN = {0x3B: 'Caravan', 0x3C: 'Armed Caravan'}
CITIZEN = {0x32: 'Citizen', 0x33: 'Citizen'}
# goods types are resourcerules.xml's order: 0..5 the base resources (an oil patch is a goods object too), 6 Fish,
# 7..0x31 the rare resources, Whales (31) among them; Fish and Whales are fishing boats' work, not Merchants'
RARE_FIRST, RARE_LAST = 7, 0x31
SEA_GOODS = {6, 31}

# The checked rules: id, short name (the "hold" line), the rule as ronplay.md gives it
RULES = (
    ('C1', 'unit-production buildings outside the city circles',
     'build Barracks and other unit-production buildings just outside the city radius, so the room inside goes '
     'to resource buildings and wonders'),
    ('C2', 'camps, mines and farms in a city',
     "Woodcutter's Camps, Mines and Farms wholly inside a city's circle: only there do the city's Lumber Mill, "
     'Smelter and Granary raise what they gather'),
    ('C3', 'Merchants on rare resources',
     'a Market early, and a Merchant on every rare resource in your territory as soon as it is found'),
    ('C4', 'no idle Citizens', 'keep every Citizen working'),
    ('C5', 'Caravans at the maximum', "Caravans between your cities up to the HUD's n/max (one per pair of cities "
                                      'at most), and never past it'),
)
RULE_NAMES = {rid: name for rid, name, _ in RULES}

# The rules the engine cannot check (ronplay.md), given in turn
REMINDERS = (
    ('R1', 'spend, do not bank: every few minutes put resources into buildings, Library techs and the next age'),
    ('R2', 'after each age-up research the next Commerce and Military levels at once; Science first early'),
    ('R3', 'one of each building in every city (units.cities() lists what each lacks); a Market and a Temple as '
           'soon as a city is founded'),
    ('R4', 'after each age-up press the upgrades at every building: Senate, Temples, Towers, Forts, Granaries, '
           'Lumber Mills, Smelters, Universities and each military building (game.options() shows them)'),
    ('R5', 'a University full of Scholars in every city early: knowledge holds back the ages from Medieval on'),
    ('R6', 'research Military before the population cap stops your training; found more cities whenever Civic '
           'allows (the city limit, top right)'),
    ('R7', 'a Lumber Mill in each city with camps, a Smelter in each with mines, a Granary in each with farms'),
    ('R8', 'Caravans at the maximum the HUD shows (n/max): train more at the Market whenever below it'),
    ('R9', 'a Senate in your largest, safest city as soon as you can, and its first government tier'),
)


# the plan's rule that deals with what a check or a reminder asks: while it is at work, that one is left out
HANDLED_BY = {'C1': 'buildings', 'C2': 'work', 'C3': 'merchants', 'C4': 'work', 'C5': 'caravans', 'R2': 'research',
              'R3': 'buildings', 'R4': 'upgrades', 'R5': 'scholars', 'R7': 'buildings', 'R8': 'caravans'}


def merchant_good(type_index):
    """True for a goods type a Merchant works: a rare resource, not a base resource or a sea one."""
    return type_index is not None and RARE_FIRST <= type_index <= RARE_LAST and type_index not in SEA_GOODS


def _is(obj, table):
    """Whether obj is one of table's types, by its TypeData index or its shown name."""
    return obj.get('type_index') in table or obj.get('type') in table.values()


def is_merchant(unit):
    return _is(unit, MERCHANT)


def _near_good(good, x, y):
    return max(abs(x - good['x']), abs(y - good['y'])) <= MERCHANT_NEAR


def served(good, merchants):
    """Whether a Merchant stands at the rare resource or walks to it (`goal`, where the units carry one)."""
    spots = [(u['x'], u['y']) for u in merchants] + [u['goal'] for u in merchants if u.get('goal')]
    return any(_near_good(good, x, y) for x, y in spots)


def worked_by(unit, goods):
    """The rare resource a Merchant stands at and so works, though the game shows it with no order; None for a Merchant
    elsewhere and for any other unit."""
    if not is_merchant(unit):
        return None
    return next((good for good in goods if _near_good(good, unit['x'], unit['y'])), None)


def _gather_kind(b):
    """(building name, the helper that raises its gathering) for a camp, mine or farm; None for another building."""
    if b.get('type_index') in GATHER:
        return GATHER[b['type_index']]
    for name, helper in GATHER.values():
        if b.get('type') == name:
            return name, helper
    return None


def _tile(o):
    """An object's tile (x, y) as ints."""
    return int(o['x']), int(o['y'])


def _more(items, fmt):
    """The first ITEMS items, each through fmt, joined by commas, with '(+N more)' for the rest."""
    shown = [fmt(x) for x in items[:ITEMS]]
    return ', '.join(shown) + (' (+%d more)' % (len(items) - ITEMS) if len(items) > ITEMS else '')


def _city_name(c):
    """A city's name, or 'city N' by its index without one."""
    return c.get('name') or 'city %d' % c.get('index', -1)


def circle_of(cities, x, y):
    """The city whose circle holds point (x, y) (ObjectsData::find_city_at's measure: vector_dist in tiles, the
    nearest wins), with 'dist'; None outside every circle."""
    best = None
    for c in cities:
        d = vector_dist(int(round(x - c['tx'])), int(round(y - c['ty'])))
        if d <= c['radius'] and (best is None or d < best['dist']):
            best = dict(c, dist=d)
    return best


def outside_spot(c, x, y, bounds):
    """A tile just outside city c's circle in the direction of (x, y) from its centre (east when they meet)."""
    dx, dy = x - c['tx'], y - c['ty']
    length = math.hypot(dx, dy)
    ux, uy = (dx / length, dy / length) if length >= 0.5 else (1.0, 0.0)     # the unit direction
    reach = c['radius'] + OUTSIDE_PAD
    for _ in range(8):                  # step out until the spot is past the circle by vector_dist's measure
        sx, sy = int(round(c['tx'] + ux * reach)), int(round(c['ty'] + uy * reach))
        if vector_dist(sx - c['tx'], sy - c['ty']) > c['radius'] + 1:
            break
        reach += 1
    if bounds:
        sx = min(max(sx, 0), bounds[0] - 1)
        sy = min(max(sy, 0), bounds[1] - 1)
    return sx, sy


def checks(world):
    """world: {'me', 'buildings' (yours: id, type, type_index, x, y, city, built), 'units' (yours), 'cities' (yours:
    index, o, name, tx, ty, radius), 'goods' (rare resources in your territory you may know of, land only),
    'idle' (idle Citizen ids), 'bounds', 'play' ('wire' | 'hybrid' | 'lmh')} -> [finding], each {'rule', 'key',
    'once', 'text'}: once findings name a building that cannot be put right (told once per match)."""
    out = []
    buildings = world.get('buildings') or []
    units = world.get('units') or []
    cities = world.get('cities') or []
    # C1: unit-production buildings inside a city's circle
    for b in buildings:
        if not _is(b, PRODUCTION):
            continue
        c = circle_of(cities, b['x'], b['y'])
        if not c:
            continue
        sx, sy = outside_spot(c, b['x'], b['y'], world.get('bounds'))
        out.append({'rule': 'C1', 'key': ('C1', b['id']), 'once': True,
                    'short': "%s #%d stands inside %s's circle" % (b['type'], b['id'], _city_name(c)), 'text':
                    "%s #%d at (%d, %d) stands inside %s's circle (radius %d): build the next one just outside, "
                    'e.g. order.order({verb: "build", type: "%s", x: %d, y: %d, ids: CITIZENS}) '
                    '(units.tile({x: %d, y: %d, build: "%s"}) checks the spot)' % (
                        b['type'], b['id'], int(b['x']), int(b['y']), _city_name(c), c['radius'], b['type'], sx, sy,
                        sx, sy, b['type'])})
    # C2: camps, mines and farms that belong to no city (BuildData::city -1: some footprint tile off every circle)
    for b in buildings:
        kind = _gather_kind(b)
        if not kind or b.get('city') is None or b['city'] >= 0:
            continue
        out.append({'rule': 'C2', 'key': ('C2', b['id']), 'once': True,
                    'short': '%s #%d belongs to no city, so no %s helps it' % (b['type'], b['id'], kind[1]), 'text':
                    '%s #%d at (%d, %d) belongs to no city (part of it stands outside every circle), so no %s '
                    'ever raises what it gathers: put the next one wholly inside a circle (sites "%s")' % (
                        b['type'], b['id'], int(b['x']), int(b['y']), kind[1], kind[0])})
    # C3: rare resources in your territory with no Merchant near
    merchants = [u for u in units if is_merchant(u)]
    free = [good for good in (world.get('goods') or []) if not served(good, merchants)]
    if free:
        what = _more(free, lambda good: '%s (%d, %d)' % (((good.get('type') or 'rare resource'),) + _tile(good)))
        out.append({'rule': 'C3', 'key': ('C3',), 'once': False,
                    'short': '%s with no Merchant' % _more(free, lambda good: good.get('type') or 'a rare resource'),
                    'text':
                    '%d rare resource%s in your territory with no Merchant: %s; %d Merchant%s. %s' % (
                        len(free), '' if len(free) == 1 else 's', what, len(merchants),
                        '' if len(merchants) == 1 else 's', _merchant_fix(free[0], buildings, world.get('play')))})
    # C4: idle Citizens
    idle = list(world.get('idle') or [])
    if idle:
        city = sorted(cities, key=lambda c: c.get('index', 0))[0] if cities else None
        fix = ('order.order({verb: "use", ids: "%d", button: "send idle Citizens to work"}) (%s\'s City Center), '
               'or order.order({verb: "gather", ...})' % (
            city['o'], _city_name(city)) if city and city.get('o') is not None else (
            'order.order({verb: "gather", ...}) each to work'))
        out.append({'rule': 'C4', 'key': ('C4',), 'once': False,
                    'short': '%d idle Citizen%s' % (len(idle), '' if len(idle) == 1 else 's'), 'text':
                    '%d idle Citizen%s (ids %s): %s' % (len(idle), '' if len(idle) == 1 else 's',
                                                       _more(idle, str), fix)})
    # C5: Caravans at the HUD's maximum (LeaderData::get_caravan_limit(1): one per pair of cities at most), no more
    c5 = _caravans(world, units, buildings, cities)
    if c5:
        out.append(c5)
    return out


def _merchant_fix(good, buildings, play):
    """C3's fix: an idle Merchant goes to the resource and sets itself up there; with none idle, one is trained."""
    markets = [b for b in buildings if _is(b, MARKET)]
    ready = [b for b in markets if b.get('built') is not False]
    if play == 'lmh':                   # it has no orders
        send = 'Select an idle Merchant and right-click the resource: it sets itself up there.'
    else:
        send = ('Send an idle Merchant (units.roster({job: "idle"}) lists them): order.order({verb: "move", ids: "ID", '
                'x: %d, y: %d}); it sets itself up there.' % _tile(good))
    if not markets:
        return send + ' None idle: build a Market as soon as it is offered (units.cities() lists it), then train one'
    if not ready:
        return send + ' None idle: finish Market #%d, then train one' % markets[0]['id']
    if play == 'lmh':
        return send + ' None idle: train one at Market #%d' % ready[0]['id']
    return send + ' None idle: set the rule `merchants`, or train one at Market #%d' % ready[0]['id']


def _caravans(world, units, buildings, cities):
    """C5 against the HUD's n/max (world 'caravan_max'). A Market trains past it: the build queue holds only at the
    limit without the city-pair cap (Build::do_queue, Build::finished ask get_caravan_limit(0))."""
    n = len([u for u in units if _is(u, CARAVAN)])     # the HUD's n: your Caravans
    m = world.get('caravan_max')                        # the HUD's max
    ready = [b for b in buildings if _is(b, MARKET) and b.get('built') is not False]
    if m is None:                       # the limit could not be read: only the plain case
        if len(cities) < 2 or not ready or n:
            return None
        return {'rule': 'C5', 'key': ('C5',), 'once': False, 'short': 'no Caravan with %d cities' % len(cities),
                'text': 'no Caravan with %d cities: train ONE (order.order({verb: "train", ids: "%d", '
                        'type: "Caravan"}), or Armed Caravan where game.options() on the Market names it) and send '
                        'it onto another of your cities (order.order({verb: "move", ids: CARAVAN, target: CITY_ID})); more '
                        "only while the HUD's Caravans n/max shows room" % (len(cities), ready[0]['id'])}
    if n > m:
        return {'rule': 'C5', 'key': ('C5',), 'once': False, 'short': '%d Caravans, over the maximum of %d' % (n, m),
                'text': '%d Caravans with a maximum of %d now (the HUD\'s n/max; at most one per pair of your '
                        'cities): train no more and unqueue any queued at the Market until Commerce research or a '
                        'new city raises it' % (n, m)}
    if n < m and ready:
        return {'rule': 'C5', 'key': ('C5',), 'once': False, 'short': 'Caravans %d of a maximum %d' % (n, m),
                'text': "Caravans %d of a maximum %d (the HUD's n/max): train %d more at Market #%d "
                        '(order.order({verb: "train", ids: "%d", type: "Caravan"}), or Armed Caravan where '
                        'game.options() names it; count any already queued) and '
                        'send each onto another of your '
                        'cities (order.order({verb: "move", ids: CARAVAN, target: CITY_ID})); never past %d' % (
                            n, m, m - n, ready[0]['id'], ready[0]['id'], m)}
    return None


def finding_lines(findings):
    """A block's lines for its findings: '- <rule> <text>'."""
    return ['- %s %s' % (f['rule'], f['text']) for f in findings]


def reminder_lines(start, reminders=REMINDERS, n=REMIND_N):
    """n reminder lines, from reminders[start] on and round to the first; each at most once."""
    return ['- remember %s: %s' % reminders[(start + i) % len(reminders)] for i in range(min(n, len(reminders)))]


class Tracker:
    """One match's play check: when the next block is due, the misplaced buildings already named, the next
    reminder."""

    def __init__(self):
        self.last = None            # game time of the last block
        self.next = FIRST_S         # game time the next block is due: FIRST_S, then every CHECK_S on that grid
        self.told = set()           # keys of once findings already named
        self.turn = 0               # the next reminder
        self.ask = None             # the block (its game time, M:SS) that named broken rules and waits for an answer
        self.feed = None            # the last block for the viewer's feed (Tracker.block; PlayCheckOps records it)

    def answer(self):
        """The agent answered (the reply tool with check=true): the block it answers (M:SS), or the last one; None
        before any."""
        label, self.ask = self.ask, None
        return label or (gametime(self.last) if self.last is not None else None)

    def remind_line(self):
        """Until the agent answers a block that named broken rules, each of its replies ends with this."""
        if not self.ask:
            return None
        return ('Please answer the play check at %s in the viewer: reply with check=true (in plan, or the tool) and '
                '"what you are doing about it" (one line; the person watches for it)' % self.ask)

    def due(self, t):
        """Whether a block is due at game time t."""
        return t >= self.next

    def _done(self, t):
        """A block given (or tried) at t: the next one is due at the next grid time after t (1:00, 3:00, 5:00 ...),
        so a block that comes late does not push the later ones back."""
        self.last = t
        self.next = FIRST_S + (int((t - FIRST_S) // CHECK_S) + 1) * CHECK_S if t >= FIRST_S else FIRST_S

    def skip(self, t):
        """A block that could not be made: the next try at the next grid time."""
        self._done(t)

    def block(self, t, findings, reminders_only=False, why=None, rules=()):
        """The PLAY CHECK lines for game time t (and the block counted as given). rules: the plan's rules at work;
        what they deal with (HANDLED_BY) is left out."""
        findings = [f for f in findings if HANDLED_BY.get(f['rule']) not in rules]
        self._done(t)
        at = gametime(t)
        head = 'PLAY CHECK at %s (every %d game minutes; game.playcheck() shows it all)' % (at, CHECK_S // 60)
        lines = []
        self.ask = None
        self.feed = {'at': at, 'items': [], 'old': 0}
        if reminders_only:
            lines.append('%s: %s, so only the reminders:' % (head, why or 'the rules cannot be read now'))
            self.feed['why'] = why or 'the rules cannot be read now'
        else:
            new = [f for f in findings if not (f['once'] and f['key'] in self.told)]
            old = len(findings) - len(new)
            self.told |= {f['key'] for f in new if f['once']}
            self.feed.update(items=[{'rule': f['rule'], 'text': f.get('short') or f['text']} for f in new], old=old)
            if new:
                self.ask = at
                broken = len({f['rule'] for f in new})
                lines.append('%s: %d rule%s broken. Answer it in the viewer first, in one line (reply with '
                             'check=true, in plan or the tool: "what you will do"; the person watches for it), '
                             'then fix each:' % (
                                 head, broken, '' if broken == 1 else 's'))
                lines += finding_lines(new)
                if old:
                    lines.append('- (and %d misplaced building%s named before)' % (old, '' if old == 1 else 's'))
            elif old:
                lines.append('%s: nothing new broken (%d misplaced building%s named before)' % (
                    head, old, '' if old == 1 else 's'))
            else:
                names = [n for rid, n, _ in RULES if HANDLED_BY.get(rid) not in rules]
                lines.append('%s: %s' % (head, 'the checked rules hold (%s)' % ', '.join(names) if names else
                                         'your rules deal with all the checked rules'))
        reminders = [r for r in REMINDERS if HANDLED_BY.get(r[0]) not in rules]     # some have no rule
        lines += reminder_lines(self.turn, reminders)
        self.turn = (self.turn + REMIND_N) % len(reminders)
        return lines


def report_lines(t, findings, filtered, caravans=None):
    """The playcheck tool's answer: every checked rule with its state, then all the reminders. caravans: (n, the
    HUD's maximum or None), shown under C5."""
    lines = ['play check at %s%s:' % (gametime(t), ' (Matrix Vision off: rare resources on explored ground only)'
                                      if filtered else '')]
    by_rule = {}
    for f in findings:
        by_rule.setdefault(f['rule'], []).append(f)
    for rid, name, rule in RULES:
        broken = by_rule.get(rid)
        if not broken:
            lines.append('%s %s: holds' % (rid, name))
            if rid == 'C5' and caravans is not None:
                lines.append('  (Caravans %d of a maximum %s, the HUD\'s n/max)' % (
                    caravans[0], '?' if caravans[1] is None else caravans[1]))
            continue
        lines.append('%s %s: BROKEN (%s)' % (rid, name, rule))
        lines += ['  - ' + f['text'] for f in broken]
        if rid == 'C5' and caravans is not None:
            lines.append('  (Caravans %d of a maximum %s, the HUD\'s n/max)' % (
                caravans[0], '?' if caravans[1] is None else caravans[1]))
    lines.append('the rules the engine cannot check:')
    lines += ['%s %s' % r for r in REMINDERS]
    return lines
