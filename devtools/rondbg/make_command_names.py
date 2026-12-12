"""Write command_names.py: the name of every command code CommandPackage::process dispatches.

    python -P -E engine/make_command_names.py --exe <riseofnations.exe> --map <rise_z.map> [--out command_names.py]

CommandPackage::process (0x0094A700, `int __thiscall process(Command *)`) reads the command's first byte, refuses
codes above 0x51 (`cmp eax, 0x51; ja`) and jumps through a table of 0x52 dwords at 0x0094B5F4 (`jmp dword ptr
[eax*4 + 0x94b5f4]`; no index byte table in front of it). Each case calls one handler first, a
`CommandPackage::process_*` (which calls its `Group::action_*`); that handler's rise_z.map name names the code.
A case that calls nothing before it returns (or jumps to the shared default) is named by its address.
Reads the exe and the map only; writes nothing but --out.
"""
import argparse
import re
import struct
import sys
from pathlib import Path

import capstone
import pefile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from addrs import COMMAND_PROCESS  # noqa: E402
from symbols import undecorate  # noqa: E402  (dbghelp NAME_ONLY: Class::method)

TIMESTAMP = 0x6674863F           # the PE TimeDateStamp of the EE build these addresses belong to
PROCESS = COMMAND_PROCESS
DISPATCH = 0x0094A726            # cmp eax, 0x51 / ja default / jmp [eax*4 + table]
TABLE = 0x0094B5F4               # the jump table: one case address per command code
COUNT = 0x52                     # entries in the table: codes 0..0x51
# A function line of rise_z.map: "0001:00549700  <decorated name>  0094a700 f  <object>"; group 1 is the decorated
# name, group 2 the address.
_LINE = re.compile(r'^\s*[0-9a-f]{4}:[0-9a-f]{8}\s+(\S+)\s+([0-9a-f]{8})\s+f\s')

# short words for the timeline, by handler name (process_<x> -> verb); anything else keeps <x>
VERB_BY_HANDLER = {
    'process_move_to': 'move', 'process_attack': 'attack', 'process_siege_attack': 'siege-attack',
    'process_patrol': 'patrol', 'process_guard': 'guard', 'process_halt': 'stop', 'process_stance': 'stance',
    'process_gather': 'gather', 'process_build': 'build', 'process_swarm_around': 'swarm',
    'process_queue_up': 'queue', 'process_unqueue': 'unqueue', 'process_gather_point': 'rally',
    'process_disband': 'delete',                # the selection's "disband" button (IFaceSelected::on_button_clicked)
    'process_spell': 'use',                     # an ability button (Group::action_spell)
    'process_garrison': 'garrison', 'process_eject_all': 'eject', 'process_group': 'group',
}


def load_map(path):
    """The functions of rise_z.map: {address: undecorated Class::method}; the first name at an address wins."""
    funcs = {}
    with open(path, encoding='latin-1') as f:
        for line in f:
            m = _LINE.match(line)
            if m:
                va = int(m.group(2), 16)
                if va and va not in funcs:
                    funcs[va] = undecorate(m.group(1))
    return funcs


def first_call(md, pe, base, va, funcs, limit=40):
    """The target of the first direct call in the case at va. None when a ret or a jmp (the shared default) comes
    first, when that call is indirect, or when none comes within limit instructions. funcs is not used."""
    code = pe.get_data(va - base, limit * 8)        # room for limit instructions of up to 8 bytes
    for ins in md.disasm(code, va):
        if ins.mnemonic == 'call':
            try:
                return int(ins.op_str, 16)
            except ValueError:                      # an indirect call (register or memory operand)
                return None
        if ins.mnemonic in ("ret", "jmp"):
            return None
        limit -= 1
        if limit <= 0:
            return None
    return None


