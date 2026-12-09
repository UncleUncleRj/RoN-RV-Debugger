"""Orders: the game's own player commands from code (docs/wire-play.md, "Orders"; the engine facts in
docs/research/orders.md; Atlas sync.html#issuing).

An order is what a click would send: the agent's 'order' job (agent.js, section Orders) builds a group of its own
(a 0x9D4-byte Group: +0x0C count, +0x4A the player's leader index, +0x8CC the ids) and calls the
CommandManager::issue_* function for the verb on the game thread, which asks check_accept_issue and writes the
group and the command bytes into the local CommandPackage (0x00E8FF88). The selection, the camera and the
interface mode are never touched; nothing is written into the game but through those functions, so the run stays
unaltered and the command goes to every machine online like any player's.

plan() turns a verb and its arguments into jobs, one per command package, refusing with one line what a player
could not order: another player's unit, a target that is not there or (on In sight) not seen (the same words for
both), an unknown type, a blocked building site. The checks that need the game's own functions (resources, a tech
available or already researching, a building that can queue it, a full gathering building) run in the job just
before the command, as the interface makes them (GroupOut::issue_queue_up, GroupOut::issue_gather), and come back
as a code that refusal() words.

Players here are numbered from 1 (as units and state count them); the group's +0x4A and the targets' "whom" take
the leader index (from 0): process_group builds the group only when it equals the sender's seat, game.info
.player[console.play].who (PlayOps._seat).
"""
import re

from units import FIRST_BUILDING_ID

# -- engine addresses (stock VAs; rise_z.map names) -------------------------------------------------------------------
COMMAND_MANAGER = 0x00E8FF60        # command_manager: the issue_* functions' this (they ignore it)
PACKAGE_SIZE = 0x00E8FF98           # command_manager+0x38: CommandPackage::size (short) of the local package
PACKAGE_MAX = 0x200                 # CommandPackage::data: add_group / add_command refuse past it
CHECK_ACCEPT = 0x00940A70           # CommandManager::check_accept_issue
GROUP_VTABLE = 0x00B47C34           # Group::`vftable' (not read by add_group; makes the buffer a well-formed Group)
GROUP_BYTES = 0x9D4                 # sizeof(Group)
OBJECTS_VA = 0x00C0AB84             # objects+0x14: [+ 0x1C * leader] -> the leader's object pointers by id
UNIT_MARK_VA = 0x00C0ACCC           # objects+0x15C: ObjectsData::unit_mark[leader]; add_group reports ids past it
TYPES_REF = 0x00E85DDC              # types+0x14: Type * list by type index
LEADERS_VA, LEADER_BYTES = 0x00E3A390, 0x6EEC
FN = {'researching': 0x006DB510,    # LeaderData::researching(TypeIndex, int, int, int): (t, -1, 0, 0) as the interface
      'type_avail': 0x006E33A0,     # LeaderData::type_avail(TypeIndex, int): (t, 1); 4 = available
      'can_queue': 0x0062DA00,      # BuildData::can_queue(TypeIndex)
      'num_gatherers': 0x00630450}  # BuildData::num_gatherers(int, int): (0, 0) against BuildData::gather_max +0x80
PAY_FNS = (0x00667570,)             # TypeData::can_pay_cost(who, -1, -1, 1): the one implementation of vtable +0x84
CAPTAIN_FNS = (0x00610AB0, 0x00472400)   # UnitData / ObjectData::get_captain: the implementations of vtable +0xE4
SELF_FNS = (0x0041C000,)            # a building's vtable +0x3C (its BuildData *): mov eax, ecx; ret (returns this)
MAKE_FNS = (0x0062DB10,)            # BuildData::can_make(TypeIndex, int): a building's vtable +0x198 (the menus' test)
COST_FNS = (0x00664090,)            # TypeData::get_cost(r, who, -1, -1, 0, 1, -1): vtable +0x78, as can_pay_cost asks
QUEUE_FAIL = 0x00CAB3A4             # BuildData::queue_fail: can_queue's reason (1 cannot make, 2 queue full, 5 pay)
CITY_FNS = (0x00472BC0,)            # BuildTypeData::is_city: a building type's vtable +0x64 (Options::picked_spot)
AT_CITY_LIMIT = 0x006E0D30          # LeaderData::at_city_limit (thiscall on the leader): get_total_cities >= limit
CITY_EXEMPT = 0x213                 # the Forbidden City: picked_spot skips the city limit for it
STOCK_OFF, STOCK_KEY = 0x6EB8, 0x8221   # leader +0x6EB8 -> the stock, each word xor 0x8221 (as can_pay_cost reads it)
RES_LETTERS = ('f', 't', 'g', 'k', 'm', 'o')     # food timber wealth knowledge metal oil (Type::load_cost's letters)
RES_NAMES = ('food', 'timber', 'wealth', 'knowledge', 'metal', 'oil')
JOB = 'order'
JOB_MS = 5000
RETRY_S = 3.0                       # a package with no room is retried on the next passes for this long

