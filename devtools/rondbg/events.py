"""Events, pushed (docs/wire-play.md, "Information" -> "Events, pushed"; docs/research/events-sight.md (b)).

The agent (hooks/events.js) hooks the engine functions below and records what happens into a ring of
512 entries; three more kinds come from a poll it runs on the game thread once a second of game time. `events
[--wait S]` drains the ring and shows one line per event: frame, kind, ids, tile.

Hooks (stock VAs, rise_z.map names); every one reads only, copying the fields it needs as the call starts:
- under attack: Object::take_damage 0x00652020 (victim ECX; attacker id and player the 7th and 8th stack
  arguments, -1 for attrition); hot, so at most one entry per victim per 75 frames (5 s), and none for a dead victim.
  An attacker of the victim's own player is friendly fire ("own fire"): a shell that missed lands on whatever stands
  there (Ammo::check_hit spares only the shooter), so a tower's arrows can hit your own Farm
- unit trained: Build::train 0x0062F9B0 (building ECX, type arg 1, the new unit's id its return; -1 failed); the
  tile is the new unit's
- building finished: Build::activate 0x00623E20 with arg 1 = 0 (construction complete; captures pass 1)
- research done / age reached / tech granted: Leader::gain_tech 0x006DCB60 (leader ECX, tech arg 1; ages are techs
  544..550); researched when called from the research-finished path (RESEARCH_SITES), else granted (start techs,
  bonuses, an age's free techs), the grants of one frame and player on one line
- unit lost / building lost: Object::die 0x00647080 (victim ECX)
- converted / captured: Unit::swap_team 0x006118D0, Build::swap_team 0x00628210 (object ECX, new owner arg 1,
  the new id the return)
- city captured / lost: Cities::capture_city 0x00733380 (capturer arg 1, the city's index arg 2, old owner arg 3)
- diplomacy: Leader::action_respond 0x006D03C0 (the answering leader ECX, whom arg 1, r arg 2): another player
  proposing to you, answering your offer, giving, withdrawing (a computer's demand is a proposal that asks); the terms
  as masks, the amounts in `diplomacy`
Script damage (the scenario function damage_object) calls Object::take_damage (vtable +0x16C, at 0x009F5C94), so
it should make "under attack" events; one live test saw none, and why is not known.
Polled (no cheap engine hook; in the agent, on the game thread, not when `events` is read):
- spotted: another player's unit or building that comes into your sight (the objects' own is_seen tests, as
  sight.py asks them), at most once per object per 900 frames (60 s); players whose sight you share are left out;
  the first sweep after the hooks attach, or after a new match (the frame going backwards), only learns what is in
  sight
- citizen idle: your Citizens (types 0x32, 0x33) on the map with no order, the game's own idle test
  (ScenarioFuncSet::find_idle_citizen): UnitData::is_on_map (word +0x82, bit 15; a Citizen inside a building is
  not idle) and +0xDC, the order list's head, is 0. Scholars (0x34, 0x35) are left out: they work inside a
  University and never go idle
- resources low (below 100, again after rising to 150) and at the commerce cap (the leader block's flag)
- stance: your stance with another player changed (LeaderData::diplos, both sides: war, peace, alliance)

Sight. Every entry carries the agent's answer, at the moment of the event, to "does your player see it": the
same named is_seen / is_now_seen functions sight.py's job calls (a dead object cannot be asked later). On In sight
only your own events and what you saw of others pass: other players' research and cities never do, their ages do
(the game shows every player's age). The agent itself keeps nothing else on In sight, and on a switch from Engine
to In sight it drops what In sight would hide and the count of what overflowed before it. On Engine every event
passes, each line In sight would not show marked [engine].

Entries: [kind, frame, who, id, x, y, type, a, b, seen, me]; who and me are leader indexes (player - 1); x, y
tiles (-1: none); seen bit 0 the subject, bit 1 the other object (the attacker); a, b per kind (KIND_FIELDS).
"""
from addrs import LEADER_BLOCK, LEADER_BYTES, LEADERS_VA
from sight import ENGINE
from talk import game_time
from units import FIRST_BUILDING_ID, OBJECTS_REF

