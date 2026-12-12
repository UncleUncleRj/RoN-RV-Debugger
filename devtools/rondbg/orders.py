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
as a code that refusal() words.

Players here are numbered from 1 (as units and state count them); the group's +0x4A and the targets' "whom" take
the leader index (from 0): process_group builds the group only when it equals the sender's seat, game.info
.player[console.play].who (PlayerOps._seat).
"""
import re

from units import ACTIVE_FN, FIRST_BUILDING_ID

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
                                   # (only the queues: a tech already researched is not 'researching')
      'has_tech': 0x006E0C80,      # LeaderData::has_tech(TypeIndex): for a tech, bit t of the leader's +0x6C18 set;
                                   # BuildData::can_make refuses a tech the leader has (queue_fail 1)
      'type_avail': 0x006E33A0,     # LeaderData::type_avail(TypeIndex, int): (t, 1); 4 = available
      'can_queue': 0x0062DA00,      # BuildData::can_queue(TypeIndex)
      'num_gatherers': 0x00630450}  # BuildData::num_gatherers(int, int): (0, 0) against BuildData::gather_max +0x80
PAY_FNS = (0x00667570,)             # TypeData::can_pay_cost(who, -1, -1, 1): the one implementation of vtable +0x84
CAPTAIN_FNS = (0x00610AB0, 0x00472400)   # UnitData / ObjectData::get_captain: the implementations of vtable +0xE4
SELF_FNS = (0x0041C000,)            # a building's vtable +0x3C (its BuildData *): mov eax, ecx; ret (returns this)
MAKE_FNS = (0x0062DB10,)            # BuildData::can_make(TypeIndex, int): a building's vtable +0x198 (the menus' test)
COST_FNS = (0x00664090,)            # TypeData::get_cost(r, who, -1, -1, 0, 1, -1): vtable +0x78, as can_pay_cost asks
QUEUE_FAIL = 0x00CAB3A4             # BuildData::queue_fail: can_queue's reason (1 cannot make, 2 queue full, 5 pay)
ACTIVE_FNS = (ACTIVE_FN,)           # WallData::is_active: a building's vtable +0x4C, (flags +8) & 4: finished,
                                    # not a construction site (BuildData::can_make's first test)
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
    # the unit and building commands of docs/research/wire-units.md ("Per command": each layout read from the issue_*
    # machine code: the command byte, the stores, the length pushed to add_command, the ret). 'any': units or buildings
    'disband': {'fn': 0x00941AD0, 'code': 0x15, 'len': 0x05, 'acts': 'any'},        # (group, all)
    'cancel': {'fn': 0x00941E30, 'code': 0x1D, 'len': 0x01, 'acts': 'any'},         # 166 QUEUE: stop spell / unqueue
    'alarm': {'fn': 0x00941D00, 'code': 0x1B, 'len': 0x01, 'acts': 'any'},
    'all-clear': {'fn': 0x00941D00, 'code': 0x1B, 'len': 0x01, 'acts': 'any'},     # the same command (a toggle)
    'back-to-work': {'fn': 0x00941CA0, 'code': 0x1A, 'len': 0x11, 'acts': 'building'},  # eject all, back_to_work 1
    'formation': {'fn': 0x00941580, 'code': 0x03, 'len': 0x0D, 'acts': 'unit'},     # (group, form, rotate, q)
    'rotate': {'fn': 0x00941580, 'code': 0x03, 'len': 0x0D, 'acts': 'unit'},        # form -2 (FORM_SAME), an angle
    'about-face': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},    # move_to, ATTACK_TO, a 1, b angle
    'advance': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},
    'auto-explore': {'fn': 0x00941F30, 'code': 0x20, 'len': 0x09, 'acts': 'unit'},  # unitmask 0x100 (a toggle)
    'repeat': {'fn': 0x00941F30, 'code': 0x20, 'len': 0x09, 'acts': 'any'},         # aircraft 0x200000; Airbase below
    'attack-ground': {'fn': 0x009417A0, 'code': 0x09, 'len': 0x0A, 'acts': 'unit'},  # (group, x, y, q byte)
    'follow': {'fn': 0x00941E70, 'code': 0x1E, 'len': 0x0D, 'acts': 'unit'},        # (group, ox, whom, q)
    'explore-to': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},    # move_to, EXPLORE_TO
    'flee-to': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},       # move_to FLEE_TO, then garrison
    'air-strike': {'fn': 0x00941D40, 'code': 0x1C, 'len': 0x19, 'acts': 'unit'},    # flight (ox, whom, ATTACK, 0, 0, 0)
    'transfer': {'fn': 0x00941D40, 'code': 0x1C, 'len': 0x19, 'acts': 'unit'},      # flight (ox, whom, MOVE_TO, ...)
    'air-patrol': {'fn': 0x00941860, 'code': 0x0B, 'len': 0x19, 'acts': 'unit'},    # launch patrol (x, y, q, 0, 0, 0)
    'scramble': {'fn': 0x00941DF0, 'code': 0x24, 'len': 0x01, 'acts': 'any'},
    'recall': {'fn': 0x00941DB0, 'code': 0x23, 'len': 0x01, 'acts': 'any'},         # 45 RETURN and 46 RECALL
    'transport': {'fn': 0x00941910, 'code': 0x0E, 'len': 0x05, 'acts': 'unit'},     # set transport (on)
    'disembark': {'fn': 0x00941720, 'code': 0x07, 'len': 0x16, 'acts': 'unit'},     # set transport 1, then move e 1
    'trade': {'fn': 0x00941960, 'code': 0x11, 'len': 0x15, 'acts': 'unit'},         # (ox1, who1, ox2, who2, q)
    'come-out': {'fn': 0x00942C90, 'code': 0x31, 'len': 0x0B, 'acts': 'unit'},      # (UnitOut *): no group
    'clear-rally': {'fn': 0x00941B20, 'code': 0x16, 'len': 0x11, 'acts': 'building'},  # gather point (-1, -1, 0, 0)
}
SIEGE = {'fn': 0x00941650, 'code': 0x05, 'len': 0x0D}                               # issue_siege_attack
UNQUEUE_UNIT = {'fn': 0x00942CE0, 'code': 0x30, 'len': 0x0F}   # issue_unqueue(UnitOut const *, int): the int not stored
SET_TRANSPORT = {'fn': 0x00941910, 'code': 0x0E, 'len': 0x05}  # issue_set_transport(group, on)
GARRISON = dict(SPECS['garrison'])
BUILDMASK = {'fn': 0x00941F80, 'code': 0x21, 'len': 0x09}      # issue_buildmask(group, mask, _): Airbase repeat
VERBS = tuple(SPECS)
MORE_VERBS = VERBS[VERBS.index('eject') + 1:]                   # planned by _plan_more
VERBS_ALL = VERBS + ('use', 'signal', 'rename')   # use: a button options named (plan_use); signal, rename: the leader
                                                 # commands (diplomacy.py, DiplomacyOps._leader_order)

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

# -- the unit and building commands (docs/research/wire-units.md) ---------------------------------------------------
VALIDATE_DISBAND = 0x0070A4A0       # GroupOut::validate_disband (ECX = group, no args), 1 = refused: Options::do_disband
VERIFY_TRADE = 0x007C4FA0           # Console::verify_trade(ox1, who1, ox2, who2) (ECX = console), != 0 = refused
CONSOLE_REF = 0x00C06210            # MiscAccess::console
GAMEC_REF = 0x00C061E8              # GameAccessConst::gamec -> the Game; +0x20 = GameInfo::flags (Game +0xC info, +0x14)
LEADERSC_REF = 0x00C061E0           # GameAccessConst::leadersc -> leaders; +0 LeaderData::leader_flags
# selection trap 1: Options::exec (0x00718919..0x0071895C) and Console::execute_at_cursor (+0xF5) first send
# issue_unitmask(UNIT_AI_CONTROL, 1) on a unit selection when GameInfo::flags & 0x10 and the owner's leader_flags & 8
# (Group::action_unitmask only ever clears that bit); the order job does the same for every unit group
AI_CLEAR = {'gamec_ref': GAMEC_REF, 'flags_off': 0x20, 'flags_bit': 0x10, 'leadersc_ref': LEADERSC_REF,
            'leader_bit': 0x8, 'fn': 0x00941F30, 'mask': 0x40000, 'len': 0x09}
FN_MORE = {'is_peace': 0x006E1200,  # LeaderData::is_peace(other) (ECX = your leader): picked_spot 0x22, attack ground
           'is_map_unit': 0x0046FFA0,   # ObjectData::is_map_unit (ECX = object): picked_spot 7, follow
           'can_carry': 0x00646C40}     # ObjectData::can_carry(DomainIndex) (ECX = object), 2 = air: picked_spot 0x23
GARRISON_FNS = (0x0063ED40,)        # WallData::get_garrison_limit: vtable +0x178 of every building class (picked_spot 0xC)

U_ANGLE = 0x50                      # UnitData::angle (ulong; a full turn = 2**32)
U_MASKS = 0x68                      # UnitData::unit_masks
U_INSIDE, U_INSIDE_WHO = 0x82, 0xB4     # UnitData::inside_up (the container's id, -1 none) and the container's leader
U_QUEUED = 0xA0                     # UnitData::num_queued (a carrier's aircraft queue: Unit::action_unqueue)
U_FORM = 0xAA                       # UnitData::form (FormIndex)
B_MASKS = 0x60                      # WallData::build_masks
B_CITY = 0x72                       # BuildData::city
CITIES_ARR = 0x00C09970             # cities + 0x10: [+ 0x1C * leader] -> CityData * by city index (Group::action_alarm)
CITY_FLAGS, CITY_ALARM = 0x04, 0x40     # CityData::city_flags: bit 0 alive, 0x40 the alarm is raised
POS_XOR = 0x63637                   # object +0x10 / +0x14: the position in world units, xor this
AUTO_EXPLORE, REPEAT_AIR, CAN_TRANSPORT, CASTING = 0x100, 0x200000, 0x800000, 0x20000     # UnitMask (rise.pdb)
REPEAT_BUILD = 0x80                 # WallData::build_masks: an Airbase's repeat (Options::set_air_repeat)
EXPLORE_TO, FLEE_TO, ATTACK = 3, 4, 10      # OrderIndex
FORMS = ('line', 'refused', 'envelop', 'echelon-right', 'echelon-left')     # FormIndex 0..4 (rise.pdb)
FORM_STEPS = {'next': -1, 'previous': -3}   # FORM_NEXT, FORM_BACK
FORM_SAME = -2
CITIZENS = (0x32, 0x33)             # the Citizen type line: about face and advance leave gathering Citizens behind;
                                   # build sends only these (Group::action_swarm_around)
ABOUT_DIST, ADVANCE_DIST = -192, 0x480      # Options::exec case 0x17 / 0x18: one tile back, six tiles ahead
ROTATE_STEP = 15                    # LEFT / RIGHT without modifier keys: 15 degrees (Options::exec 0x0071A9CD..)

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
    'researched': '{t} is already researched',
    'researching': '{t} is being researched (it is in a queue of yours)',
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
    'disband_invalid': 'the game would not disband this (GroupOut::validate_disband said no, as on a click: one '
                       'building at a time, a City Center with buildings left, a raze already under way, or a '
                       "building that cannot be razed now; the game's reason is in its message log)",
    'trade_invalid': 'the game would not set up this trade route (Console::verify_trade said no, as on a click: an '
                     "enemy's city, no city of yours on the route, or its routes are full; the game's reason is in "
                     'its message log)',
    'peace': 'that tile is the territory of a player you are at peace with: the game bombards only enemy or neutral '
             'ground you are at war with (declare war first, or pick another tile)',
    'not_map_unit': 'the target is not a unit on the map (inside a building or ship, or not a unit): the game follows '
                    'only units it can see on the map',
    'target_gone': 'the target is gone (dead or no longer there)',
    'no_garrison': '{o} takes no garrison (BuildTypeData::get_garrison_limit is 0): flee to a building that holds '
                   'units (a City Center, a fort, a tower)',
    'no_carry': 'the target cannot carry aircraft (ObjectData::can_carry): transfer to an Airbase or a carrier of '
                'yours',
}


# why a building cannot queue a type now (the read `can`), in the words the order refusals use
WHY = {'avail': 'not available to you yet', 'researched': 'already researched', 'researching': 'being researched',
       'pay': 'too few resources', 'full': "the building's queue is full", 'here': 'not available here now',
       'other': 'cannot be queued now', 'building': 'the building is still being built'}


def queue_why(it):
    """One 'can' job item -> None (can be queued now) or the reason, checked in the order refusals check."""
    if it.get('active') is False:      # a construction site: can_make says no first, whatever else holds
        return WHY['building']
    if it.get('researched'):
        return WHY['researched']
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
    if code in ('pay', 'can_queue') and res:
        detail = queue_detail(res.get('buildings'), res.get('sent'), code, type_name)
        if code == 'can_queue' and detail:      # each building's reason replaces the list of possible ones
            line = 'refused: none of these buildings can queue %s now' % (type_name or '?')
        line += detail
    return line


# can_queue's reason (BuildData::queue_fail) for one building, as the order job reads it (hooks/orders.js orderQueueWhy)
QUEUE_WHY = {1: 'does not make {t} (another building makes it, or it is not available here)',
             2: 'has a full queue (a University: at most 7 Scholars inside and queued)',
             5: 'cannot pay for it'}


def queue_detail(buildings, ids, code, type_name=None):
    """Why each building of a refused train or research cannot queue it: ': #2049 is still being built (...)'.
    buildings: the job's per-building reads in the order of ids ({'building', 'active', 'fail'}). For 'pay' only the
    unfinished ones are named: the resources are short anyway, but a construction site would refuse even when paid.
    '' when there is nothing to add."""
    if not buildings:
        return ''
    ids = list(ids or [])
    t = type_name or 'it'
    parts = []
    for i, b in enumerate(buildings):
        who = '#%s' % ids[i] if i < len(ids) else 'building %d' % (i + 1)
        if not b.get('building'):
            why = 'is not a building' if code == 'can_queue' else None
        elif b.get('active') is False:
            why = 'is still being built (a construction site trains and researches nothing until it is finished)'
        elif code == 'can_queue' and isinstance(b.get('fail'), int):
            why = QUEUE_WHY.get(b['fail'], 'cannot queue it now (reason %d)' % b['fail']).format(t=t)
        else:
            why = None                  # nothing read to say: the generic line stays
        if why:
            parts.append('%s %s' % (who, why))
    if not parts:
        return ''
    return ('; and ' if code == 'pay' else ': ') + '; '.join(parts)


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
    v = str(verb or '').strip().lower().replace('_', '-').replace(' ', '-')
    if v not in SPECS:
        raise ValueError('order verb is one of %s' % ', '.join(VERBS))
    spec = dict(SPECS[v])
    me = int(me)
    q = QUEUE_LAST if args.get('queue') else QUEUE_NEW
    if v in MORE_VERBS:
        return _plan_more(v, spec, me, args, world, q)
    ids, missing = _own_objects(v, spec['acts'], me, args, world)
    target = tile = t = obj = None
    checks = []
    notes = []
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
        # Group::action_swarm_around (action 6, build): units of types other than 0x32 / 0x33 are split off and
        # only moved to the site (a GroupMoveOrder); the game gives the build order to Citizens
        builders = [i for i in ids if (world.object(me, i) or {}).get('type_index') in CITIZENS]
        if not builders:
            raise ValueError('build: none of %s can build: only Citizens build (the game would only move the '
                             'others to the site)' % ' '.join(str(i) for i in ids[:12]))
        if len(builders) < len(ids):
            notes.append('not Citizens, left out (they cannot build): %s' % ' '.join(
                str(i) for i in ids if i not in builders))
            ids = builders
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
        tile = _tile(v, args, world)
        values = list(world_xy(*tile)) + [0, 1 if args.get('queue') else 0]
    elif v == 'eject':
        values = [0, -1, -1, -1]
    jobs = _jobs(v, spec, ids, values, checks, target, tile, t, obj, missing, group=v != 'unqueue')
    if notes:
        jobs[0]['notes'] = notes + list(jobs[0].get('notes') or [])
    return jobs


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


# -- the unit and building commands Wire lacked (docs/research/wire-units.md, "Per command" and "Selection traps") ----
def signed32(x):
    return ((int(x) + 2 ** 31) % 2 ** 32) - 2 ** 31


def angle_units(deg):
    """Degrees -> the game's angle (a full turn = 2**32, as UnitData::angle): 15 -> 0x0AAAAAAA, -45 -> 0xE0000000,
    as Options::exec pushes them for LEFT / RIGHT (0x0071A9CD..0x0071AA99); signed, as the command's int."""
    return signed32(int(float(deg) / 360.0 * 2 ** 32))


