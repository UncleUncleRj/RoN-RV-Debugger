"""Orders: the game's own player commands from code (docs/wire-play.md, "Orders"; the engine facts in
docs/research/orders.md; Atlas sync.html#issuing).

An order is what a click would send: the agent's 'order' job (hooks/orders.js) builds a group of its own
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
as a code that refusal() (orderwords.py) words.

Players here are numbered from 1 (as units and state count them); the group's +0x4A and the targets' "whom" take
the leader index (from 0): process_group builds the group only when it equals the sender's seat, game.info
.player[console.play].who (PlayerOps._seat).

This file holds the planning: plan() for the verbs, plan_use() for a button `options` named, plan_endless() for the
endless queue, and their helpers. The order tool's other parts: ordertables.py (the engine facts: addresses,
offsets, enums, each verb's command layout in SPECS, the job's arguments), orderwords.py (the refusal lines and costs
in text), ordertargets.py (an order's ids, tiles, targets and types checked as a click checks them), orderoutcome.py
(the reply lines after the turn) and orderworld.py (GameWorld: plan()'s questions answered from the running game).

orders.py is the order tool's public module: the daemon's op mixins (orderops, buttonops, typeops, unitops,
groupops, infoops, talkops, diplomacyops, boardops, playcheckops), buttons.py, diplomacy.py, mcp_tools.py, rondbg.py
and the tests read the tool's names as orders.<name> or import them from orders. So orders.py imports from its parts
both the names it uses itself and, in the block under "Names other modules and the tests read as orders.<name>",
the ones only others read. A from-import binds the same object and none of these names is rebound or patched, so
orders.SPECS is ordertables.SPECS. Of that block only the tests read AI_CLEAR, CONSOLE_REF, FN_MORE, GAMEC_REF,
GARRISON_FNS, LEADERSC_REF, STATE_READS (test_wire_units), GROUP_VTABLE, REFUSED and nearest_gathering
(test_orders, test_order_op, _order_fixtures); production code reads the rest.
"""
from ordertables import (ABOUT_DIST, ADVANCE_DIST, ATTACK, ATTACK_TO, AUTO_EXPLORE, BUILDMASK, BUILD_AT, BUILD_LAST,
                         B_CITY, B_MASKS, CAN_TRANSPORT, CITIZENS, EXPLORE_TO, FLEE_TO, FORM_SAME, FORM_STEPS, GARRISON,
                         GATHER_RADIUS, GROUP_MAX, INFINITE_MASK, MARKET_FLAGS, MORE_VERBS, MOVE_TO, PER_TILE,
                         QUEUE_LAST, QUEUE_NEW, REPAIR, REPEAT_AIR, REPEAT_BUILD, ROTATE_STEP, SET_TRANSPORT, SIEGE,
                         SPECS, UNQUEUE_UNIT, USE_SPECS, U_ANGLE, U_INSIDE, U_INSIDE_WHO, U_MASKS, U_QUEUED,
                         VALIDATE_DISBAND, VALIDATE_SPELL, VERBS, VERIFY_TRADE)
from ordertargets import (check_attackable, form_index, checked_object_target, own_any, own_objects, stance_index,
                          checked_target, checked_tile, checked_type, angle_units, project, signed32, world_xy)
from orderwords import HIDDEN, UNREAD
from units import FIRST_BUILDING_ID

# Names other modules and the tests read as orders.<name>; they live in the files named.
from orderoutcome import NOT_READ_BACK, outcome_line, sent_line, state_outcome, stock_change
from ordertables import (ACTIVE_FNS, AI_CLEAR, BUILD_FIRST, CAPTAIN_FNS, CHECK_ACCEPT, COMMAND_MANAGER, CONSOLE_REF,
                         COST_FNS, FN, FN_MORE, FORMS, GAMEC_REF, GARRISON_FNS, GROUP_VTABLE, JOB, JOB_MS, LEADERSC_REF,
                         LEADERS_VA, LEADER_BYTES, LEADER_OBJECTS_VA, PACKAGE_MAX, PACKAGE_SIZE, PAY_FNS, QUEUE_FAIL,
                         RES_LETTERS, RES_NAMES, RETRY_S, SELF_FNS, STATE_READS, STOCK_KEY, STOCK_OFF, TYPES_REF,
                         UNIT_FIRST, UNIT_LAST, UNIT_MARK_VA, VERBS_ALL, job_args)