GROUP_MAX = 64                      # ids per command: an order takes at most 3+128+2 + 0x19+2 bytes of the 0x200, so
                                    # the person's own clicks in the same turn still fit (128 ids: two commands)
QUEUE_LAST, QUEUE_NEW = 1, 2        # QueuePos: a plain click replaces the orders (2), shift adds at the end (1)
MOVE_TO, ATTACK_TO, REPAIR = 1, 2, 13   # OrderIndex
UNIT_FIRST, UNIT_LAST = 0x32, 0x19D
BUILD_FIRST, BUILD_LAST = 0x19E, 0x21E
PER_TILE = 192
GATHER_RADIUS = 2                   # gather at a tile: your gathering building within this many tiles

COMBAT_STANCES = ('aggressive', 'defensive', 'stand-ground', 'raid', 'raze', 'hold-fire')    # CombatStanceIndex
WORKER_STANCES = ('gather', 'build-and-gather', 'build', 'stand')                          # WorkerStanceIndex
STANCE_STEPS = {'next': -1, 'previous': -2}

# verb -> the issue function, its command byte and length (what add_command gets), what it acts on, and what it
# takes. Layouts: docs/research/orders.md, "Per verb" (read from each issue_* and its process_*).
SPECS = {
    'move': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},          # issue_move_to
    'attack': {'fn': 0x009415E0, 'code': 0x04, 'len': 0x11, 'acts': 'unit'},        # issue_attack (a tile: move_to)
    'patrol': {'fn': 0x00941800, 'code': 0x0A, 'len': 0x0A, 'acts': 'unit'},
    'guard': {'fn': 0x00941ED0, 'code': 0x1F, 'len': 0x0D, 'acts': 'unit'},
    'halt': {'fn': 0x009418D0, 'code': 0x0C, 'len': 0x01, 'acts': 'unit'},
    'stance': {'fn': 0x00941530, 'code': 0x02, 'len': 0x05, 'acts': 'unit'},
    'gather': {'fn': 0x00941A20, 'code': 0x13, 'len': 0x09, 'acts': 'unit'},
    'build': {'fn': 0x00941C30, 'code': 0x19, 'len': 0x19, 'acts': 'unit'},
    'repair': {'fn': 0x009416B0, 'code': 0x06, 'len': 0x11, 'acts': 'unit'},        # swarm around, REPAIR, QUEUE_NEW
    'train': {'fn': 0x00941BE0, 'code': 0x18, 'len': 0x09, 'acts': 'building'},    # queue up
    'research': {'fn': 0x00941BE0, 'code': 0x18, 'len': 0x09, 'acts': 'building'},
    'unqueue': {'fn': 0x00942C40, 'code': 0x30, 'len': 0x0F, 'acts': 'building'},   # (WallOut const *, int slot)
    'rally': {'fn': 0x00941B20, 'code': 0x16, 'len': 0x11, 'acts': 'building'},     # gather point
    'garrison': {'fn': 0x00941A70, 'code': 0x14, 'len': 0x0D, 'acts': 'unit'},
    'eject': {'fn': 0x00941CA0, 'code': 0x1A, 'len': 0x11, 'acts': 'building'},     # eject all
}
SIEGE = {'fn': 0x00941650, 'code': 0x05, 'len': 0x0D}                               # issue_siege_attack
VERBS = tuple(SPECS)
VERBS_ALL = VERBS + ('use', 'signal', 'rename')   # use: a button options named (plan_use); signal, rename: the leader
                                                 # commands (diplomacy.py, PlayOps._leader_order)

# the commands only `order use` sends, for a button `options` named (docs/research/buttons.md, the table): not plain
# verbs. 'leader' acts on the player (the command's first argument is your LeaderData, not a group)
USE_SPECS = {
    'spell': {'fn': 0x00941B80, 'code': 0x17, 'len': 0x15, 'acts': 'unit'},        # (group, type, id, who, x, y)
    'buy': {'fn': 0x00942A30, 'code': 0x2E, 'len': 0x0D, 'acts': 'leader'},        # (leader, good, flags)
    'sell': {'fn': 0x00942A80, 'code': 0x2F, 'len': 0x0D, 'acts': 'leader'},
    'city_gather': {'fn': 0x009419D0, 'code': 0x12, 'len': 0x09, 'acts': 'building'},   # (group, t)
    'endless': {'fn': 0x00941F80, 'code': 0x21, 'len': 0x09, 'acts': 'building'},  # issue_buildmask(group, mask, _)
}
INFINITE_MASK = 0x40                # WallData::build_masks: the endless queue bit (Group::action_buildmask)
VALIDATE_SPELL = 0x007095E0         # GroupOut::validate_spell(type, id, who, x, y) on the group, 0 = valid: the click's
                                    # own check (Options::target_spell); a refusal adds the game's feedback line
