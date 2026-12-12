"""The In sight filter: what the player could see in the game (docs/wire-play.md, "Information" -> "Reads, pulled").

The game answers who sees what itself (Atlas objects.html#sight; docs/research/events-sight.md). The tests run on
the game thread in one agent job ('sees') per read, one round trip:

- an object of another player: the object's own virtual is_seen(player, 0) at vtable +0x48 (UnitData::is_seen
  0x00607A60: in sight now; flag 0 keeps the stealth test). A building (id 2000 and up) passes only when in sight
  now: is_now_seen(player) at +0x17C (BuildData::is_now_seen 0x0062E130), not +0x48, which also answers yes for
  a building seen once (its last known state). The job calls a slot only when it holds one of the named
  implementations (allowed_functions, from rise_z.map); anything else is not called and counts as not seen.
- a tile: explored, WorldData::was_seen(FCoord const &fx, FCoord const &fy, player) 0x006B53F0, and in sight now,
  WorldData::is_seen 0x006B55C0 (same arguments); this = the world ([0x00C061D0]), fog cells = tile / 2.

Shared vision comes with them: every test ANDs the fog bits with the player's ally_mask (leader +0x6929), so an
ally's units pass when the game shares the ally's sight and not otherwise. Other players' records give only what
the game shows every player (leaderdata.shared_view: name, nation, age, score, defeated), allies too.

Fail closed: an object or tile the job could not answer, or a failed job, counts as not seen. Players here are
numbered from 1 as state and units count them; the job takes leader indexes from 0.
"""
import re

from units import FIRST_BUILDING_ID

ENGINE = '[engine] '            # a line of engine knowledge: what In sight would hide
JOB = 'sees'
JOB_MS = 5000
OBJECTS_VA = 0x00C0AB84         # [0x00C0AB84 + 0x1C * leader] -> the leader's object pointers by id
WORLDC_REF = 0x00C061D0         # GameAccessConst::worldc: the World (this of WorldData::was_seen / is_seen)
WAS_SEEN = 0x006B53F0           # WorldData::was_seen: explored
TILE_SEEN = 0x006B55C0          # WorldData::is_seen: in sight now

# the only functions the job may call through an object's vtable: the virtual is_seen(int, int) and
# is_now_seen(int) implementations the map names (census of rise_z.map: 7 and 2)
_SEEN_RX = re.compile(r'^public: virtual int __thiscall (\w+)::is_seen\(int,int\)const\s*$')
_NOW_RX = re.compile(r'^public: virtual int __thiscall (\w+)::is_now_seen\(int\)const\s*$')
_ALLOWED = {}


def allowed_functions(sym):
    """{'seen': [VAs of the virtual *::is_seen(int,int)const], 'now': [VAs of *::is_now_seen(int)const]} from the
    shipped map; empty without symbols (then no object is called, and none is seen)."""
    if sym is None:
        return {'seen': [], 'now': []}
    key = id(sym)
    if key not in _ALLOWED:
        from symbols import UNDNAME_COMPLETE, undecorate
        out = {'seen': [], 'now': []}
        for kind, rx, name in (('seen', _SEEN_RX, r'::is_seen$'), ('now', _NOW_RX, r'::is_now_seen$')):
            rows, _n = sym.search(name, 200)
            out[kind] = sorted({va for va, f, mg, _sh in rows if f and rx.match(undecorate(mg, UNDNAME_COMPLETE))})
        _ALLOWED[key] = out
    return _ALLOWED[key]


def _key(who, oid):
    """An object's (player, id) as ints, the key of the seen answers."""
    return (int(who), int(oid))