from ordertargets import refs
from orderwords import REFUSED, WHY, cost_dict, cost_text, pay_detail, queue_why, refusal
from orderworld import GameWorld, nearest_gathering


# -- every verb: plan() and the jobs (docs/research/orders.md "Per verb") ----------------------------------------------
def plan(verb, me, args, world):
    """-> [job], one per command package: {'verb', 'code', 'len', 'fn', 'group', 'kind', 'ids', 'args', 'checks',
    'target', 'tile', 'type', 'object', 'budget'}. me: your player (from 1). world: what the game answers (object,
    sees, insight, type_index, type_name, map_tiles, blocked, own_building_at). Raises ValueError with the one-line
    refusal."""
    v = str(verb or '').strip().lower().replace('_', '-').replace(' ', '-')
    if v not in SPECS:
        raise ValueError('order verb is one of %s' % ', '.join(VERBS))
    spec = dict(SPECS[v])
    me = int(me)
    q = QUEUE_LAST if args.get('queue') else QUEUE_NEW
    if v in MORE_VERBS:
        return _plan_more(v, spec, me, args, world, q)
    ids, missing = own_objects(v, spec['acts'], me, args, world)
    target = tile = t = obj = None
    checks = []
    notes = []
    if v == 'move':
        tile = checked_tile(v, args, world)
        values = list(world_xy(*tile)) + [q, 0, 0, MOVE_TO, -1, -1, 0]
    elif v == 'attack':
        target = checked_target(v, args, me, world, need=args.get('x') is None)
        if target is None:
            tile = checked_tile(v, args, world)
            spec.update(SPECS['move'])
            values = list(world_xy(*tile)) + [q, 0, 0, ATTACK_TO, -1, -1, 0]
        else:
            check_attackable(target, me, world)
            if args.get('siege'):
                spec.update(SIEGE)
                values = [target[1], target[0] - 1, q]
            else:
                # CommandManager::issue_attack(group, ox, whom, exclude, q): cmd+1 ox, +5 whom (leader index), +9
                # exclude (the interface sends 0), +0xD QueuePos; process_attack -> Group::action_attack(ox, whom, 1,
                # q, exclude)
                values = [target[1], target[0] - 1, 0, q]
    elif v == 'patrol':
        tile = checked_tile(v, args, world)
        values = list(world_xy(*tile)) + [q]
    elif v == 'build' and args.get('target') is not None:
        return _plan_site(v, me, ids, missing, args, world)
    elif v in ('guard', 'garrison', 'repair'):
        target = checked_target(v, args, me, world, own=v != 'guard')
        # a repair on a construction site does nothing (Unit::do_repair ends it): the click there builds
        if v == 'repair' and target[1] >= FIRST_BUILDING_ID and world.built(*target) is False:
            return _plan_site(v, me, ids, missing, args, world)
        values = [target[1], target[0] - 1] + ([QUEUE_NEW, REPAIR] if v == 'repair' else [q])
    elif v == 'halt':
        values = []
    elif v == 'stance':
        values = [stance_index(args)]
    elif v == 'gather':
        if args.get('target') is None and args.get('x') is not None:
            tile = checked_tile(v, args, world)
            oid = world.own_building_at(*tile)
            if oid is None:
                raise ValueError('gather: no building of yours that takes gatherers within %d tiles of (%d, %d) '
                                 '(a farm, camp, mine, ...)' % ((GATHER_RADIUS,) + tile))
            target = (me, oid)
        else:
            target = checked_target(v, args, me, world, own=True)
        if target[1] < FIRST_BUILDING_ID:
            raise ValueError('gather: the target must be your gathering building (a farm, camp, mine, ...)')
        values = [target[1], q]
        checks = [{'check': 'full', 'target': target[1]}]
    elif v == 'build':
        # Group::action_swarm_around (action 6, build): units of types other than 0x32 / 0x33 are split off and
        # only moved to the site (a GroupMoveOrder); the game gives the build order to Citizens
        ids, notes = _builders_of(v, me, ids, world)
        t = checked_type(v, args, world, 'building')
        tile = checked_tile(v, args, world)
        code, why = world.blocked(t, *tile)
        if code:
            raise ValueError('build %s at tile (%d, %d): the site is blocked: %s' % (
                world.type_name(t) or 'type 0x%X' % t, tile[0], tile[1], why))
        x, y = world_xy(*tile)
        values = [x, y, x, y, t, q]
        checks = [{'check': 'avail', 'type': t}, {'check': 'city', 'type': t}, {'check': 'pay', 'type': t}]
    elif v == 'train':
        t = checked_type(v, args, world, 'unit')
        n = int(args.get('count') or 1)
        if not 1 <= n <= 20:
            raise ValueError('train: count is 1 to 20')
        values = [t, n]
        checks = [{'check': 'pay', 'type': t}, {'check': 'can_queue', 'type': t}]
    elif v == 'research':
        t = checked_type(v, args, world, 'tech')
        values = [t, 1]
        checks = [{'check': 'researched', 'type': t}, {'check': 'avail', 'type': t},
                  {'check': 'researching', 'type': t}, {'check': 'pay', 'type': t}, {'check': 'can_queue', 'type': t}]
    elif v == 'unqueue':
        if len(ids) != 1:
            raise ValueError('unqueue: name one building')
        obj = ids[0]
        slot = int(args.get('slot') or 0)
        if not 0 <= slot < 100:
            raise ValueError('unqueue: slot is the queue position, from 0')
        values = [slot]
    elif v == 'rally':
        tile = checked_tile(v, args, world)
        values = list(world_xy(*tile)) + [0, 1 if args.get('queue') else 0]
    elif v == 'eject':
        values = [0, -1, -1, -1]
    jobs = _jobs(v, spec, ids, values, checks, target, tile, t, obj, missing, group=v != 'unqueue')
    if notes:
        jobs[0]['notes'] = notes + list(jobs[0].get('notes') or [])
    return jobs