MARKET_FLAGS = {57: 0, 58: 1, 59: 2, 60: 0, 61: 1, 62: 2}   # Options::exec's pushes: one lot, five, all

# the one line for a target that is not there, or (In sight) not seen: the same words, so a refusal never tells
# whether a hidden object exists
HIDDEN = 'target %s: nothing there that you can see (dead, gone, or not in sight)'

# the job's refusal codes -> one line ({t}: the type's name, {o}: the object)
REFUSED = {
    'not_accepted': 'the game takes no orders now (CommandManager::check_accept_issue said no: a replay, or not '
                    'connected online)',
    'no_valid': 'none of these can take the order now (dead, not yours, or not the leader of its squad)',
    'pay': 'too few resources for {t}',
    'avail': '{t} is not available to you (prerequisites, age or nation)',
    'researching': '{t} is already researched or being researched',
    'can_queue': 'none of these buildings can queue {t} now (wrong building, queue full, or too few resources)',
    'full': 'building {o} is full: no room for more gatherers',
    'city_limit': '{t}: you are at your city limit (LeaderData::at_city_limit), as the interface checks: Civic '
                  'research (City State first) raises the limit',
    'no_type': 'type {t} does not exist',
    'unchecked': 'the check for {t} could not be made (an unknown function in its place), so nothing was sent',
    'package_full': 'this turn\'s command package stayed full (0x200 bytes) for %g s: try again' % RETRY_S,
    'dropped': 'the game kept the group but dropped the command (the package was full)',
    'spell_invalid': '{t}: the game would not cast it now (GroupOut::validate_spell said no, as on a click: the '
                     "target's kind, side or place; the game's reason is in its message log)",
    'size_mismatch': 'the package grew by a size no layout explains, so the order is not called sent',
}


# why a building cannot queue a type now (the read `can`), in the words the order refusals use
WHY = {'avail': 'not available to you yet', 'researching': 'already researched or being researched',
       'pay': 'too few resources', 'full': "the building's queue is full", 'here': 'not available here now',
       'other': 'cannot be queued now'}


def queue_why(it):
    """One 'can' job item -> None (can be queued now) or the reason, checked in the order refusals check."""
    if it.get('avail') != 4:
        return WHY['avail']
    if it.get('researching'):
        return WHY['researching']
    if it.get('pay') is False:
        return WHY['pay']
    if not it.get('can_queue'):
        return {1: WHY['here'], 2: WHY['full'], 5: WHY['pay']}.get(it.get('queue_fail'), WHY['other'])
    return None


def cost_dict(cost):
    """[6 amounts] -> {'food': 50, ...} without the zeros; None when not read."""
    if not cost:
        return None
    return {RES_NAMES[i]: int(v) for i, v in enumerate(cost[:6]) if v}


def cost_text(cost):
    if cost is None:
        return 'cost not read'
    if not cost:
        return 'free'
    return ' '.join('%d%s' % (v, RES_LETTERS[RES_NAMES.index(k)]) for k, v in cost.items())


def refusal(code, type_name=None, obj=None, res=None):
    """One refusal line. res: the job's result; for 'pay' its cost and stock say what is short (unit and building
    costs rise with how many you have, so a cost is never guessed from a list)."""
    line = 'refused: ' + REFUSED.get(code, 'the order job said %s' % code).format(t=type_name or '?', o=obj)
    if code == 'pay' and res:
        line += pay_detail(res.get('cost'), res.get('stock'))
    return line


def pay_detail(cost, stock):
    """': costs 135f, you have 120f (short 15f)' from the job's cost and stock (6 amounts each); '' when unread."""
    if not cost:
        return ''
    need = [(i, int(v)) for i, v in enumerate(cost[:6]) if v]
    if not need:
        return ''
    text = ': costs %s' % ' '.join('%d%s' % (v, RES_LETTERS[i]) for i, v in need)
    if stock:
        text += ', you have %s' % ' '.join('%d%s' % (int(stock[i]), RES_LETTERS[i]) for i, _v in need)
        short = [(i, v - int(stock[i])) for i, v in need if int(stock[i]) < v]
        if short:
            text += ' (short %s)' % ' '.join('%d%s' % (d, RES_LETTERS[i]) for i, d in short)
    return text


def _ref(text, me):
    """'12' -> (me, 12); '2:12' -> (2, 12)."""
    s = str(text).strip()
    m = re.fullmatch(r'(?:(\d+)\s*:\s*)?(\d+)', s)
    if not m:
        raise ValueError('%r is not an id: give a number as units prints it, or PLAYER:ID' % s)
    return (int(m.group(1)) if m.group(1) else int(me)), int(m.group(2))


def refs(ids, me):
    """ids as a string ('1 2,3 2:5') or a list -> [(player, id)] in order, each once."""
    if ids is None:
        return []
    items = ids if isinstance(ids, (list, tuple)) else str(ids).replace(',', ' ').split()
    return list(dict.fromkeys(_ref(i, me) for i in items))