def project(x, y, angle, dist):
    """project(Coord, Coord, ulong, int, Coord *, Coord *) 0x0092CF40: x + dist * sin(angle), y - dist * cos(angle)
    (sin_table on the angle, then on the angle + 0x40000000). Live: sin_table's rounding is not modelled."""
    import math
    a = (int(angle) % 2 ** 32) / 2 ** 32 * 2 * math.pi
    return int(x + round(dist * math.sin(a))), int(y - round(dist * math.cos(a)))


def _form(args):
    s = args.get('type') if args.get('type') is not None else args.get('form')
    if s is None:
        raise ValueError('formation needs --type: %s; or next, previous' % ', '.join(FORMS))
    w = str(s).strip().lower().replace('_', '-').replace(' ', '-')
    if re.fullmatch(r'-?\d+', w) and -3 <= int(w) <= 4:
        return int(w)
    if w in FORM_STEPS:
        return FORM_STEPS[w]
    if w in FORMS:
        return FORMS.index(w)
    raise ValueError('no formation %r: %s; or next, previous' % (s, ', '.join(FORMS)))


def _own_any(v, acts, me, args, world):
    """_own_objects for a verb that takes units or buildings ('any'): all of one kind. -> (ids, missing, acts)."""
    if acts == 'any':
        kinds = {'building' if oid >= FIRST_BUILDING_ID else 'unit' for _w, oid in refs(args.get('ids'), me)}
        if len(kinds) > 1:
            raise ValueError('%s: name units or buildings, not both (they are separate commands)' % v)
        acts = kinds.pop() if kinds else 'unit'
    ids, missing = _own_objects(v, acts, me, args, world)
    return ids, missing, acts