def _builders_of(v, me, ids, world):
    """(the Citizens among ids, the note naming those left out): only Citizens build."""
    builders = [i for i in ids if (world.object(me, i) or {}).get('type_index') in CITIZENS]
    if not builders:
        raise ValueError('%s: none of %s can build: only Citizens build (the game would only move the others to the '
                         'site)' % (v, ' '.join(str(i) for i in ids[:12])))
    if len(builders) == len(ids):
        return ids, []
    return builders, ['not Citizens, left out (they cannot build): %s' % ' '.join(
        str(i) for i in ids if i not in builders)]


def _plan_site(v, me, ids, missing, args, world):
    """Citizens to a building already under construction, yours or an ally's: what a click on it sends
    (CommandManager::issue_swarm_around, QUEUE_NEW, BUILD_AT)."""
    if any(args.get(k) is not None for k in ('type', 'x', 'y')):
        raise ValueError('%s: name a target, or a type with x and y, not both' % v)
    target = checked_target(v, args, me, world)
    who, oid = target
    if oid < FIRST_BUILDING_ID:
        raise ValueError('%s: the target must be a building' % v)
    ally = who == me or world.is_ally(who)
    if ally is None:
        raise ValueError('%s: whether player %d is your ally %s' % (v, who, UNREAD))
    if not ally:
        raise ValueError('%s: player %d is not your ally: Citizens build only your own or an ally\'s buildings' % (
            v, who))
    done = world.built(who, oid)
    if done:
        raise ValueError('%s: #%d is already finished; use repair' % (v, oid))
    if done is None:
        raise ValueError('%s: whether #%d is finished %s' % (v, oid, UNREAD))
    ids, notes = _builders_of(v, me, ids, world)
    jobs = _jobs(v, SPECS['repair'], ids, [oid, who - 1, QUEUE_NEW, BUILD_AT], [], target, missing=missing)
    if notes:
        jobs[0]['notes'] = notes
    return jobs


def _jobs(v, spec, ids, values, checks, target=None, tile=None, t=None, obj=None, missing=(), group=True):
    """One job per command package (GROUP_MAX ids each). Its budget is the bytes it may add to the package: the
    group (3 + 2 per id + 2) when it has one, and the command (its length + 2)."""
    chunks = [ids[i:i + GROUP_MAX] for i in range(0, len(ids), GROUP_MAX)] if group else [[]]
    jobs = []
    for chunk in chunks:
        budget = (3 + 2 * len(chunk) + 2 if group else 0) + spec['len'] + 2
        jobs.append({'verb': v, 'code': spec['code'], 'len': spec['len'], 'fn': spec['fn'], 'group': group,
                     'kind': spec['acts'], 'ids': chunk, 'args': list(values), 'checks': [dict(c) for c in checks],
                     'target': target, 'tile': tile, 'type': t, 'object': obj, 'budget': budget,
                     'missing': list(missing) if not jobs else []})
    return jobs