def world_xy(x, y):
    """A tile's centre in world units (Coord): tile * 192 + 96."""
    return int(x) * PER_TILE + PER_TILE // 2, int(y) * PER_TILE + PER_TILE // 2


def _tile(verb, args, world, need=True):
    x, y = args.get('x'), args.get('y')
    if x is None and y is None and not need:
        return None
    if x is None or y is None:
        raise ValueError('%s needs a tile: x and y' % verb)
    w, h = world.map_tiles()
    if not (0 <= int(x) < w and 0 <= int(y) < h):
        raise ValueError('tile (%d, %d) is off the map (%d x %d tiles)' % (int(x), int(y), w, h))
    return int(x), int(y)


def _target(verb, args, me, world, own=False, need=True):
    """The target (player, id) after the checks a player's click makes: there, and seen on In sight. own: only your
    own objects (refused before any lookup, so nothing about another player is asked)."""
    t = args.get('target')
    if t is None:
        if need:
            raise ValueError('%s needs a target: an id (yours) or PLAYER:ID' % verb)
        return None
    who, oid = _ref(t, me)
    if own and who != me:
        raise ValueError('%s: the target must be your own (%s is player %d\'s)' % (verb, t, who))
    o = world.object(who, oid)
    if o is None or (who != me and world.insight and not world.sees(who, oid)):
        raise ValueError(HIDDEN % ('%d:%d' % (who, oid)))
    return who, oid


def _attackable(target, me, world):
    """What the interface checks before it sends an attack (Console::execute_at_cursor, 0x007C9D0A..): the target's
    player is an enemy (LeaderData::is_enemy: either side's diplos stance is war) and your player sees the target
    (its is_seen, vtable +0x48); otherwise the click becomes a move. The command itself checks neither: an attack
    on an ally, or on what you do not see, is queued and dropped (no unit keeps an order)."""
    who, oid = target
    if who == me:
        raise ValueError('attack: %d is your own; the game attacks only enemies' % oid)
    if not world.is_enemy(who):
        raise ValueError('attack: player %d is not at war with you (ally or at peace): the game attacks only '
                         'enemies' % who)
    if not world.sees(who, oid):
        if world.insight:
            raise ValueError(HIDDEN % ('%d:%d' % target))
        raise ValueError('attack: target %d:%d is not in sight of your player, and the game attacks only what you '
                         'see (attack-move to its tile instead)' % target)


def _type(verb, args, world, kind):
    if args.get('type_index') is not None:          # a button's own type (order use): no name round trip
        return int(args['type_index'])
    name = args.get('type')
    if name is None or str(name).strip() == '':
        raise ValueError('%s needs a type: a %s name or type index' % (verb, kind))
    return world.type_index(name, kind)


def _stance(args):
    s = args.get('stance') if args.get('stance') is not None else args.get('type')
    if s is None:
        raise ValueError('stance needs a stance: %s; %s; or next, previous' % (', '.join(COMBAT_STANCES),
                                                                             ', '.join(WORKER_STANCES)))
    w = str(s).strip().lower().replace('_', '-').replace(' ', '-')
    if re.fullmatch(r'-?\d+', w):
        return int(w)
    if w in STANCE_STEPS:
        return STANCE_STEPS[w]
    if w in COMBAT_STANCES:
        return COMBAT_STANCES.index(w)
    if w in WORKER_STANCES:
        return WORKER_STANCES.index(w)
    raise ValueError('no stance %r: %s (military); %s (citizens); next, previous' % (
        s, ', '.join(COMBAT_STANCES), ', '.join(WORKER_STANCES)))


def _own_objects(verb, acts, me, args, world):
    """The ids the order acts on, each checked: yours, and units or buildings as the verb takes. -> (ids, missing):
    an id of yours that is not there (dead since the last read) is left out, as a selection loses a dead unit, and
    named in the sent line; the order is refused only when none is left."""
    rs = refs(args.get('ids'), me)
    if not rs:
        raise ValueError('%s: name your %s by id (ids as units prints them)' % (
            verb, 'units' if acts == 'unit' else 'buildings (ids from 2000)'))
    for who, oid in rs:
        if who != me:
            raise ValueError('not your unit: %d:%d (orders move only your own units and buildings)' % (who, oid))
    ids, missing = [], []
    for _who, oid in rs:
        o = world.object(me, oid)
        if o is None:
            missing.append(oid)
            continue
        if o.get('who', me) != me:
            raise ValueError('not your unit: %d (it belongs to player %s)' % (oid, o.get('who')))
        kind = o.get('kind') or ('building' if oid >= FIRST_BUILDING_ID else 'unit')
        if kind != acts:
            raise ValueError('%s takes %s; %d is a %s' % (verb, 'units' if acts == 'unit' else 'buildings', oid, kind))
        ids.append(oid)
    if not ids:
        oid = missing[0]
        raise ValueError('%s %d: not there (dead, or no such id of yours)%s' % (
            'building' if oid >= FIRST_BUILDING_ID else 'unit', oid,
            '' if len(missing) == 1 else '; none of the %d ids is there' % len(missing)))
    return ids, missing


