"""Events, pushed (docs/wire-play.md, "Information" -> "Events, pushed"; docs/research/events-sight.md (b)).

The agent (agent.js, the Events section) hooks the engine functions below and records what happens into a ring of
512 entries; three more kinds come from a poll it runs on the game thread once a second of game time. `events
[--wait S]` drains the ring and shows one line per event: frame, kind, ids, tile.

Hooks (stock VAs, rise_z.map names); every one reads only, copying the fields it needs as the call starts:
- under attack: Object::take_damage 0x00652020 (victim ECX; attacker id and player the 7th and 8th stack
  arguments, -1 for attrition); hot, so at most one entry per victim per 75 frames (5 s), and none for a dead victim
- unit trained: Build::train 0x0062F9B0 (building ECX, type arg 1, the new unit's id its return; -1 failed); the
  tile is the new unit's
- building finished: Build::activate 0x00623E20 with arg 1 = 0 (construction complete; captures pass 1)
- research done / age reached: Leader::gain_tech 0x006DCB60 (leader ECX, tech arg 1; ages are techs 544..550)
- unit lost / building lost: Object::die 0x00647080 (victim ECX)
- converted / captured: Unit::swap_team 0x006118D0, Build::swap_team 0x00628210 (object ECX, new owner arg 1,
  the new id the return)
- city captured / lost: Cities::capture_city 0x00733380 (capturer arg 1, the city's index arg 2, old owner arg 3)
Polled (no cheap engine hook; in the agent, on the game thread, not when `events` is read):
- spotted: another player's unit or building that comes into your sight (the objects' own is_seen tests, as
  sight.py asks them), at most once per object per 900 frames (60 s); players whose sight you share are left out
- citizen idle: your citizens (types 0x32..0x35) with no order (UnitData +0xDC, the order list's head, is 0)
- resources low (below 100, again after rising to 150) and at the commerce cap (the leader block's flag)

Sight. Every entry carries the agent's answer, at the moment of the event, to "does your player see it": the
same named is_seen / is_now_seen functions sight.py's job calls (a dead object cannot be asked later). On In sight
only your own events and what you saw of others pass: other players' research and cities never do, their ages do
(the game shows every player's age). The agent itself keeps nothing else on In sight, and on a switch from Engine
to In sight it drops what In sight would hide and the count of what overflowed before it. On Engine every event
passes, each line In sight would not show marked [engine].

Entries: [kind, frame, who, id, x, y, type, a, b, seen, me]; who and me are leader indexes (player - 1); x, y
tiles (-1: none); seen bit 0 the subject, bit 1 the other object (the attacker); a, b per kind (KIND_FIELDS).
"""
from sight import ENGINE
from talk import game_time

KIND = {'attacked': 1, 'trained': 2, 'finished': 3, 'tech': 4, 'died': 5, 'swapped': 6, 'city': 7, 'idle': 8,
        'spotted': 9, 'cap': 10, 'low': 11}
KIND_NAMES = {v: k for k, v in KIND.items()}
FIELDS = ('kind', 'frame', 'who', 'id', 'x', 'y', 'type', 'a', 'b', 'seen', 'me')
# what a and b hold per kind
KIND_FIELDS = {'attacked': ('by_who', 'by_id'), 'trained': (None, 'building'), 'swapped': ('to_who', 'new_id'),
               'city': ('capturer', 'old_owner'), 'cap': ('resource', 'amount'), 'low': ('resource', 'amount')}
RES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')
AGES = ('Ancient', 'Classical', 'Medieval', 'Gunpowder', 'Enlightenment', 'Industrial', 'Modern', 'Information')
AGE_FIRST, AGE_LAST = 544, 550        # CLASSICAL_AGE .. INFORMATION_AGE (rise.pdb TypeIndex)
FIRST_BUILDING_ID = 2000

RING = 512                            # entries the agent keeps between two reads
HIT_FRAMES = 75                       # under attack: one entry per victim per 5 s of game time
SPOT_FRAMES = 900                     # spotted: once per object per 60 s of game time
POLL_FRAMES = 15                      # the poll: once a second of game time
SLICE = 200                           # objects the spotted sweep tests per pump pass (spreads its cost)
LOW, REARM = 100, 150                 # resources low: below LOW, armed again at REARM

FNS = {'take_damage': 0x00652020, 'die': 0x00647080, 'train': 0x0062F9B0, 'activate': 0x00623E20,
       'gain_tech': 0x006DCB60, 'capture_city': 0x00733380, 'unit_swap': 0x006118D0, 'build_swap': 0x00628210}