def verb_of(name, code):
    """The short word for a code: code-XX for a case named by an address, VERB_BY_HANDLER's word for a handler
    listed there, else the handler's method name without process_/action_ and with hyphens for underscores."""
    if name.startswith('0x'):
        return 'code-%02x' % code
    member = name.rsplit('::', 1)[-1]
    if member in VERB_BY_HANDLER:
        return VERB_BY_HANDLER[member]
    member = re.sub(r'^(process|action)_', '', member)
    return member.replace('_', '-')


def build(exe, map_path):
    """Read the dispatch from the exe: per code its name and word ({code: text} each) and its case address, and the
    address of the default case. Exits when the exe is not the EE build or the dispatch is not where it should be."""
    pe = pefile.PE(str(exe), fast_load=True)
    if pe.FILE_HEADER.TimeDateStamp != TIMESTAMP:
        raise SystemExit('not the EE build 0x%08X: TimeDateStamp 0x%08X' % (TIMESTAMP, pe.FILE_HEADER.TimeDateStamp))
    base = pe.OPTIONAL_HEADER.ImageBase
    head = pe.get_data(DISPATCH - base, 16)
    # cmp eax, 0x51 (83 F8 51) / ja rel32 (0F 87 ..) / jmp [eax*4 + TABLE] (FF 24 85 <TABLE>)
    if head[:3] != b'\x83\xf8\x51' or head[3:5] != b'\x0f\x87' or head[9:12] != b'\xff\x24\x85' or \
            struct.unpack_from('<I', head, 12)[0] != TABLE:
        raise SystemExit('the dispatch at 0x%08X is not the expected cmp/ja/jmp [table]' % DISPATCH)
    default = DISPATCH + 9 + struct.unpack_from('<i', head, 5)[0]     # the ja's target: its end plus its rel32
    funcs = load_map(map_path)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    raw = pe.get_data(TABLE - base, COUNT * 4)
    names, verbs, targets = {}, {}, {}
    for code in range(COUNT):
        target = struct.unpack_from('<I', raw, code * 4)[0]
        targets[code] = target
        if target == default:
            name = '0x%08X (default: no handler)' % target
        else:
            call = first_call(md, pe, base, target, funcs)
            name = funcs.get(call) if call else None
            if not name:                    # no name in the map: the called address, or the case's own
                name = '0x%08X' % (call or target)
        names[code] = name
        verbs[code] = verb_of(name, code)
    return names, verbs, targets, default


def write(out, names, verbs, targets, default):
    """Write the generated module to out, with CRLF line endings."""
    lines = [
        '"""Command codes of CommandPackage::process, generated by make_command_names.py; do not edit.',
        '',
        'Game: riseofnations.exe, EE build, TimeDateStamp 0x%08X. Jump table 0x%08X, 0x%02X entries (default case'
        % (TIMESTAMP, TABLE, COUNT),
        '0x%08X). NAMES: the handler each case calls first (rise_z.map, Class::name); VERBS: a short word.' % default,
        '"""',
        'TIMESTAMP = 0x%08X' % TIMESTAMP,
        '',
        'NAMES = {']
    for code in range(len(names)):
        lines.append('    0x%02X: %r,  # case 0x%08X' % (code, names[code], targets[code]))
    lines += ['}', '', 'VERBS = {']
    for code in range(len(verbs)):
        lines.append('    0x%02X: %r,' % (code, verbs[code]))
    lines += ['}', '']
    Path(out).write_text('\r\n'.join(lines), encoding='utf-8', newline='')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--exe', required=True)
    parser.add_argument('--map', required=True)
    parser.add_argument('--out', default=str(HERE / 'command_names.py'))
    args = parser.parse_args()
    names, verbs, targets, default = build(args.exe, args.map)
    write(args.out, names, verbs, targets, default)
    named = sum(1 for n in names.values() if not n.startswith('0x'))
    print('%d codes, %d named by a handler, written to %s' % (len(names), named, args.out))


if __name__ == '__main__':
    main()