KIND = {'attacked': 1, 'trained': 2, 'finished': 3, 'tech': 4, 'died': 5, 'swapped': 6, 'city': 7, 'idle': 8,
        'spotted': 9, 'cap': 10, 'low': 11, 'diplo': 12, 'stance': 13}
KIND_NAMES = {v: k for k, v in KIND.items()}
FIELDS = ('kind', 'frame', 'who', 'id', 'x', 'y', 'type', 'a', 'b', 'seen', 'me')
# what a and b hold per kind
KIND_FIELDS = {'attacked': ('by_who', 'by_id'), 'trained': (None, 'building'), 'swapped': ('to_who', 'new_id'),
               'tech': (None, 'researched'),
               'city': ('capturer', 'old_owner'), 'cap': ('resource', 'amount'), 'low': ('resource', 'amount')}
RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')
AGES = ('Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment', 'Industrial', 'Modern', 'Information')
AGE_FIRST, AGE_LAST = 544, 550        # CLASSICAL_AGE .. INFORMATION_AGE (rise.pdb TypeIndex)

RING = 512                            # entries the agent keeps between two reads
HIT_FRAMES = 75                       # under attack: one entry per victim per 5 s of game time
HIT_RECHECK_FRAMES = 15               # ... and a hit not kept (not seen) asks the sight again after 1 s
# the calls of Leader::gain_tech that are a research finishing (their return addresses): Build::finished+0xB8, and
# Build::queue_up+0x37F (a tech given at once when queued, the last age in a no-war game); every other call (start
# techs, bonus techs, an age's free techs, scripts) is a tech granted
RESEARCH_SITES = (0x0062854D, 0x006212C4)
SPOT_FRAMES = 900                     # spotted: once per object per 60 s of game time
POLL_FRAMES = 15                      # the poll: once a second of game time
SLICE = 200                           # objects the spotted sweep tests per pump pass (spreads its cost)
LOW, REARM = 100, 150                 # resources low: below LOW, armed again at REARM

FNS = {'take_damage': 0x00652020, 'die': 0x00647080, 'train': 0x0062F9B0, 'activate': 0x00623E20,
       'gain_tech': 0x006DCB60, 'capture_city': 0x00733380, 'unit_swap': 0x006118D0, 'build_swap': 0x00628210,
       'respond': 0x006D03C0}
ALLY_MASK = 0x6929                    # LeaderData::ally_mask: whose sight this player shares
TREASURY_KEY, CAP_OFF, CAP_KEY = 0x8221, 0x4C, 0x8932      # leader block: treasury, "at the cap" (Atlas players)
CITIZEN_FIRST, CITIZEN_LAST = 0x32, 0x33   # the Citizen line (Scholars, 0x34 and 0x35, never go idle)
IDLE_OFF = 0xDC                       # UnitData: the order list's head node; 0 = no order
ON_MAP_OFF = 0x82                     # UnitData::inside_up, a word: bit 15 set = on the map (UnitData::is_on_map)
DIPLOS_OFF = 0x74                     # LeaderData::diplos[8]: 0 war, 1 peace, 2 alliance
DIP_OFF, DIP_BYTES = 0x692C, 0x5C     # LeaderData::dip, Diplomacy[8]: +0 agree, +8 treaty, +0xC offers, +0x3C attacks
DIP_TREATY, DIP_OFFERS, DIP_ATTACKS = 0x8, 0xC, 0x3C
STANCES = ('war', 'peace', 'alliance')
TREATIES = {1: 'peace', 2: 'alliance'}
# the diplo entry's outcome (hooks/events.js, the respond hook): the line's words
DIPLO_OUTCOMES = {1: 'proposes', 2: 'accepts your offer', 3: 'gives you', 4: 'rejects your offer',
                  5: 'rejects the terms on the table', 6: 'withdraws its offer',
                  7: 'could not agree (too few resources)'}


