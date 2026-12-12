"""The order tool's engine facts: addresses, offsets, enums, command layouts, state reads, the job's arguments.

Part of the order tool (orders.py plans with these tables). The addresses are stock VAs with their names from
rise_z.map; most field offsets and enums are rise.pdb members (each comment names its source); each verb's command
layout (SPECS, USE_SPECS: the issue_* function, its command byte and length) was read from the machine code
(docs/research/orders.md "Per verb", docs/research/wire-units.md "Per command", docs/research/buttons.md).
job_args() packs a job with the addresses the agent's 'order' job (hooks/orders.js) calls and reads.
"""
from units import ACTIVE_FN, FIRST_BUILDING_ID, POS_XOR

# -- engine addresses (stock VAs; rise_z.map names) --------------------------------------------------------------------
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
JOB = 'order'                       # the agent's job that sends one command (hooks/orders.js)
JOB_MS = 5000                       # its deadline in ms
RETRY_S = 3.0                       # a package with no room is retried on the next passes for this long

# -- command limits, OrderIndex, type ranges, stances ------------------------------------------------------------------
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

# -- the commands ------------------------------------------------------------------------------------------------------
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
VALIDATE_DISBAND = 0x0070A4A0       # GroupOut::validate_disband (ECX = group, no args), 1 = refused:
                                    # Options::do_disband
VERIFY_TRADE = 0x007C4FA0           # Console::verify_trade(ox1, who1, ox2, who2) (ECX = console), != 0 = refused
CONSOLE_REF = 0x00C06210            # MiscAccess::console
GAMEC_REF = 0x00C061E8              # GameAccessConst::gamec -> the Game; +0x20 = GameInfo::flags (Game +0xC info,
                                    # +0x14)
LEADERSC_REF = 0x00C061E0           # GameAccessConst::leadersc -> leaders; +0 LeaderData::leader_flags
# selection trap 1: Options::exec (0x00718919..0x0071895C) and Console::execute_at_cursor (+0xF5) first send
# issue_unitmask(UNIT_AI_CONTROL, 1) on a unit selection when GameInfo::flags & 0x10 and the owner's leader_flags & 8
# (Group::action_unitmask only ever clears that bit); the order job does the same for every unit group
AI_CLEAR = {'gamec_ref': GAMEC_REF, 'flags_off': 0x20, 'flags_bit': 0x10, 'leadersc_ref': LEADERSC_REF,
            'leader_bit': 0x8, 'fn': 0x00941F30, 'mask': 0x40000, 'len': 0x09}
FN_MORE = {'is_peace': 0x006E1200,  # LeaderData::is_peace(other) (ECX = your leader): picked_spot 0x22, attack ground
           'is_map_unit': 0x0046FFA0,   # ObjectData::is_map_unit (ECX = object): picked_spot 7, follow
           'can_carry': 0x00646C40}     # ObjectData::can_carry(DomainIndex) (ECX = object), 2 = air: picked_spot 0x23
GARRISON_FNS = (0x0063ED40,)        # WallData::get_garrison_limit: vtable +0x178 of every building class
                                    # (picked_spot 0xC)

# -- object and city fields, enums, the Citizen types and the click steps (rise.pdb and the game's code) ---------------
U_ANGLE = 0x50                      # UnitData::angle (ulong; a full turn = 2**32)
U_MASKS = 0x68                      # UnitData::unit_masks
U_INSIDE, U_INSIDE_WHO = 0x82, 0xB4     # UnitData::inside_up (the container's id, -1 none) and the container's leader
U_QUEUED = 0xA0                     # UnitData::num_queued (a carrier's aircraft queue: Unit::action_unqueue)
U_FORM = 0xAA                       # UnitData::form (FormIndex)
B_MASKS = 0x60                      # WallData::build_masks
B_CITY = 0x72                       # BuildData::city: the building's city index (short; Options::exec's rename case
                                    # reads it)
CITIES_ARR = 0x00C09970             # cities + 0x10: [+ 0x1C * leader] -> CityData * by city index (Group::action_alarm)
CITY_FLAGS, CITY_ALARM = 0x04, 0x40     # CityData::city_flags: bit 0 alive, 0x40 the alarm is raised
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


# -- the reads before and after, and the job's arguments ---------------------------------------------------------------
# what op_order reads before and after a job with 'read' (GameWorld.state): (offset, struct format, mask)
STATE_READS = {'alive': (0x08, '<B', 1), 'building_queue': (0x82, '<B', None), 'form': (U_FORM, '<B', None),
               'auto_explore': (U_MASKS, '<I', AUTO_EXPLORE), 'repeat_air': (U_MASKS, '<I', REPEAT_AIR),
               'transport': (U_MASKS, '<I', CAN_TRANSPORT), 'casting': (U_MASKS, '<I', CASTING),
               'repeat_base': (B_MASKS, '<H', REPEAT_BUILD), 'inside': (U_INSIDE, '<h', None),
               'unit_queue': (U_QUEUED, '<h', None), 'alarm': None}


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
