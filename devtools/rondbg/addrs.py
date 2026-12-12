"""Engine addresses and record sizes that more than one engine module reads: one copy each, so a correction or a
game update changes one line. The names in the comments are rise_z.map's (EE build 0x6674863F). A constant that
only one module reads stays in that module."""

# -- globals -------------------------------------------------------------------------------------------------------------
CONSOLE_REF = 0x00C06210        # ?console@MiscAccess@@2AAVConsole@@A: a pointer to the local Console (+0x298 who,
                                # +0x2A0 play, the local seat and selection slot; +0x320 / +0x324 cursor_x / cursor_y)
CONSTANTS_REF = 0x00C061E4      # ?constantsc@GameAccessConst@@2ABVConstants@@B: a pointer to the Constants
GAMEC_REF = 0x00C061E8          # ?gamec@GameAccessConst@@2ABVGame@@B: a pointer to the Game
CITIES_VA = 0x00C09960          # ?cities@@3VCities@@A: + 0x10 + 0x1C * who -> CityData * by city index
OBJECTS_VA = 0x00C0AB70         # ?objects@@3VObjects@@A: ObjectsData +0x1FC find_dist, +0x200 find_who (scratch the
                                # finds write)
LEADER_OBJECTS_VA = OBJECTS_VA + 0x14   # [+ 0x1C * leader] -> the leader's object pointers by id
LEADERS_VA = 0x00E3A390         # ?leaders@@3VLeaders@@A: the Leader records (leaders.list[i])
LEADER_BYTES = 0x6EEC           # one Leader record
LEADER_BLOCK = 0x6EB8           # the record's encoded block (players.html "The encoded block")

# -- functions -----------------------------------------------------------------------------------------------------------
COMMAND_PROCESS = 0x0094A700    # ?process@CommandPackage@@QAEHPAUCommand@@@Z: process(Command *) -> the command's
                                # length; package +4 play