# -- the verbs after eject (MORE_VERBS: docs/research/wire-units.md, "Per command" and "Selection traps") --------------
def _wanted_state(args, verb):
    """on / off for a state verb; toggle (order use, as the click): None, decided from the state read."""
    if args.get('on') and args.get('off'):
        raise ValueError('%s: on or off, not both' % verb)
    if args.get('off'):
        return False
    if args.get('on') or not args.get('toggle'):
        return True
    return None


def _ids_to_flip(v, ids, state, want, word):
    """The ids whose state differs from want (a toggle command flips each member it gets: Group::action_unitmask,
    action_buildmask), want None = the click's toggle (on unless every one is on). -> (ids to send, want, notes)."""
    if want is None:
        want = not all(state.get(i) for i in ids)
    send = [i for i in ids if state.get(i) is not None and bool(state[i]) != want]
    notes = []
    same = [i for i in ids if state.get(i) is not None and bool(state[i]) == want]
    if same:
        notes.append('%s already %s: %s' % (word, 'on' if want else 'off', ' '.join(str(i) for i in same[:12])))
    unread = [i for i in ids if state.get(i) is None]
    if unread:
        notes.append('%s could not be read for %s: left out' % (word, ' '.join(str(i) for i in unread[:12])))
    if not send:
        raise ValueError('%s: %s' % (v, '; '.join(notes) or 'nothing to change'))
    return send, want, notes


def _clamp_to_map(world, wx, wy):
    """A point in world units moved onto the map."""
    w, h = world.map_tiles()
    return (min(max(int(wx), 0), w * PER_TILE - 1), min(max(int(wy), 0), h * PER_TILE - 1))


def _with_keys(jobs, **kw):
    """The jobs, each with these keys added (read, want, label, noread, validate ...)."""
    return [dict(j, **kw) for j in jobs]


def _interleave(first, second):
    """Two commands per group chunk, in order (flee to: move then garrison; disembark: set transport then move)."""
    out = []
    for a, b in zip(first, second):
        out += [a, b]
    return out