def entry(kind, frame, who, id=-1, x=-1, y=-1, type=-1, a=-1, b=-1, seen=0, me=0):
    """One raw entry as the agent records it (tests and documentation)."""
    return [KIND[kind], frame, who, id, x, y, type, a, b, seen, me]


def hook_config(me, keep_all, fns):
    """The agent's eventsOn configuration. me: your leader (player - 1, -1 unknown); keep_all: Engine (the agent
    keeps every event) or In sight (only yours and what you see); fns: sight.allowed_functions(sym)."""
    return {'me': me if isinstance(me, int) and 0 <= me < 8 else -1, 'keep_all': bool(keep_all), 'ring': RING,
            'hit_frames': HIT_FRAMES, 'hit_recheck_frames': HIT_RECHECK_FRAMES,
            'research_sites': list(RESEARCH_SITES), 'spot_frames': SPOT_FRAMES, 'poll_frames': POLL_FRAMES,
            'slice': SLICE,
            'objects_ref': OBJECTS_REF, 'building_first': FIRST_BUILDING_ID, 'leaders_va': LEADERS_VA,
            'leader_bytes': LEADER_BYTES, 'ally_mask': ALLY_MASK, 'leader_block': LEADER_BLOCK,
            'treasury_key': TREASURY_KEY, 'cap_key': CAP_KEY, 'cap_off': CAP_OFF, 'low': LOW, 'rearm': REARM,
            'citizen_first': CITIZEN_FIRST, 'citizen_last': CITIZEN_LAST, 'idle_off': IDLE_OFF,
            'on_map_off': ON_MAP_OFF,
            'age_first': AGE_FIRST, 'age_last': AGE_LAST, 'diplos_off': DIPLOS_OFF, 'dip_off': DIP_OFF,
            'dip_bytes': DIP_BYTES, 'dip_treaty': DIP_TREATY, 'dip_offers': DIP_OFFERS, 'dip_attacks': DIP_ATTACKS,
            'seen_fns': list(fns.get('seen') or []),
            'now_fns': list(fns.get('now') or []), 'fns': dict(FNS)}


def _parse(record):
    """One raw entry (a list as the agent records it, or a dict already) -> a dict by FIELDS, or None."""
    if isinstance(record, dict):
        return dict(record)
    if not isinstance(record, (list, tuple)) or len(record) < len(FIELDS):
        return None
    e = dict(zip(FIELDS, (int(v) for v in record[:len(FIELDS)])))
    e['kind'] = KIND_NAMES.get(e['kind'])
    return e if e['kind'] else None


def _is_age(t):
    """A tech type that is an age (Classical .. Information)."""
    return AGE_FIRST <= t <= AGE_LAST


def _view(e, me, insight):
    """The entry as one side may know it: a dict, or None when In sight hides it. me: your leader or None."""
    k = e['kind']
    own = me is not None and e['who'] == me
    sees = me is not None and e['me'] == me          # the seen bits were asked for your player
    seen = e['seen'] if sees else 0
    if k in ('diplo', 'stance'):
        return _diplo_view(e, me, insight, sees)
    out = {'kind': k, 'frame': e['frame'], 'player': e['who'] + 1}
    if e['id'] >= 0:
        out['id'] = e['id']
    if e['x'] >= 0 and e['y'] >= 0:
        out['tile'] = [e['x'], e['y']]
    if e['type'] >= 0:
        out['type'] = e['type']
    if k in ('idle', 'spotted', 'cap', 'low'):        # the poll, about your player and its sight
        if insight and not sees:
            return None
    elif k == 'tech':
        if insight and not own and not _is_age(e['type']):
            return None
    elif k == 'city':
        if insight and me not in (e['a'], e['b']):
            return None
        out.pop('id', None)                           # the city's place in its old owner's list
    elif insight and not own and not (seen & 1) and not (k == 'swapped' and e['a'] == me):
        return None
    names = KIND_FIELDS.get(k) or (None, None)
    for name, v in zip(names, (e['a'], e['b'])):
        if name:
            out[name] = v + 1 if name in ('by_who', 'to_who', 'capturer', 'old_owner') and v >= 0 else v
    if k == 'tech':
        out['researched'] = out.get('researched') == 1
    if k == 'attacked' and insight and e['a'] >= 0 and not (e['a'] == me or seen & 2):
        out.pop('by_who', None)                       # an attacker you did not see is not named
        out.pop('by_id', None)
        out['by_unseen'] = True
    if k == 'trained' and insight and not own:
        out.pop('building', None)                     # you saw the unit, not necessarily where it came from
    if k == 'swapped' and insight and not own and not (seen & 1):
        out.pop('id', None)                           # the object was not seen: only what it became, yours
        out.pop('tile', None)
        out.pop('type', None)
    return out