def plan(verb, me, args, world):
    """-> [job], one per command package: {'verb', 'code', 'len', 'fn', 'group', 'kind', 'ids', 'args', 'checks',
    'target', 'tile', 'type', 'object', 'budget'}. me: your player (from 1). world: what the game answers (object,
    sees, insight, type_index, type_name, map_tiles, blocked, own_building_at). Raises ValueError with the one-line
    refusal."""
    v = str(verb or '').strip().lower()
    if v not in SPECS:
        raise ValueError('order verb is one of %s' % ', '.join(VERBS))
    spec = dict(SPECS[v])
    me = int(me)
    q = QUEUE_LAST if args.get('queue') else QUEUE_NEW
    ids, missing = _own_objects(v, spec['acts'], me, args, world)
    target = tile = t = obj = None
    checks = []
    if v == 'move':
        tile = _tile(v, args, world)
        values = list(world_xy(*tile)) + [q, 0, 0, MOVE_TO, -1, -1, 0]
    elif v == 'attack':
        target = _target(v, args, me, world, need=args.get('x') is None)
        if target is None:
            tile = _tile(v, args, world)
            spec.update(SPECS['move'])
            values = list(world_xy(*tile)) + [q, 0, 0, ATTACK_TO, -1, -1, 0]
        else:
            _attackable(target, me, world)
            if args.get('siege'):
                spec.update(SIEGE)
                values = [target[1], target[0] - 1, q]
            else:
                # CommandManager::issue_attack(group, ox, whom, exclude, q): cmd+1 ox, +5 whom (leader index), +9
                # exclude (the interface sends 0), +0xD QueuePos; process_attack -> Group::action_attack(ox, whom, 1,
                # q, exclude)
                values = [target[1], target[0] - 1, 0, q]
    elif v == 'patrol':
        tile = _tile(v, args, world)
        values = list(world_xy(*tile)) + [q]
    elif v in ('guard', 'garrison', 'repair'):
        target = _target(v, args, me, world, own=v != 'guard')
        values = [target[1], target[0] - 1] + ([QUEUE_NEW, REPAIR] if v == 'repair' else [q])
    elif v == 'halt':
        values = []
    elif v == 'stance':
        values = [_stance(args)]
    elif v == 'gather':
        if args.get('target') is None and args.get('x') is not None:
            tile = _tile(v, args, world)
            oid = world.own_building_at(*tile)
            if oid is None:
                raise ValueError('gather: no building of yours that takes gatherers within %d tiles of (%d, %d) '
                                 '(a farm, camp, mine, ...)' % ((GATHER_RADIUS,) + tile))
            target = (me, oid)
        else:
            target = _target(v, args, me, world, own=True)
        if target[1] < FIRST_BUILDING_ID:
            raise ValueError('gather: the target must be your gathering building (a farm, camp, mine, ...)')
        values = [target[1], q]
        checks = [{'check': 'full', 'target': target[1]}]
    elif v == 'build':
        t = _type(v, args, world, 'building')
        tile = _tile(v, args, world)
        code, why = world.blocked(t, *tile)
        if code:
            raise ValueError('build %s at tile (%d, %d): the site is blocked: %s' % (
                world.type_name(t) or 'type 0x%X' % t, tile[0], tile[1], why))
        x, y = world_xy(*tile)
        values = [x, y, x, y, t, q]
        checks = [{'check': 'avail', 'type': t}, {'check': 'city', 'type': t}, {'check': 'pay', 'type': t}]
    elif v == 'train':
        t = _type(v, args, world, 'unit')
        n = int(args.get('count') or 1)
        if not 1 <= n <= 20:
            raise ValueError('train: count is 1 to 20')
        values = [t, n]
        checks = [{'check': 'pay', 'type': t}, {'check': 'can_queue', 'type': t}]
    elif v == 'research':
        t = _type(v, args, world, 'tech')
        values = [t, 1]
        checks = [{'check': 'avail', 'type': t}, {'check': 'researching', 'type': t}, {'check': 'pay', 'type': t},
                  {'check': 'can_queue', 'type': t}]
    elif v == 'unqueue':
        if len(ids) != 1:
            raise ValueError('unqueue: name one building')
        obj = ids[0]
        slot = int(args.get('slot') or 0)
        if not 0 <= slot < 100:
            raise ValueError('unqueue: slot is the queue position, from 0')
        values = [slot]
    elif v == 'rally':
        tile = _tile(v, args, world)
        values = list(world_xy(*tile)) + [0, 1 if args.get('queue') else 0]
    elif v == 'eject':
        values = [0, -1, -1, -1]
    return _jobs(v, spec, ids, values, checks, target, tile, t, obj, missing, group=v != 'unqueue')