def _want(args, verb):
    """on / off for a state verb; toggle (order use, as the click): None, decided from the state read."""
    if args.get('on') and args.get('off'):
        raise ValueError('%s: on or off, not both' % verb)
    if args.get('off'):
        return False
    if args.get('on') or not args.get('toggle'):
        return True
    return None


def _by_state(v, ids, state, want, word):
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


def _object_target(v, args, me, world, own=False, kind=None):
    t = _target(v, args, me, world, own=own)
    if kind is not None and (t[1] >= FIRST_BUILDING_ID) != (kind == 'building'):
        raise ValueError('%s: the target must be a %s (%d:%d is a %s)' % (
            v, kind, t[0], t[1], 'building' if t[1] >= FIRST_BUILDING_ID else 'unit'))
    return t


def _clamp(world, wx, wy):
    w, h = world.map_tiles()
    return (min(max(int(wx), 0), w * PER_TILE - 1), min(max(int(wy), 0), h * PER_TILE - 1))


def _tag(jobs, **kw):
    return [dict(j, **kw) for j in jobs]


def _pairs(first, second):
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
    ids, missing, acts = _own_any(v, acts, me, args, world)
    spec['acts'] = acts
    unit = acts == 'unit'
    if v == 'disband':
        # Options::do_disband -> issue_disband after GroupOut::validate_disband (1 = refused) on the group. all = 1
        # (DISBAND_ALL): Group::action_disband stops after the first member with all = 0, and the ids are named.
        # validate_disband refuses more than one building at a time: each building is its own command
        extra = {'validate': VALIDATE_DISBAND, 'validate_args': [], 'validate_refusal': 'disband_invalid',
                 'read': 'alive' if unit else 'building_queue'}
        if unit:
            return _tag(_jobs(v, spec, ids, [1], [], missing=missing), **extra)
        jobs = []
        for b in ids:
            jobs += _tag(_jobs(v, spec, [b], [1], [], missing=missing if not jobs else ()), independent=True,
                         **extra)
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
        form = _form(args)
        return _tag(_jobs(v, spec, ids, [form, 0, q], [], missing=missing), read='form', want=form)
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
        tile = _tile(v, args, world)
        checks = []
        owner = world.territory(*tile)
        if owner is not None and owner != me:
            checks.append({'check': 'peace', 'other': owner - 1})
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q], checks, tile=tile, missing=missing)
    if v == 'follow':
        # picked_spot 7: the object under the cursor must be ObjectData::is_map_unit; GroupOut::issue_follow(ox, whom, q)
        t = _object_target(v, args, me, world, kind='unit')
        return _jobs(v, spec, ids, [t[1], t[0] - 1, q], [{'check': 'map_unit', 'who': t[0] - 1, 'id': t[1]}],
                     target=t, missing=missing)
    if v == 'explore-to':
        tile = _tile(v, args, world)        # picked_spot 0xB: issue_move_to(x, y, q, 0, 0, EXPLORE_TO, -1, -1, 0)
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, EXPLORE_TO, -1, -1, 0], [], tile=tile,
                     missing=missing)
    if v == 'flee-to':
        # picked_spot 0xC: your building with garrison room; issue_move_to(its position, q, 0, 0, FLEE_TO, -1, -1, 0)
        # then issue_garrison(ox, whom, QUEUE_LAST)
        t = _object_target(v, args, me, world, own=True, kind='building')
        bx, by = world.position(me, t[1])
        move = _jobs(v, spec, ids, [bx, by, q, 0, 0, FLEE_TO, -1, -1, 0],
                     [{'check': 'garrison', 'id': t[1]}], target=t, missing=missing)
        stay = _tag(_jobs(v, GARRISON, ids, [t[1], me - 1, QUEUE_LAST], [], target=t), noread=True)
        return _pairs(move, stay)
    if v in ('air-strike', 'transfer'):
        # issue_flight(group, ox, whom, OrderIndex, shift, ctrl, alt): the strike is the right-click on a target
        # (execute_at_cursor, 0x007C69C7) and needs an enemy you see; the transfer (picked_spot 0x23) an object of
        # yours that ObjectData::can_carry(DOMAIN_AIR). The keys as a plain click: 0, 0, 0 (trap 3)
        if v == 'air-strike':
            t = _target(v, args, me, world)
            _attackable(t, me, world)
            return _jobs(v, spec, ids, [t[1], t[0] - 1, ATTACK, 0, 0, 0], [], target=t, missing=missing)
        t = _object_target(v, args, me, world, own=True)
        return _jobs(v, spec, ids, [t[1], t[0] - 1, MOVE_TO, 0, 0, 0], [{'check': 'carry_air', 'who': me - 1,
                                                                         'id': t[1]}], target=t, missing=missing)
    if v == 'air-patrol':
        tile = _tile(v, args, world)        # picked_spot 0x25: issue_launch_patrol(x, y, q, 0, 0, 0)
        return _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, 0], [], tile=tile, missing=missing)
    if v in ('scramble', 'recall'):
        jobs = _jobs(v, spec, ids, [], [], missing=missing)
        return jobs if unit else _tag(jobs, noread=True)
    if v == 'disembark':
        # picked_spot 0x20: GroupOut::issue_set_transport(1), then issue_move_to(x, y, q, 0, 0, MOVE_TO, -1, -1, e 1)
        tile = _tile(v, args, world)
        on = _tag(_jobs(v, dict(SET_TRANSPORT, acts='unit'), ids, [1], [], tile=tile, missing=missing), noread=True)
        move = _jobs(v, spec, ids, list(world_xy(*tile)) + [q, 0, 0, MOVE_TO, -1, -1, 1], [], tile=tile)
        return _pairs(on, move)
    if v == 'trade':
        # the right-click on a city or Market (execute_at_cursor 0x007CA02D..0x007CA072): the clicked object is the
        # first endpoint, Console::find_second_target another object under the same point (none: -1); the click's
        # check Console::verify_trade first. Live: who2 when no second target is found
        t = _object_target(v, args, me, world, kind='building')
        vals = [t[1], t[0] - 1, -1, -1]
        return _tag(_jobs(v, spec, ids, vals + [q], [], target=t, missing=missing), validate=VERIFY_TRADE,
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
    jobs = _tag(_jobs(v, spec, send, [], [], missing=missing), read='alarm', want=want)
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
    x, y = _clamp(world, *project(pos[0], pos[1], angle, ABOUT_DIST if v == 'about-face' else ADVANCE_DIST))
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
    want = _want(args, v)
    if v == 'transport':
        if not unit:
            raise ValueError('transport: name units')
        if want is None:
            state = {i: world.field(me, i, U_MASKS, '<I') for i in ids}
            want = not all(s is not None and s & CAN_TRANSPORT for s in state.values())
        return _tag(_jobs(v, spec, ids, [1 if want else 0], [], missing=missing), read='transport', want=want)
    if v == 'auto-explore' or unit:
        bit = AUTO_EXPLORE if v == 'auto-explore' else REPEAT_AIR
        state = {i: None if (m := world.field(me, i, U_MASKS, '<I')) is None else bool(m & bit) for i in ids}
        send, want, notes = _by_state(v, ids, state, want, v.replace('-', ' '))
        jobs = _tag(_jobs(v, spec, send, [bit, 1], [], missing=missing),
                    read='auto_explore' if bit == AUTO_EXPLORE else 'repeat_air', want=want)
    else:
        state = {i: None if (m := world.field(me, i, B_MASKS, '<H')) is None else bool(m & REPEAT_BUILD) for i in ids}
        send, want, notes = _by_state(v, ids, state, want, 'repeat')
        jobs = _tag(_jobs(v, dict(BUILDMASK, acts='building'), send, [REPEAT_BUILD, 0], [], missing=missing),
                    read='repeat_base', want=want)
    jobs[0]['notes'] = notes
    return jobs


def _plan_cancel(v, spec, me, args, world):
    """166 QUEUE is a cancel (Options::exec entry 47, 0x0071B71E..0x0071B847): per member, a building unqueues the
    slot (BuildOut::issue_unqueue), a unit with UnitData::num_queued (a carrier's aircraft) unqueues one
    (CommandManager::issue_unqueue(UnitOut const *, int), no group), any other unit stops casting
    (GroupOut::issue_stop_spell). The no-group command is checked by its receiver only for alive + uid, not the
    sender (selection trap 7): only your own units are named here."""
    ids, missing, acts = _own_any(v, 'any', me, args, world)
    if acts == 'building':
        jobs = []
        for b in ids:
            jobs += _tag(plan('unqueue', me, dict(args, ids=str(b)), world), label='cancel', independent=True)
        if missing:
            jobs[0]['missing'] = list(missing)
        return jobs
    queued = {i: world.field(me, i, U_QUEUED, '<h') for i in ids}
    jobs = []
    for i in [i for i in ids if queued.get(i)]:
        jobs += _tag(_jobs(v, dict(UNQUEUE_UNIT, acts='unit'), [], [0], [], obj=i, group=False), read='unit_queue',
                     label='cancel (unqueue)', independent=True)
    rest = [i for i in ids if not queued.get(i)]
    if rest:
        jobs += _tag(_jobs(v, spec, rest, [], []), read='casting', want=False, label='cancel (stop casting)',
                     independent=True)
    jobs[0]['missing'] = list(missing)
    return jobs


def _plan_come_out(v, spec, me, args, world):
    """170 EJECT: one unit out of its building (exec entry 48: ObjectData::get_inside, the outermost container; a
    building -> UnitOut::issue_come_out, the 0x31 command with no group; a ship -> everyone out). The receiver checks
    only alive + uid (selection trap 7), so only your own units, each inside a building of yours."""
    ids, missing = _own_objects(v, 'unit', me, args, world)
    jobs, notes = [], []
    for i in ids:
        c = world.field(me, i, U_INSIDE, '<h')
        if c is None or c < 0:
            notes.append('#%d is not inside anything' % i)
            continue
        cid, cwho, n = c, world.field(me, i, U_INSIDE_WHO, '<b'), 0
        while cid < FIRST_BUILDING_ID and cwho is not None and n < 8:       # a unit inside a ship inside ...
            up = world.field(cwho + 1, cid, U_INSIDE, '<h')
            if up is None or up < 0:
                break
            cwho, cid, n = world.field(cwho + 1, cid, U_INSIDE_WHO, '<b'), up, n + 1
        if cid < FIRST_BUILDING_ID:
            notes.append('#%d is aboard ship %d: order disembark %d X Y lands it' % (i, cid, cid))
            continue
        jobs += _tag(_jobs(v, spec, [], [], [], obj=i, group=False), read='inside', independent=True)
    if not jobs:
        raise ValueError('come-out: %s' % '; '.join(notes))
    jobs[0]['notes'] = notes
    jobs[0]['missing'] = list(missing)
    return jobs


# what op_order reads before and after a job with 'read' (GameWorld.state): (offset, struct format, mask)
STATE_READS = {'alive': (0x08, '<B', 1), 'building_queue': (0x82, '<B', None), 'form': (U_FORM, '<B', None),
               'auto_explore': (U_MASKS, '<I', AUTO_EXPLORE), 'repeat_air': (U_MASKS, '<I', REPEAT_AIR),
               'transport': (U_MASKS, '<I', CAN_TRANSPORT), 'casting': (U_MASKS, '<I', CASTING),
               'repeat_base': (B_MASKS, '<H', REPEAT_BUILD), 'inside': (U_INSIDE, '<h', None),
               'unit_queue': (U_QUEUED, '<h', None), 'alarm': None}
STATE_WORDS = {'auto_explore': 'auto-explore', 'repeat_air': 'repeat', 'repeat_base': 'repeat',
               'transport': 'can board ships (UNIT_CAN_TRANSPORT)', 'casting': 'casting (UNIT_CASTING; Live: the bit)'}


def state_outcome(name, rows, want=None):
    """After the turn: what the engine did, from the reads before and after. rows: [{'id', 'before', 'after'}]
    (after None: the object is gone)."""
    n = len(rows)
    ids = lambda rs: ' '.join(str(r['id']) for r in rs[:12])         # noqa: E731
    if name == 'alive':
        gone = [r for r in rows if r['after'] is None]
        if not gone:
            return ('the engine: nothing: none of the %d was disbanded (the game refused it; its reason is in its '
                    'message log)' % n)
        return 'the engine: %d of %d disbanded (gone: %s)' % (len(gone), n, ids(gone))
    if name == 'building_queue':
        out = []
        for r in rows:
            if r['after'] is None:
                out.append('#%d removed (an unfinished building is cancelled at once)' % r['id'])
            elif r['before'] is not None and r['after'] > r['before']:
                out.append('#%d raze queued (queue %d -> %d)' % (r['id'], r['before'], r['after']))
            else:
                out.append('#%d nothing changed (queue %s)' % (r['id'], r['after']))
        return 'the engine: ' + '; '.join(out)
    if name == 'form':
        names = {}
        for r in rows:
            k = 'gone' if r['after'] is None else (FORMS[r['after']] if 0 <= r['after'] < len(FORMS) else
                                                     'formation %d' % r['after'])
            names[k] = names.get(k, 0) + 1
        moved = [r for r in rows if r['after'] is not None and r['after'] != r['before']]
        line = 'the engine: formation now %s' % ', '.join('%s %d' % kv for kv in sorted(names.items(),
                                                                                         key=lambda kv: -kv[1]))
        return line if moved or want in (None, -1, -3) or any(r['after'] == want for r in rows) else \
            line + ' (nothing changed: the game keeps formations for units on the map only, not for aircraft)'
    if name == 'inside':
        out = [r for r in rows if r['after'] is not None and r['after'] < 0]
        if not out:
            return 'the engine: nothing: still inside (%s)' % ids(rows)
        return 'the engine: %d of %d came out (%s)' % (len(out), n, ids(out))
    if name == 'unit_queue':
        less = [r for r in rows if None not in (r['before'], r['after']) and r['after'] < r['before']]
        if not less:
            return 'the engine: nothing: no queue changed (%s)' % ', '.join(
                '%d: %s' % (r['id'], r['after']) for r in rows[:6])
        return 'the engine: %s' % ', '.join('unit %d queue %d -> %d' % (r['id'], r['before'], r['after'])
                                            for r in less[:6])
    if name == 'alarm':
        done = [r for r in rows if r['after'] is not None and r['after'] == want]
        what = 'alarm raised' if want else 'all clear'
        if not done:
            return 'the engine: nothing: no city changed (%s)' % ids(rows)
        return 'the engine: %s in the cities of %s' % (what, ids(done))
    word = STATE_WORDS.get(name, name)
    have = [r for r in rows if r['after'] is not None and bool(r['after']) == bool(want)]
    if not have:
        return 'the engine: nothing: %s still %s for all %d' % (word, 'off' if want else 'on', n)
    line = 'the engine: %s %s for %d of %d (%s)' % (word, 'on' if want else 'off', len(have), n, ids(have))
    rest = [r for r in rows if r not in have]
    if rest:
        line += '; unchanged: %s' % ids(rest)
    return line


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
             stock_key=STOCK_KEY, fn=dict(FN, at_city_limit=AT_CITY_LIMIT, **FN_MORE), validate_va=job.get('validate'),
             garrison_fns=list(GARRISON_FNS), ai_clear=dict(AI_CLEAR), active_fns=list(ACTIVE_FNS),
             queue_fail_va=QUEUE_FAIL)
    if job.get('validate_args') is not None:            # the check's own arguments (else the command's)
        a['validate_args'] = list(job['validate_args'])
    if job.get('validate_this'):                        # 'console': the check is a Console method (verify_trade)
        a.update(validate_this=job['validate_this'], console_ref=CONSOLE_REF)
    if job.get('validate_refusal'):
        a['validate_refusal'] = job['validate_refusal']
    return a