def known(e, me):
    """A raw entry (a dict by FIELDS) as In sight may know it: the same fields, with -1 for what _view withholds,
    or None when the whole event is hidden. me: your player (from 1). by_unseen marks a hit whose attacker you did
    not see. Diplomacy and stance entries are kept or hidden whole."""
    shown = _view(e, me - 1, True)
    if shown is None:
        return None
    out = dict(e)
    if e['kind'] in ('diplo', 'stance'):
        return out
    for key, fields in (('id', ('id',)), ('tile', ('x', 'y')), ('type', ('type',))):
        if key not in shown:
            out.update(dict.fromkeys(fields, -1))
    for name, field in zip(KIND_FIELDS.get(e['kind']) or (None, None), ('a', 'b')):
        if name and name not in shown:
            out[field] = -1
    if shown.get('by_unseen'):
        out['by_unseen'] = True
    return out


def _mask(m, names):
    """The names whose bit is set in mask m (bit i: names[i])."""
    return [names[i] for i in range(len(names)) if m >> i & 1]


def _diplo_view(e, me, insight, sees):
    """A diplomacy entry as one side may know it. Your own pairs (another player answering you, your stance with
    another) are on your screen as the game's chat lines, so In sight keeps them; another pair only on Engine."""
    out = {'kind': e['kind'], 'frame': e['frame'], 'player': e['who'] + 1}
    if e['kind'] == 'stance':
        if insight and not sees:
            return None
        out.update(was=STANCES[e['a']] if 0 <= e['a'] < 3 else '?', now=STANCES[e['b']] if 0 <= e['b'] < 3 else '?')
        return out
    mine = sees and e['b'] == me
    if insight and not mine:
        return None
    out.update(outcome=e['a'], whom=e['b'] + 1, treaty=TREATIES.get(e['type']),
               gives=_mask(e['x'], RES) if e['x'] > 0 else [], asks=_mask(e['y'], RES) if e['y'] > 0 else [],
               attacks=[i + 1 for i in range(8) if e['id'] > 0 and e['id'] >> i & 1])
    return out


def _diplo_parts(v, me):
    """(label, subject, rest) of a diplomacy or stance event."""
    p = v['player']
    if v['kind'] == 'stance':
        return 'stance', 'player %d' % p, 'now %s with you (was %s)' % (v['now'], v['was'])
    to_me = v.get('whom') == me
    code = v.get('outcome')
    words = DIPLO_OUTCOMES.get(code, 'answers (%s)' % code)
    if not to_me:
        words = words.replace('your offer', "player %d's offer" % v['whom']).replace('gives you', 'gives player %d'
                                                                                        % v['whom'])
    terms = []
    if v.get('treaty'):
        terms.append(v['treaty'])
    if v.get('gives'):
        terms.append('they give %s' % ', '.join(v['gives']))
    if v.get('asks'):
        terms.append('they ask %s' % ', '.join(v['asks']))
    if v.get('attacks'):
        terms.append('a joint attack on %s' % ', '.join('player %d' % q for q in v['attacks']))
    demand = code == 1 and v.get('asks') and not (v.get('treaty') or v.get('gives') or v.get('attacks'))
    if demand:
        words = 'demands tribute'
    rest = words
    if terms and code in (1, 2, 3, 7):
        rest += ': ' + '; '.join(terms)
    if code == 1 and to_me:
        rest += ' (amounts: diplomacy; answer: diplomacy accept %d | reject %d)' % (p, p)
    subject = 'player %d' % p + ('' if to_me else ' to player %d' % v['whom'])
    return 'diplomacy', subject, rest