def _plan_more(v, spec, me, args, world, q):
    """plan() for the verbs of docs/research/wire-units.md: the bytes the button or the click sends (Options::exec,
    picked_spot, execute_at_cursor), with the modifier keys as plain clicks give them (selection trap 3), the
    target checks the click makes (trap 2) and our own ownership checks (traps 5, 7). Each job may carry 'read'
    (what op_order reads before and after: state_outcome) and 'notes' (said before sending)."""
    acts = spec['acts']
    if v in ('come-out',):
        return _plan_come_out(v, spec, me, args, world)
    if v == 'cancel':
        return _plan_cancel(v, spec, me, args, world)
    ids, missing, acts = own_any(v, acts, me, args, world)
    spec['acts'] = acts
    unit = acts == 'unit'
    if v == 'disband':
        # Options::do_disband -> issue_disband after GroupOut::validate_disband (1 = refused) on the group. all = 1
        # (DISBAND_ALL): Group::action_disband stops after the first member with all = 0, and the ids are named.
        # validate_disband refuses more than one building at a time: each building is its own command
        extra = {'validate': VALIDATE_DISBAND, 'validate_args': [], 'validate_refusal': 'disband_invalid',
                 'read': 'alive' if unit else 'building_queue'}
        # unfinished: the undo of a build, which cancels a site and must never raze what has been finished
        cancel = args.get('unfinished')
        if unit:
            if cancel:
                raise ValueError('disband: a cancel names a construction site, not units')
            return _with_keys(_jobs(v, spec, ids, [1], [], missing=missing), **extra)
        jobs = []
        for b in ids:
            checks = []
            if cancel:
                done = world.built(me, b)
                if done is None:
                    raise ValueError('disband: whether #%d is finished %s' % (b, UNREAD))
                if done:
                    raise ValueError('disband: #%d is finished: the cancel was not sent (a disband would raze it)' % b)
                checks = [{'check': 'unfinished', 'id': b}]
            jobs += _with_keys(_jobs(v, spec, [b], [1], checks, missing=missing if not jobs else ()),
                               independent=True, **extra)
        return jobs
    if v in ('alarm', 'all-clear'):
        if unit:
            if v == 'all-clear':
                raise ValueError('all-clear: name buildings of the city (its City Center): the all clear is a city\'s')
            # Group::action_alarm_peasant: each Citizen garrisons into the nearest building
            return _jobs(v, spec, ids, [], [], missing=missing)
        return _plan_alarm(v, spec, me, ids, missing, world)
    if v in ('back-to-work', 'clear-rally'):
        # Options::do_back_to_work: eject all with back_to_work 1, who = eject_o = eject_who = -1;
        # Options::do_clear_gather: GroupOut::issue_gather_point(-1, -1, 0, 0)
        return _jobs(v, spec, ids, [1, -1, -1, -1] if v == 'back-to-work' else [-1, -1, 0, 0], [], missing=missing)
    if v == 'formation':
        # Options::do_formation(form): q = Shift ? 1 : (Alt ? 0 : 2); GroupOut::issue_form(form, 0, q)
        form = form_index(args)
        return _with_keys(_jobs(v, spec, ids, [form, 0, q], [], missing=missing), read='form', want=form)
    if v == 'rotate':
        # Options::do_rotate(angle): GroupOut::issue_form(-2, angle, Alt ? 0 : 1)
        deg = args.get('angle')
        if deg is None:
            raise ValueError('rotate needs --angle in degrees: negative turns left, positive right (the buttons turn '
                             '15; Ctrl 5, Shift 30, Alt 45)')
        if not -180 <= float(deg) <= 180 or float(deg) == 0:
            raise ValueError('rotate: the angle is -180 to 180 degrees, not 0')
        return _jobs(v, spec, ids, [FORM_SAME, angle_units(deg), QUEUE_LAST], [], missing=missing)
    if v in ('about-face', 'advance'):
        return _plan_about(v, spec, me, ids, missing, world, q)
    if v in ('auto-explore', 'repeat', 'transport'):
        return _plan_mask(v, spec, me, ids, missing, args, world, unit)
    if v == 'attack-ground':
        # picked_spot 0x22: the spot on the map; GroupOut::issue_attack_ground refuses ground of a player you are at
        # peace with (LeaderData::is_peace, Console::tell_no_war): the job asks is_peace on the territory's owner
        tile = checked_tile(v, args, world)
        checks = []
        owner = world.territory(*tile)
        if owner is not None and owner != me:
            checks.append({'check': 'peace', 'other': owner - 1})
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q], checks, tile=tile, missing=missing)
    if v == 'follow':
        # picked_spot 7: the object under the cursor must be ObjectData::is_map_unit;
        # GroupOut::issue_follow(ox, whom, q)
        t = checked_object_target(v, args, me, world, kind='unit')
        return _jobs(v, spec, ids, [t[1], t[0] - 1, q], [{'check': 'map_unit', 'who': t[0] - 1, 'id': t[1]}],
                     target=t, missing=missing)
    if v == 'explore-to':
        # picked_spot 0xB: issue_move_to(x, y, q, 0, 0, EXPLORE_TO, -1, -1, 0)
        tile = checked_tile(v, args, world)
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, EXPLORE_TO, -1, -1, 0], [], tile=tile,
                     missing=missing)
    if v == 'flee-to':
        # picked_spot 0xC: your building with garrison room; issue_move_to(its position, q, 0, 0, FLEE_TO, -1, -1, 0)
        # then issue_garrison(ox, whom, QUEUE_LAST)
        t = checked_object_target(v, args, me, world, own=True, kind='building')
        bx, by = world.position(me, t[1])
        move = _jobs(v, spec, ids, [bx, by, q, 0, 0, FLEE_TO, -1, -1, 0],
                     [{'check': 'garrison', 'id': t[1]}], target=t, missing=missing)
        stay = _with_keys(_jobs(v, GARRISON, ids, [t[1], me - 1, QUEUE_LAST], [], target=t), noread=True)
        return _interleave(move, stay)
    if v in ('air-strike', 'transfer'):
        # issue_flight(group, ox, whom, OrderIndex, shift, ctrl, alt): the strike is the right-click on a target
        # (execute_at_cursor, 0x007C69C7) and needs an enemy you see; the transfer (picked_spot 0x23) an object of
        # yours that ObjectData::can_carry(DOMAIN_AIR). The keys as a plain click: 0, 0, 0 (trap 3)
        if v == 'air-strike':
            t = checked_target(v, args, me, world)
            check_attackable(t, me, world)
            return _jobs(v, spec, ids, [t[1], t[0] - 1, ATTACK, 0, 0, 0], [], target=t, missing=missing)
        t = checked_object_target(v, args, me, world, own=True)
        return _jobs(v, spec, ids, [t[1], t[0] - 1, MOVE_TO, 0, 0, 0], [{'check': 'carry_air', 'who': me - 1,
                                                                         'id': t[1]}], target=t, missing=missing)
    if v == 'air-patrol':
        tile = checked_tile(v, args, world)        # picked_spot 0x25: issue_launch_patrol(x, y, q, 0, 0, 0)
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, 0], [], tile=tile, missing=missing)
    if v in ('scramble', 'recall'):
        jobs = _jobs(v, spec, ids, [], [], missing=missing)
        return jobs if unit else _with_keys(jobs, noread=True)
    if v == 'disembark':
        # picked_spot 0x20: GroupOut::issue_set_transport(1), then issue_move_to(x, y, q, 0, 0, MOVE_TO, -1, -1, e 1)
        tile = checked_tile(v, args, world)
        on = _with_keys(_jobs(v, dict(SET_TRANSPORT, acts='unit'), ids, [1], [], tile=tile, missing=missing),
                        noread=True)
        move = _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, MOVE_TO, -1, -1, 1], [], tile=tile)
        return _interleave(on, move)
    if v == 'trade':
        # the right-click on a city or Market (execute_at_cursor 0x007CA02D..0x007CA072): the clicked object is the
        # first endpoint, Console::find_second_target another object under the same point (none: -1); the click's
        # check Console::verify_trade first. who2 when no second target is found (-1 here) is not confirmed by a run
        t = checked_object_target(v, args, me, world, kind='building')
        vals = [t[1], t[0] - 1, -1, -1]
        return _with_keys(_jobs(v, spec, ids, vals + [q], [], target=t, missing=missing), validate=VERIFY_TRADE,
                          validate_args=vals, validate_this='console', validate_refusal='trade_invalid')
    raise ValueError('order verb is one of %s' % ', '.join(VERBS))