def sent_line(job, res, type_name=None):
    """What was sent: frame, command, ids."""
    what = {'move': 'move to', 'attack': 'attack', 'build': 'build'}.get(job['verb'], job['verb'].replace('-', ' '))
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


NOT_READ_BACK = ('stance', 'rally', 'eject', 'city_gather', 'endless', 'buy', 'sell',      # no field read here shows
                 'back-to-work', 'clear-rally', 'scramble')                                 # what these did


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
    """plan()'s questions answered from the running game through the daemon's op mixins (pure reads, and the sight and tile jobs)."""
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

    def _ptr(self, who, oid):
        """Player who's (from 1) live object oid: its address, or None (not in use, or another owner's slot)."""
        import struct
        from common import to_live
        from units import OBJECTS_REF
        try:
            objs = struct.unpack('<I', self.g.read(to_live(OBJECTS_REF, self.g.base), 4))[0]
            arr = struct.unpack('<I', self.g.read(objs + 0x14 + 0x1C * (int(who) - 1), 4))[0]
            p = struct.unpack('<I', self.g.read(arr + 4 * int(oid), 4))[0] if arr else 0
            if not p:
                return None
            head = self.g.read(p + 8, 2)
            return p if head[0] & 1 and head[1] == int(who) - 1 else None
        except Exception:
            return None

    def field(self, who, oid, off, fmt):
        """One field of a live object (a pure read), or None."""
        import struct
        p = self._ptr(who, oid)
        if p is None:
            return None
        try:
            return struct.unpack(fmt, self.g.read(p + off, struct.calcsize(fmt)))[0]
        except Exception:
            return None

    def position(self, who, oid):
        """The object's position in world units (+0x10 / +0x14 xor POS_XOR), or None."""
        x, y = self.field(who, oid, 0x10, '<I'), self.field(who, oid, 0x14, '<I')
        return None if x is None or y is None else (x ^ POS_XOR, y ^ POS_XOR)

    def city_alarm(self, city):
        """Your city's alarm (CityData::city_flags & 0x40), as Group::action_alarm reads it; None when unreadable."""
        import struct
        from common import to_live
        try:
            arr = struct.unpack('<I', self.g.read(to_live(CITIES_ARR + 0x1C * (self.me - 1), self.g.base), 4))[0]
            p = struct.unpack('<I', self.g.read(arr + 4 * int(city), 4))[0]
            flags = struct.unpack('<H', self.g.read(p + CITY_FLAGS, 2))[0]
        except Exception:
            return None
        return bool(flags & CITY_ALARM) if flags & 1 else None

    def territory(self, x, y):
        """The territory owner of tile (x, y) (the block's +0x0F, tiles.block_record) as a player from 1, or None."""
        import tiles
        try:
            r = tiles.Reader(self.g.read, self.g.base)
            who = tiles.block_record(r, tiles.world_info(r), int(x) >> 2, int(y) >> 2)['who']
        except Exception:
            return None
        return who + 1 if who >= 0 else None

    def state(self, name, oid):
        """A job's 'read' (STATE_READS) for your object oid: a bool for a mask, the field's value, None when gone."""
        if name == 'alarm':
            city = self.field(self.me, oid, B_CITY, '<h')
            return None if city is None or city < 0 else self.city_alarm(city)
        off, fmt, mask = STATE_READS[name]
        v = self.field(self.me, oid, off, fmt)
        if v is None or mask is None:
            return v
        return bool(v & mask)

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