def select(raw, me, sight):
    """The entries a side may know, as dicts. me: your player (from 1) or None; sight: 'insight' or 'engine'. On
    Engine every entry, each marked 'engine' when In sight would hide it or show less of it."""
    lead = me - 1 if isinstance(me, int) and me >= 1 else None
    out = []
    for r in raw or ():
        e = _parse(r)
        if e is None:
            continue
        shown = _view(e, lead, True)
        if sight == 'insight':
            if shown is not None:
                out.append(shown)
            continue
        full = _view(e, lead, False)
        full['engine'] = shown != full
        out.append(full)
    return out


def _name(world, t):
    """A type's game name from world, else 'type N', or 'object' with no type."""
    n = None
    if world is not None and t is not None and t >= 0:
        try:
            n = world.type_name(t)
        except Exception:
            n = None
    return n or ('type %d' % t if t is not None and t >= 0 else 'object')


def _tech_name(world, t, player):
    """A tech as its player sees it now (world.tech_label: 'Thermodynamics (Science 1, Written Word)', the game's
    name for it in the player's age), else its type name."""
    f = getattr(world, 'tech_label', None)
    if f is not None and t is not None and t >= 0:
        try:
            n = f(t, player)
        except Exception:
            n = None
        if n:
            return n
    return _name(world, t)


def _whose(player, me):
    """'your' for your own player, else "player N's"."""
    return 'your' if player == me else "player %d's" % player


def _parts(v, me, world):
    """-> (label, subject, rest) of one event: the line is "label  subject #ids rest"."""
    k, p = v['kind'], v['player']
    if k in ('diplo', 'stance'):
        return _diplo_parts(v, me)
    own = p == me
    thing = _name(world, v.get('type'))
    building = v.get('id', -1) >= FIRST_BUILDING_ID
    if k == 'attacked':
        if _own_fire(v):
            # a shot of the owner's own that missed and landed on it (Ammo::check_hit takes what stands where the
            # shell falls and spares only the shooter): no enemy there
            return 'own fire', '%s %s' % (_whose(p, me), thing), 'hit by %s own #%d (a stray shot of %s)' % (
                'your' if own else 'its', v['by_id'], 'yours' if own else 'theirs')
        if v.get('by_unseen'):
            by = 'by an attacker not seen'
        elif v.get('by_who', -1) < 0:
            by = 'by attrition'
        else:
            by = 'by %s #%d' % (_whose(v['by_who'], me), v['by_id'])
        return ('under attack' if own else 'attacked'), '%s %s' % (_whose(p, me), thing), by
    if k == 'trained':
        at = ' at building #%d' % v['building'] if v.get('building', -1) >= 0 else ''
        return 'unit trained', '%s %s' % (_whose(p, me), thing), at.strip()
    if k == 'finished':
        return 'building finished', '%s %s' % (_whose(p, me), thing), ''
    if k == 'tech':
        t = v.get('type', -1)
        if _is_age(t):
            return 'age reached', ('' if own else 'player %d:' % p), AGES[t - AGE_FIRST + 1]
        return ('research done' if v.get('researched') else 'tech granted'), ('' if own else 'player %d:' % p), \
            _tech_name(world, t, p)
    if k == 'died':
        if own:
            return ('building lost' if building else 'unit lost'), 'your %s' % thing, ''
        return ('building destroyed' if building else 'unit killed'), "player %d's %s" % (p, thing), ''
    if k == 'swapped':
        to, nid = v.get('to_who'), v.get('new_id', -1)
        word = 'captured' if building else 'converted'
        if own:
            return ('building lost' if building else 'unit lost'), 'your %s' % thing, '(%s by player %s)' % (word, to)
        if to == me:
            if 'id' not in v:
                return word, 'an object of player %d' % p, 'now yours as #%d' % nid
            return word, "player %d's %s" % (p, thing), 'now yours as #%d' % nid
        return word, "player %d's %s" % (p, thing), 'to player %s as #%d' % (to, nid)
    if k == 'city':
        cap, old = v.get('capturer'), v.get('old_owner')
        if cap == me:
            return 'city captured', '', 'from player %s' % old
        if old == me:
            return 'city lost', '', 'to player %s' % cap
        return 'city captured', 'player %s' % cap, 'took a city of player %s' % old
    if k == 'idle':
        return 'citizen idle', 'your %s' % thing, ''
    if k == 'spotted':
        return 'spotted', "player %d's %s" % (p, thing), ''
    res = v.get('resource', -1)
    rname = RES[res] if 0 <= res < len(RES) else 'resource %s' % res
    if k == 'cap':
        return 'at the cap', rname, '(gathering at the commerce cap, %s in stock)' % v.get('amount')
    return 'resources low', rname, '%s left' % v.get('amount')