def _jobs(v, spec, ids, values, checks, target=None, tile=None, t=None, obj=None, missing=(), group=True):
    """One job per command package (GROUP_MAX ids each)."""
    chunks = [ids[i:i + GROUP_MAX] for i in range(0, len(ids), GROUP_MAX)] if group else [[]]
    jobs = []
    for chunk in chunks:
        budget = (3 + 2 * len(chunk) + 2 if group else 0) + spec['len'] + 2
        jobs.append({'verb': v, 'code': spec['code'], 'len': spec['len'], 'fn': spec['fn'], 'group': group,
                     'kind': spec['acts'], 'ids': chunk, 'args': list(values), 'checks': [dict(c) for c in checks],
                     'target': target, 'tile': tile, 'type': t, 'object': obj, 'budget': budget,
                     'missing': list(missing) if not jobs else []})
    return jobs


def plan_use(entry, me, args, world):
    """A button `options` named (buttons.name_entries) -> [job], as Options::exec would send it (docs/research/
    buttons.md, the table). Refused in one line before anything is sent: a button with an order verb of its own, a
    button with no Wire press yet, or one the game would not take now (the reason options gave)."""
    import buttons
    code, name = entry['code'], entry.get('name', 'button')
    t = entry.get('type', -1)
    if entry.get('page'):
        raise ValueError('%s opens a build menu: options --page %s lists its buildings' % (name, entry['page']))
    if code in buttons.BUILD_CODES:
        raise ValueError('%s: use order build --type "%s" and a tile' % (name, name.split(' ', 1)[-1]))
    if code in buttons.VERB_OF:
        raise ValueError('%s: use order %s' % (name, buttons.VERB_OF[code]))
    if not buttons.wire_press(entry):
        raise ValueError('%s: not by wire yet' % name)
    ok, why = buttons.availability(entry)
    if ok is False:
        raise ValueError('%s: %s' % (name, why))
    if code in buttons.QUEUE_CODES:
        # units and buildings (a city's upgrade) are checked as a training, techs as research
        verb = 'research' if t > BUILD_LAST else 'train'
        n = int(args.get('count') or 1) if code == 47 else 1
        return [dict(j, label=entry.get('label')) for j in plan(verb, me, dict(args, type_index=t, count=n), world)]
    if code == buttons.SPELL:
        ids, missing = _own_objects('use', 'unit', me, args, world)
        flags = entry.get('target') or 0
        target = _target('use', args, me, world, need=False)
        tile = None
        if target is not None:
            o = world.object(*target)
            values = [t, target[1], target[0] - 1] + list(world_xy(o.get('x', 0), o.get('y', 0)))
        elif args.get('x') is not None or args.get('y') is not None:
            tile = _tile('use', args, world)
            values = [t, -1, -1] + list(world_xy(*tile))
        elif flags:
            raise ValueError('%s %s: give --target ID (or PLAYER:ID) or a tile x y' % (
                name, buttons.target_words(flags)))
        else:
            values = [t, -1, -1, 0, 0]
        return [dict(j, validate=VALIDATE_SPELL)
                for j in _jobs('spell', USE_SPECS['spell'], ids, values, [], target, tile, t, None, missing)]
    if code in buttons.BUY_CODES | buttons.SELL_CODES:
        verb = 'buy' if code in buttons.BUY_CODES else 'sell'
        return _jobs(verb, USE_SPECS[verb], [], [t, MARKET_FLAGS[code]], [], t=t, group=False)
    if code in buttons.CITY_GATHER:
        ids, missing = _own_objects('use', 'building', me, args, world)
        return _jobs('city_gather', USE_SPECS['city_gather'], ids, [buttons.CITY_GATHER[code]], [], missing=missing)
    raise ValueError('%s: not by wire yet' % name)


def plan_endless(me, args, world, on):
    """The endless queue toggle (CommandManager::issue_buildmask(group, INFINITE, 0)) for your buildings. The command
    toggles (Group::action_buildmask), so the caller sends it only to the buildings whose state differs from `on`."""
    ids, missing = _own_objects('use', 'building', me, args, world)
    return _jobs('endless', USE_SPECS['endless'], ids, [INFINITE_MASK, 0], [], missing=missing)


def job_args(job, leader, mp=False):
    """The agent's 'order' job arguments: the job and the addresses it needs. leader: your leader index (from 0);
    mp: a multiplayer game (each add to the package is followed by 0..2 padding bytes)."""
    a = {k: job[k] for k in ('kind', 'group', 'ids', 'args', 'len', 'budget', 'checks', 'code')}
    a.update(who=int(leader), mp=bool(mp), fn_va=job['fn'], object=job['object'], objects_va=OBJECTS_VA,
             unit_mark_va=UNIT_MARK_VA, building_first=FIRST_BUILDING_ID, leaders_va=LEADERS_VA,
             leader_bytes=LEADER_BYTES, types_ref=TYPES_REF, size_va=PACKAGE_SIZE, package_max=PACKAGE_MAX,
             command_manager=COMMAND_MANAGER, check_accept=CHECK_ACCEPT, group_vtable=GROUP_VTABLE,
             group_bytes=GROUP_BYTES, captain_fns=list(CAPTAIN_FNS), pay_fns=list(PAY_FNS), self_fns=list(SELF_FNS),
             cost_fns=list(COST_FNS), city_fns=list(CITY_FNS), city_exempt=CITY_EXEMPT, stock_off=STOCK_OFF,
             stock_key=STOCK_KEY, fn=dict(FN, at_city_limit=AT_CITY_LIMIT), validate_va=job.get('validate'))
    return a