def check_all(g, me, objects=(), tiles=(), bounds=None, timing=None):
    """One sight job. me: your player number (from 1); objects: [(player, id)]; tiles: [(x, y)]; bounds: the map in
    tiles (x, y), needed for tiles. -> (seen {(player, id): bool}, explored {(x, y): bool}, in_sight {(x, y): bool},
    error text or None). Your own objects are seen without asking; anything unanswered is False. timing: a list that
    gets the job's own time on the game thread in ms (the board's online budget)."""
    me = int(me)
    objects = list(dict.fromkeys(_key(w, o) for w, o in objects))
    tiles = list(dict.fromkeys((int(x), int(y)) for x, y in tiles))
    seen = {k: k[0] == me for k in objects}
    explored = {t: False for t in tiles}
    in_sight = {t: False for t in tiles}
    ask = [k for k in objects if k[0] != me]
    if bounds is None:
        tiles_in = []
    else:
        tiles_in = [t for t in tiles if 0 <= t[0] < bounds[0] and 0 <= t[1] < bounds[1]]
    if not ask and not tiles_in:
        return seen, explored, in_sight, None
    if not 1 <= me <= 8:
        return seen, explored, in_sight, 'no player of yours to see for'
    allowed = allowed_functions(getattr(g, 'sym', None))
    args = {'me': me - 1, 'objects': [[w - 1, o] for w, o in ask], 'tiles': [list(t) for t in tiles_in],
            'objects_va': OBJECTS_VA, 'building_first': FIRST_BUILDING_ID, 'worldc_ref': WORLDC_REF,
            'was_seen': WAS_SEEN, 'tile_seen': TILE_SEEN, 'seen_fns': allowed['seen'], 'now_fns': allowed['now'],
            'tiles_x': bounds[0] if bounds else 0, 'tiles_y': bounds[1] if bounds else 0}
    try:
        res = g.job(JOB, args, JOB_MS)
    except Exception as e:      # the game's state is unknown: nothing passes
        return seen, explored, in_sight, str(e) or type(e).__name__
    if timing is not None:
        timing.append((res or {}).get('ms'))
    answers = (res or {}).get('objects') or []
    for i, k in enumerate(ask):
        a = answers[i] if i < len(answers) else None
        if not isinstance(a, (list, tuple)) or len(a) < 2:
            continue
        seen[k] = (a[1] is True) if k[1] >= FIRST_BUILDING_ID else (a[0] is True)
    answers = (res or {}).get('tiles') or []
    for i, t in enumerate(tiles_in):
        a = answers[i] if i < len(answers) else None
        if isinstance(a, (list, tuple)) and len(a) >= 2:
            explored[t] = a[0] is True
            in_sight[t] = a[0] is True and a[1] is True
    return seen, explored, in_sight, None


def check(g, me, objects=(), tiles=(), bounds=None):
    """check_all without the in-sight answers for tiles: (seen, explored, error)."""
    seen, explored, _now, err = check_all(g, me, objects, tiles, bounds)
    return seen, explored, err


def sees(g, me, oid):
    """Does your player (me, from 1) see object oid = (player from 1, id) now? Unknown is no."""
    k = _key(*oid)
    return check(g, me, [k])[0][k]


def explored(g, me, x, y):
    """Is tile (x, y) explored for your player (me, from 1)? Unknown is no."""
    import tiles as tl
    r = tl.Reader(g.read, g.base)
    w = tl.world_info(r)
    t = (int(x), int(y))
    return check(g, me, tiles=[t], bounds=(w['tiles_x'], w['tiles_y']))[1][t]


def filter_players(rows, me):
    """players() rows as your player may know them: your own row whole, every other player's (allies too) only the
    fields the game shows everyone (leaderdata.shared_view)."""
    from leaderdata import shared_view
    me = int(me)
    return [dict(r) if r.get('player') == me else shared_view([dict(r, you=False)])[0] for r in rows]


def filter_objects(g, me, objs, why=None):
    """objs: [{'who': player from 1, 'id': id, ...}] -> those your player sees: your own, and others' that the game
    says you see now (one job). An object with no owner is not passed. why: a list that gets the job's error."""
    keys = [_key(o['who'], o['id']) for o in objs if o.get('who') is not None]
    seen, _x, err = check(g, me, keys)
    if err and why is not None:
        why.append(err)
    return [o for o in objs if o.get('who') is not None and seen.get(_key(o['who'], o['id']))]


def mark(full, shown):
    """The whole picture's lines with each line In sight would not show marked ENGINE."""
    keep = set(shown)
    return [ln if ln in keep else ENGINE + ln for ln in full]


def unreadable_line(err, filtered=True):
    """The one line for a failed sight job: what failed, nothing of the game."""
    if filtered:
        return '(the sight could not be read, so nothing of the other players is shown: %s)' % err
    return '(the sight could not be read, so every object is marked as not seen: %s)' % err