# the wishlist's quieter events (docs/buttons.md, part E)
MERGE_FRAMES = 150                  # hits on your side within 10 s of a group's first ...
MERGE_TILES = 4                     # ... and within this many tiles of it are one line
ATTRITION_FRAMES = 450              # your attrition hits: one line per 30 s


def _attrition(v):
    """A hit with no attacker: attrition."""
    return v['kind'] == 'attacked' and not v.get('by_unseen') and v.get('by_who', -1) < 0


def _own_fire(v):
    """A hit whose attacker belongs to the victim's own player: friendly fire, not an attack."""
    return v['kind'] == 'attacked' and not v.get('by_unseen') and v.get('by_who', -1) == v['player']


def quiet(vs, me):
    """Other players' attrition hits dropped; your hits merged: by attackers, those within MERGE_FRAMES and
    MERGE_TILES of a group's first hit; by attrition, those within ATTRITION_FRAMES. A group of one stays as it was.
    -> the events, a merged group as one {'kind': 'hits', ...} entry where its first hit was."""
    out, open_groups = [], []
    for v in vs:
        if v['kind'] != 'attacked' or _own_fire(v):     # friendly fire stays a line of its own, never "under attack"
            out.append(v)
            continue
        if v['player'] != me:
            if not _attrition(v):
                out.append(v)
            continue
        by_attrition = _attrition(v)
        tile = v.get('tile')
        group = None
        for candidate in open_groups:
            if candidate['attrition'] != by_attrition:
                continue
            if v['frame'] - candidate['frame'] > (ATTRITION_FRAMES if by_attrition else MERGE_FRAMES):
                continue
            if not by_attrition and (tile is None or candidate['tile'] is None or
                                     max(abs(tile[0] - candidate['tile'][0]),
                                         abs(tile[1] - candidate['tile'][1])) > MERGE_TILES):
                continue
            group = candidate
            break
        if group is None:
            group = {'kind': 'hits', 'frame': v['frame'], 'tile': tile, 'player': me, 'attrition': by_attrition,
                     'events': [], 'engine': v.get('engine', False)}
            open_groups.append(group)
            out.append(group)
        group['events'].append(v)
    return [g['events'][0] if g['kind'] == 'hits' and len(g['events']) == 1 else g for g in out]