def sent_line(job, res, type_name=None):
    """What was sent: frame, command, ids."""
    what = {'move': 'move to', 'attack': 'attack', 'build': 'build'}.get(job['verb'], job['verb'])
    if job['code'] == SPECS['move']['code'] and job['verb'] == 'attack':
        what = 'attack-move to'
    if job.get('label'):
        what = job['label']                 # order use: the button's label ('upgrade to', 'ability', 'sell')
    where = ''
    if job['tile']:
        where = ' tile (%d, %d)' % job['tile']
    if job['target']:
        where += ' %d:%d' % job['target']
    if job['type'] is not None:
        where += ' %s' % (type_name or 'type 0x%X' % job['type'])
    ids = res.get('sent') or ([job['object']] if job['object'] is not None else [])
    dropped = [list(d) for d in res.get('dropped') or []] + [[i, 'not there: dead'] for i in job.get('missing') or []]
    # soldiers of a squad are ordered through its captain (add_group skips the others): say so, or the ids given
    # and the ids sent look like a loss
    squads = ''
    folded = len(job['ids']) - len(ids) - len(res.get('dropped') or [])
    if job['kind'] == 'unit' and job['group'] and folded > 0:
        squads = ' (%d units in %d squads: the game orders a squad through its captain, the whole squad acts)' % (
            len(job['ids']) - len(res.get('dropped') or []), len(ids))
    return '%s%s sent at frame %s: command 0x%02X, %s %s%s%s' % (
        what, where, res.get('frame'), job['code'], 'buildings' if job['kind'] == 'building' else 'units',
        ' '.join(str(i) for i in ids[:30]) + (' ...' if len(ids) > 30 else ''), squads,
        '; left out: %s' % ', '.join('%s (%s)' % (d[0], d[1]) for d in dropped[:8]) if dropped else '')


NOT_READ_BACK = ('stance', 'rally', 'eject', 'city_gather', 'endless', 'buy', 'sell')       # no field read here shows what these did


def nearest_gathering(buildings, x, y, takes):
    """The id of the building nearest tile (x, y), within GATHER_RADIUS tiles, that takes gatherers (takes(b) ->
    bool: BuildData::gather_max > 0), or None. buildings: [{'id', 'x', 'y'}]."""
    best = None
    for b in buildings:
        d = max(abs(b['x'] - x), abs(b['y'] - y))
        if d <= GATHER_RADIUS and (best is None or d < best[0]) and takes(b):
            best = (d, b['id'])
    return best[1] if best else None


def stock_change(before, after):
    """A Market trade's effect, from the treasury read before and after: 'timber 400 -> 300, wealth 50 -> 137'."""
    if not before or not after:
        return 'the treasury could not be read'
    moved = ['%s %d -> %d' % (RES_NAMES[r], before[r], after[r]) for r in range(6) if before[r] != after[r]]
    return ', '.join(moved) if moved else 'nothing: the treasury did not change (the trade was refused)'


def outcome_line(verb, reads):
    """After the turn ran, what the engine did, from pure reads: units' order lists (count, first order's class) or
    buildings' queue counts. reads: [{'id', 'orders', 'first'}] or [{'id', 'queued_before', 'queued'}]."""
    if verb in NOT_READ_BACK:
        return 'the engine: sent (%s is not read back)' % verb
    if verb == 'spell' and reads and not any(took_order(r) for r in reads if 'was' in r):
        # an ability that acts at once (Forced March) leaves no cast order; one that walks or aims leaves a CastOrder
        return ('the engine: sent; no cast order on the caster (an ability that acts at once leaves none): its effect '
                "or the game's refusal shows in the notices and events")
    if not reads:
        return 'the engine: (nothing read back)'
    if 'queued' in reads[0]:
        grew = [r for r in reads if r['queued'] is not None and r['queued_before'] is not None and
                r['queued'] != r['queued_before']]
        if not grew:
            return 'the engine: nothing: no queue changed (%s)' % ', '.join(
                '%s: %s' % (r['id'], r['queued']) for r in reads[:6])
        return 'the engine: %s' % ', '.join('building %s queue %s -> %s' % (r['id'], r['queued_before'], r['queued'])
                                            for r in grew[:6])
    busy = [r for r in reads if r.get('orders')]
    if verb == 'halt':
        return 'the engine: %d of %d halted (no orders left)' % (len(reads) - len(busy), len(reads))

    def kinds_of(rs):
        kinds = {}
        for r in rs:
            k = (r.get('first') or '?') if r.get('orders') else 'idle'
            kinds[k] = kinds.get(k, 0) + 1
        return ', '.join('%s %d' % kv for kv in sorted(kinds.items(), key=lambda kv: -kv[1]))
    if any('was' in r for r in reads):
        # read before and after: a unit took the order when its first order is a new one, or its list grew (a
        # queued order); one still on the order it had (or idle) did not, whatever that order is
        took = [r for r in reads if took_order(r)]
        kept = [r for r in reads if not took_order(r)]
        if not took:
            return ('the engine: nothing: none of the %d took the order (the game dropped it: units that cannot do '
                    'it, a site or target the command refused, or a limit); they still have: %s' % (
                        len(reads), kinds_of(kept)))
        line = 'the engine: %d of %d took the order (%s)' % (len(took), len(reads), kinds_of(took))
        if kept:
            line += '; %d did not (still: %s)' % (len(kept), kinds_of(kept))
        return line
    if not busy:
        return ('the engine: nothing: none of the %d has an order now (the game dropped it: units that cannot do it, '
                'or a target they cannot attack)' % len(reads))
    return 'the engine: %d of %d have an order now (%s)' % (len(busy), len(reads), kinds_of(busy))