OBJECTS_REF = 0x00C0618C              # GameAccess::objects (units.py)
LEADERS_VA, LEADER_BYTES, LEADER_BLOCK = 0x00E3A390, 0x6EEC, 0x6EB8
ALLY_MASK = 0x6929                    # LeaderData::ally_mask: whose sight this player shares
TREASURY_KEY, CAP_OFF, CAP_KEY = 0x8221, 0x4C, 0x8932      # leader block: treasury, "at the cap" (Atlas players)
CITIZEN_FIRST, CITIZEN_LAST = 0x32, 0x35
IDLE_OFF = 0xDC                       # UnitData: the order list's head node; 0 = no order


def entry(kind, frame, who, id=-1, x=-1, y=-1, type=-1, a=-1, b=-1, seen=0, me=0):
    """One raw entry as the agent records it (tests and documentation)."""
    return [KIND[kind], frame, who, id, x, y, type, a, b, seen, me]


def hook_config(me, keep_all, fns):
    """The agent's eventsOn configuration. me: your leader (player - 1, -1 unknown); keep_all: Engine (the agent
    keeps every event) or In sight (only yours and what you see); fns: sight.allowed_functions(sym)."""
    return {'me': me if isinstance(me, int) and 0 <= me < 8 else -1, 'keep_all': bool(keep_all), 'ring': RING,
            'hit_frames': HIT_FRAMES, 'spot_frames': SPOT_FRAMES, 'poll_frames': POLL_FRAMES, 'slice': SLICE,
            'objects_ref': OBJECTS_REF, 'building_first': FIRST_BUILDING_ID, 'leaders_va': LEADERS_VA,
            'leader_bytes': LEADER_BYTES, 'ally_mask': ALLY_MASK, 'leader_block': LEADER_BLOCK,
            'treasury_key': TREASURY_KEY, 'cap_key': CAP_KEY, 'cap_off': CAP_OFF, 'low': LOW, 'rearm': REARM,
            'citizen_first': CITIZEN_FIRST, 'citizen_last': CITIZEN_LAST, 'idle_off': IDLE_OFF,
            'age_first': AGE_FIRST, 'age_last': AGE_LAST, 'seen_fns': list(fns.get('seen') or []),
            'now_fns': list(fns.get('now') or []), 'fns': dict(FNS)}


def _parse(r):
    if isinstance(r, dict):
        return dict(r)
    if not isinstance(r, (list, tuple)) or len(r) < len(FIELDS):
        return None
    e = dict(zip(FIELDS, (int(v) for v in r[:len(FIELDS)])))
    e['kind'] = KIND_NAMES.get(e['kind'])
    return e if e['kind'] else None


def _is_age(t):
    return AGE_FIRST <= t <= AGE_LAST


def _view(e, me, insight):
    """The entry as one side may know it: a dict, or None when In sight hides it. me: your leader or None."""
    k = e['kind']
    own = me is not None and e['who'] == me
    sees = me is not None and e['me'] == me          # the seen bits were asked for your player
    seen = e['seen'] if sees else 0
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
    n = None
    if world is not None and t is not None and t >= 0:
        try:
            n = world.type_name(t)
        except Exception:
            n = None
    return n or ('type %d' % t if t is not None and t >= 0 else 'object')


def _whose(player, me):
    return 'your' if player == me else "player %d's" % player


def _parts(v, me, world):
    """-> (label, subject, rest) of one event: the line is "label  subject #ids rest"."""
    k, p = v['kind'], v['player']
    own = p == me
    thing = _name(world, v.get('type'))
    building = v.get('id', -1) >= FIRST_BUILDING_ID
    if k == 'attacked':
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
        return 'research done', ('' if own else 'player %d:' % p), _name(world, t)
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


def format(raw, me, sight, world):
    """One line per event, oldest first: "frame N (m:ss)  kind  subject #ids  tile (x, y)". me: your player (from
    1) or None; sight: 'insight' or 'engine'; world: has type_name(type index) -> name or None. Events of one frame
    that differ only in their ids are one line (x3 #a, #b, #c)."""
    groups = []
    for v in select(raw, me, sight):
        label, subject, rest = _parts(v, me, world)
        key = (v['frame'], label, subject, rest, v.get('engine', False))
        if groups and groups[-1]['key'] == key and 'id' in v:
            groups[-1]['ids'].append(v['id'])
            continue
        groups.append({'key': key, 'ids': [v['id']] if 'id' in v and v['kind'] != 'tech' else [],
                       'tile': v.get('tile')})
    lines = []
    for gr in groups:
        frame, label, subject, rest, engine = gr['key']
        ids = gr['ids']
        idtext = ''
        if len(ids) == 1:
            idtext = ' #%d' % ids[0]
        elif ids:
            idtext = ' x%d %s' % (len(ids), ', '.join('#%d' % i for i in ids))
        what = ('%s%s %s' % (subject, idtext, rest)).strip()
        t = game_time(frame)
        ln = 'frame %d%s  %s  %s' % (frame, ' (%s)' % t if t else '', label, what)
        if gr['tile']:
            ln += '  tile (%d, %d)' % tuple(gr['tile'])
        lines.append((ENGINE if engine else '') + ln)
    return lines