def _hits_parts(group, world):
    """(label, subject, rest) of a merged group of hits on your side."""
    victims = {}
    for v in group['events']:
        victims.setdefault(v.get('id'), _name(world, v.get('type')))
    by_type = {}
    for name in victims.values():
        by_type[name] = by_type.get(name, 0) + 1
    what = ', '.join('%d %s' % (n, name) for name, n in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0])))
    n = len(group['events'])
    if group['attrition']:
        return 'under attack', 'your units by attrition:', '%d hits on %d unit%s within 30 s (%s)' % (
            n, len(victims), '' if len(victims) == 1 else 's', ', '.join('#%d' % i for i in list(victims)[:8]))
    who = {}
    unseen = 0
    for v in group['events']:
        if v.get('by_unseen'):
            unseen += 1
        elif v.get('by_who', -1) >= 0:
            who.setdefault(v['by_who'], set()).add(v.get('by_id'))
    by = ['player %d (%d attacker%s)' % (p, len(ids), '' if len(ids) == 1 else 's') for p, ids in sorted(who.items())]
    if unseen:
        by.append('attackers not seen')
    near = 'near (%d, %d):' % tuple(group['tile']) if group['tile'] else 'your side:'
    return 'under attack', '%s %s,' % (near, what), 'by %s, %d hits' % (' and '.join(by) or 'unknown', n)


def format(raw, me, sight, world, raw_lines=False):
    """One line per event, oldest first: "frame N (m:ss)  kind  subject #ids  tile (x, y)". me: your player (from
    1) or None; sight: 'insight' or 'engine'; world: has type_name(type index) -> name or None, and may have
    tech_label(type index, player) -> a tech as that player sees it now (or None). Events of one frame
    that differ only in their ids are one line (x3 #a, #b, #c; each id with its tile when the tiles differ), and the
    techs one player was granted in one frame are one line (techs granted: A, B, C (3))."""
    groups = []
    vs = select(raw, me, sight)
    if not raw_lines:
        vs = quiet(vs, me)
    for v in vs:
        if v['kind'] == 'hits':
            label, subject, rest = _hits_parts(v, world)
            groups.append({'key': (v['frame'], label, subject, rest, v.get('engine', False)), 'ids': [],
                           'tiles': [None], 'names': None})
            continue
        label, subject, rest = _parts(v, me, world)
        engine = v.get('engine', False)
        tile = tuple(v['tile']) if v.get('tile') else None
        if label == 'tech granted':
            key = (v['frame'], label, subject, None, engine)
            if groups and groups[-1]['key'] == key:
                groups[-1]['names'].append(rest)
                continue
            groups.append({'key': key, 'ids': [], 'tiles': [], 'names': [rest]})
            continue
        key = (v['frame'], label, subject, rest, engine)
        if groups and groups[-1]['key'] == key and groups[-1]['ids'] and 'id' in v:
            groups[-1]['ids'].append(v['id'])
            groups[-1]['tiles'].append(tile)
            continue
        groups.append({'key': key, 'ids': [v['id']] if 'id' in v and v['kind'] != 'tech' else [], 'tiles': [tile],
                       'names': None})
    lines = []
    for group in groups:
        frame, label, subject, rest, engine = group['key']
        ids, tiles, names = group['ids'], group['tiles'], group['names']
        one_tile = len(set(tiles)) == 1 and tiles[0] is not None
        idtext = ''
        if names is not None:
            if len(names) > 1:
                label = 'techs granted'
                shown = names[:8] + (['and %d more' % (len(names) - 8)] if len(names) > 8 else [])
                rest = '%s (%d)' % (', '.join(shown), len(names))
            else:
                rest = names[0]
        elif len(ids) == 1:
            idtext = ' #%d' % ids[0]
        elif ids and one_tile:
            idtext = ' x%d %s' % (len(ids), ', '.join('#%d' % i for i in ids))
        elif ids:
            idtext = ' x%d %s' % (len(ids), ', '.join('#%d' % i + (' (%d, %d)' % t if t else '')
                                                     for i, t in zip(ids, tiles)))
        what = ('%s%s %s' % (subject, idtext, rest)).strip()
        t = game_time(frame)
        line = 'frame %d%s  %s  %s' % (frame, ' (%s)' % t if t else '', label, what)
        if one_tile:
            line += '  tile (%d, %d)' % tiles[0]
        lines.append((ENGINE if engine else '') + line)
    return lines