def took_order(r):
    """A unit read before ('was': {'orders', 'ptr', 'first'}) and after the command: did it take the order? Yes when
    its first order is another object or class (a freed order's address can be reused), or its list grew."""
    was = r.get('was')
    if not r.get('orders'):
        return False
    if not was or not was.get('orders'):
        return True
    return (r.get('ptr') != was.get('ptr') or ('first' in was and r.get('first') != was.get('first')) or
            r['orders'] > was['orders'])


class GameWorld:
    """plan()'s questions answered from the running game through PlayOps (pure reads, and the sight and tile jobs)."""
    def __init__(self, ops, g, me, insight):
        self.ops, self.g, self.me, self.insight = ops, g, int(me), bool(insight)
        self._objs = {}

    def _of(self, who):
        if who not in self._objs:
            if not 1 <= who <= 8:
                self._objs[who] = {}
            else:
                us = [dict(u, kind='unit', who=who) for u in self.ops._units_of(self.g, who)]
                bs = [dict(b, kind='building', who=who) for b in self.ops._buildings_of(self.g, who)]
                self._objs[who] = {o['id']: o for o in us + bs}
        return self._objs[who]

    def object(self, who, oid):
        return self._of(int(who)).get(int(oid))

    def sees(self, who, oid):
        import sight
        return sight.sees(self.g, self.me, (who, oid))

    def type_index(self, name, kind):
        return self.ops.order_type_index(self.g, name, kind)

    def type_name(self, index):
        return self.ops.type_name(self.g, index)

    def map_tiles(self):
        import tiles
        w = tiles.world_info(tiles.Reader(self.g.read, self.g.base))
        if not w['wdata'] or w['tiles_x'] <= 0:
            raise RuntimeError('there is no map yet (no match is loaded)')
        return w['tiles_x'], w['tiles_y']

    def is_enemy(self, who):
        """LeaderData::is_enemy by pure reads (Atlas diplomacy.html): at war when either side's diplos word
        (leader +0x74 + 4 * other) is 0 (DIPLO_WAR). Unreadable: not an enemy (no attack is sent)."""
        import struct
        from common import to_live
        a, b = self.me - 1, int(who) - 1
        if a == b or not 0 <= b < 8:
            return False
        try:
            mine = struct.unpack('<i', self.g.read(to_live(LEADERS_VA + a * LEADER_BYTES + 0x74 + 4 * b,
                                                           self.g.base), 4))[0]
            theirs = struct.unpack('<i', self.g.read(to_live(LEADERS_VA + b * LEADER_BYTES + 0x74 + 4 * a,
                                                             self.g.base), 4))[0]
        except Exception:
            return False
        return mine == 0 or theirs == 0

    def blocked(self, index, x, y):
        return self.ops._placement(self.g, index, x, y, self.me)

    def own_building_at(self, x, y):
        """Your building at tile (x, y) that takes gatherers (BuildData::gather_max, +0x80, above 0)."""
        import struct
        from common import to_live
        from units import OBJECTS_REF

        def takes(b):
            try:
                objs = struct.unpack('<I', self.g.read(to_live(OBJECTS_REF, self.g.base), 4))[0]
                arr = struct.unpack('<I', self.g.read(objs + 0x14 + 0x1C * (self.me - 1), 4))[0]
                p = struct.unpack('<I', self.g.read(arr + 4 * b['id'], 4))[0]
                return bool(p) and struct.unpack('<b', self.g.read(p + 0x80, 1))[0] > 0
            except Exception:
                return False
        own = [o for o in self._of(self.me).values() if o['kind'] == 'building']
        return nearest_gathering(own, x, y, takes)