def _plan_alarm(v, spec, me, ids, missing, world):
    """Buildings: Group::action_alarm raises the alarm in each member's city whose CityData::city_flags lacks 0x40 and
    rings the all clear where it is set; the first member decides which. So one building per city whose state
    differs from what the verb wants."""
    want = v == 'alarm'
    send, notes, cities = [], [], set()
    for b in ids:
        city = world.field(me, b, B_CITY, '<h')
        if city is None or city < 0:
            notes.append('#%d belongs to no city' % b)
            continue
        if city in cities:
            continue
        cities.add(city)
        state = world.city_alarm(city)
        if state is None:
            notes.append('#%d: its city could not be read' % b)
        elif state == want:
            notes.append('#%d: %s in its city' % (b, 'alarm already raised' if want else 'no alarm raised'))
        else:
            send.append(b)
    if not send:
        raise ValueError('%s: %s' % (v, '; '.join(notes) or 'nothing to change'))
    jobs = _with_keys(_jobs(v, spec, send, [], [], missing=missing), read='alarm', want=want)
    jobs[0]['notes'] = notes
    return jobs


def _plan_about(v, spec, me, ids, missing, world, q):
    """Options::exec case 0x17 / 0x18: from the leader, a point one tile back (about face) or six ahead (advance) along
    its facing; the group without its gathering Citizens; issue_move_to(x, y, q, a 1, b angle, ATTACK_TO, -1, -1, 0).
    Ours: the leader is the first id that is not a Citizen, and Citizens are left out (the click leaves only the
    gathering ones: UnitData::is_gathering is not read here); the click takes the army's centre and facing when the
    selection is a whole army (GroupData::get_loc / get_angle), ours the leader's."""
    keep = [i for i in ids if (world.object(me, i) or {}).get('type_index') not in CITIZENS]
    if not keep:
        raise ValueError('%s: only Citizens named; it moves military units' % v)
    lead = keep[0]
    angle = world.field(me, lead, U_ANGLE, '<I')
    pos = world.position(me, lead)
    if angle is None or pos is None:
        raise ValueError(HIDDEN % ('%d:%d' % (me, lead)))
    x, y = _clamp_to_map(world, *project(pos[0], pos[1], angle, ABOUT_DIST if v == 'about-face' else ADVANCE_DIST))
    jobs = _jobs(v, spec, keep, [x, y, q, 1, signed32(angle), ATTACK_TO, -1, -1, 0], [],
                 tile=(x // PER_TILE, y // PER_TILE), missing=missing)
    left = [i for i in ids if i not in keep]
    if left:
        jobs[0]['notes'] = ['Citizens left out: %s' % ' '.join(str(i) for i in left[:12])]
    return jobs


def _plan_mask(v, spec, me, ids, missing, args, world, unit):
    """auto-explore (Options::do_auto_explore: issue_unitmask(0x100)), repeat (Options::set_air_repeat: aircraft
    issue_unitmask(0x200000), an Airbase issue_buildmask(0x80)) and transport (Options::do_transport:
    issue_set_transport(on), which sets rather than flips). The masks flip each member they reach
    (Group::action_unitmask, action_buildmask), so only the members whose bit differs are sent."""
    want = _wanted_state(args, v)
    if v == 'transport':
        if not unit:
            raise ValueError('transport: name units')
        if want is None:
            state = {i: world.field(me, i, U_MASKS, '<I') for i in ids}
            want = not all(s is not None and s & CAN_TRANSPORT for s in state.values())
        return _with_keys(_jobs(v, spec, ids, [1 if want else 0], [], missing=missing), read='transport', want=want)
    if v == 'auto-explore' or unit:
        bit = AUTO_EXPLORE if v == 'auto-explore' else REPEAT_AIR
        state = {i: None if (m := world.field(me, i, U_MASKS, '<I')) is None else bool(m & bit) for i in ids}
        send, want, notes = _ids_to_flip(v, ids, state, want, v.replace('-', ' '))
        jobs = _with_keys(_jobs(v, spec, send, [bit, 1], [], missing=missing),
                          read='auto_explore' if bit == AUTO_EXPLORE else 'repeat_air', want=want)
    else:
        state = {i: None if (m := world.field(me, i, B_MASKS, '<H')) is None else bool(m & REPEAT_BUILD) for i in ids}
        send, want, notes = _ids_to_flip(v, ids, state, want, 'repeat')
        jobs = _with_keys(_jobs(v, dict(BUILDMASK, acts='building'), send, [REPEAT_BUILD, 0], [], missing=missing),
                          read='repeat_base', want=want)
    jobs[0]['notes'] = notes
    return jobs


def _plan_cancel(v, spec, me, args, world):
    """166 QUEUE is a cancel (Options::exec entry 47, 0x0071B71E..0x0071B847): per member, a building unqueues the
    slot (BuildOut::issue_unqueue), a unit with UnitData::num_queued (a carrier's aircraft) unqueues one
    (CommandManager::issue_unqueue(UnitOut const *, int), no group), any other unit stops casting
    (GroupOut::issue_stop_spell). The no-group command is checked by its receiver only for alive + uid, not the
    sender (selection trap 7): only your own units are named here."""
    ids, missing, acts = own_any(v, 'any', me, args, world)
    if acts == 'building':
        jobs = []
        for b in ids:
            jobs += _with_keys(plan('unqueue', me, dict(args, ids=str(b)), world), label='cancel', independent=True)
        if missing:
            jobs[0]['missing'] = list(missing)
        return jobs
    queued = {i: world.field(me, i, U_QUEUED, '<h') for i in ids}
    jobs = []
    for i in [i for i in ids if queued.get(i)]:
        jobs += _with_keys(_jobs(v, dict(UNQUEUE_UNIT, acts='unit'), [], [0], [], obj=i, group=False),
                           read='unit_queue', label='cancel (unqueue)', independent=True)
    rest = [i for i in ids if not queued.get(i)]
    if rest:
        jobs += _with_keys(_jobs(v, spec, rest, [], []), read='casting', want=False, label='cancel (stop casting)',
                           independent=True)
    jobs[0]['missing'] = list(missing)
    return jobs


def _inside_link(world, links, who, oid):
    """(inside_up, its player from 0) of player who's (from 0) unit, read once: units inside one building name each
    other, so their chains share their links. links: what has been read."""
    if (who, oid) not in links:
        up = world.field(who + 1, oid, U_INSIDE, '<h')
        links[who, oid] = up, None if up is None or up < 0 else world.field(who + 1, oid, U_INSIDE_WHO, '<b')
    return links[who, oid]


def _outermost(world, links, who, oid):
    """The id of what the unit is inside, at the end of its links: a later unit in names the one before it, and a ship
    may be inside something. None when they come round or one cannot be read."""
    seen = set()
    while (who, oid) not in seen:
        seen.add((who, oid))
        up, up_who = _inside_link(world, links, who, oid)
        if up is None:
            return None
        if up < 0 or up >= FIRST_BUILDING_ID:
            return oid if up < 0 else up
        if up_who is None:
            return None
        who, oid = up_who, up
    return None


def _plan_come_out(v, spec, me, args, world):
    """170 EJECT: one unit out of its building (exec entry 48: ObjectData::get_inside, the outermost container; a
    building -> UnitOut::issue_come_out, the 0x31 command with no group; a ship -> everyone out). The receiver checks
    only alive + uid (selection trap 7), so only your own units, each inside a building of yours."""
    ids, missing = own_objects(v, 'unit', me, args, world)
    jobs, notes, links = [], [], {}
    for i in ids:
        up = _inside_link(world, links, me - 1, i)[0]
        if up is None or up < 0:
            notes.append('#%d is not inside anything' % i)
            continue
        cid = _outermost(world, links, me - 1, i)
        if cid is None:
            notes.append('what #%d is inside could not be read; try again' % i)
            continue
        if cid < FIRST_BUILDING_ID:
            notes.append('#%d is aboard ship %d: order disembark %d X Y lands it' % (i, cid, cid))
            continue
        jobs += _with_keys(_jobs(v, spec, [], [], [], obj=i, group=False), read='inside', independent=True)
    if not jobs:
        raise ValueError('come-out: %s' % '; '.join(notes))
    jobs[0]['notes'] = notes
    jobs[0]['missing'] = list(missing)
    return jobs


# -- buttons and the endless queue -------------------------------------------------------------------------------------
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
    if code in buttons.PRESS:
        if entry.get('disabled'):
            raise ValueError('%s: dimmed in the panel' % name)
        # the button's own values, as Options::exec pushes them: a formation's FormIndex (Option.object; FORM_BACK
        # -3), a rotation's 15 degrees (LEFT negative), the toggles flipped as a click flips them
        a = dict(args, toggle=not (args.get('on') or args.get('off')))
        if code == 19 and t is not None and t >= 0:
            a['type'] = t
        elif code == buttons.FORM_BACK:
            a['type'] = FORM_STEPS['previous']
        elif code in (buttons.ROTATE_LEFT, buttons.ROTATE_RIGHT) and a.get('angle') is None:
            a['angle'] = ROTATE_STEP * (-1 if code == buttons.ROTATE_LEFT else 1)
        return [j if j.get('label') else dict(j, label=entry.get('label'))
                for j in plan(buttons.PRESS[code], me, a, world)]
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
        ids, missing = own_objects('use', 'unit', me, args, world)
        flags = entry.get('target') or 0
        target = checked_target('use', args, me, world, need=False)
        tile = None
        if target is not None:
            o = world.object(*target)
            values = [t, target[1], target[0] - 1] + list(world_xy(o.get('x', 0), o.get('y', 0)))
        elif args.get('x') is not None or args.get('y') is not None:
            tile = checked_tile('use', args, world)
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
        ids, missing = own_objects('use', 'building', me, args, world)
        return _jobs('city_gather', USE_SPECS['city_gather'], ids, [buttons.CITY_GATHER[code]], [], missing=missing)
    raise ValueError('%s: not by wire yet' % name)


def plan_endless(me, args, world, on):
    """The endless queue toggle (CommandManager::issue_buildmask(group, INFINITE, 0)) for your buildings. The command
    toggles (Group::action_buildmask), so the caller sends it only to the buildings whose state differs from `on`."""
    ids, missing = own_objects('use', 'building', me, args, world)
    return _jobs('endless', USE_SPECS['endless'], ids, [INFINITE_MASK, 0], [], missing=missing)
