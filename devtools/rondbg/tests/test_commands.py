import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import command_names  # noqa: E402
import commands  # noqa: E402

TYPES = {0x32: 'Citizen', 0x3C: 'Hoplite', 0x1A0: 'Town Center', 0x1B0: 'Farm', 0x230: 'Agriculture',
         0x300: 'Fervor'}


def type_name(t):
    return TYPES.get(t, 'type %d' % t)


def group_ev(ids, types, who=0, play=0, repeat=False):
    raw = bytes([0, 0 if repeat else len(ids), who]) + b''.join(struct.pack('<h', i) for i in ([] if repeat else ids))
    ev = {'kind': 'cmd', 'play': play, 'len': len(raw), 'hex': raw.hex(), 'frame': 10}
    if not repeat:
        ev['group'] = {'who': who, 'ids': list(ids), 'types': list(types)}
    return ev


def cmd_ev(raw, play=0):
    return {'kind': 'cmd', 'play': play, 'len': len(raw), 'hex': raw.hex(), 'frame': 11}


def move(x, y, ord_=1, q=2):
    # 0:07 1:x 5:y 9:a 13:b 17:ord 18:q 19:form 20:form_mod 21:e  (0x16 bytes)
    return struct.pack('<Biiii', 0x07, x, y, 0, 0) + struct.pack('<bbbbb', ord_, q, -1, -1, 0)


class CommandNamesTest(unittest.TestCase):
    def test_names_cover_all_codes(self):
        self.assertEqual(len(command_names.NAMES), 0x52)
        self.assertEqual(sorted(command_names.NAMES), list(range(0x52)))
        self.assertTrue(all(isinstance(v, str) and v for v in command_names.NAMES.values()))
        self.assertEqual(sorted(command_names.VERBS), list(range(0x52)))
        self.assertTrue(all(isinstance(v, str) and v for v in command_names.VERBS.values()))
        self.assertEqual(command_names.TIMESTAMP, 0x6674863F)
        # spot checks against the jump table read from the exe
        self.assertEqual(command_names.NAMES[0x00], 'CommandPackage::process_group')
        self.assertEqual(command_names.NAMES[0x07], 'CommandPackage::process_move_to')
        self.assertEqual(command_names.NAMES[0x18], 'CommandPackage::process_queue_up')


class DecoderTest(unittest.TestCase):
    def setUp(self):
        self.d = commands.Decoder()

    def feed(self, ev):
        return self.d.feed(ev, type_name)

    def test_group_then_move(self):
        self.assertIsNone(self.feed(group_ev([5, 6], [0x32, 0x32])))
        line = self.feed(cmd_ev(move(41 * 192 + 96, 77 * 192 + 96)))
        self.assertEqual(line, 'move 2 Citizen to tile 41,77')

    def test_group_text_mixed_and_single(self):
        self.feed(group_ev([1, 2, 3, 4, 5, 6, 7], [0x32] * 5 + [0x3C] * 2))
        self.assertEqual(self.feed(cmd_ev(move(192, 192, ord_=2, q=1))),
                         'attack-move 5 Citizen, 2 Hoplite to tile 1,1 (queued)')
        self.feed(group_ev([2012], [0x1A0]))
        self.assertEqual(self.feed(cmd_ev(bytes([0x0C]))), 'stop Town Center #2012')

    def test_repeat_group_keeps_last(self):
        self.feed(group_ev([5, 6], [0x32, 0x3C]))
        self.assertIsNone(self.feed(group_ev([], [], repeat=True)))
        self.assertEqual(self.feed(cmd_ev(bytes([0x0C]))), 'stop 1 Citizen, 1 Hoplite')
        # another sender's group does not change this sender's
        self.feed(group_ev([9], [0x3C], play=1))
        self.assertEqual(self.feed(cmd_ev(bytes([0x0C]))), 'stop 1 Citizen, 1 Hoplite')

    def test_real_packages_decode(self):
        # a You match, 2026-12-07 (run 003): every command but the camera and speed ones (two of each kept), as the
        # hook sent them; the type names as the game named them in that match
        import json
        names = {50: 'Citizen', 62: 'Armed Merchant', 69: 'Scout', 414: 'Small City', 417: 'Farm', 435: 'Library'}
        path = Path(__file__).resolve().parent / 'fixtures' / 'you-commands-2026-12-07.jsonl'
        evs = [json.loads(ln) for ln in path.read_text(encoding='utf-8').splitlines() if ln.strip()]
        lines = [self.d.feed(ev, lambda t: names.get(t, 'type %d' % t)) for ev in evs]
        got = [ln for ln in lines if ln]
        self.assertIn('move Scout #0 to tile 25,20', got)
        self.assertIn('train 2 Citizen at Small City #2000', got)
        self.assertIn('move Armed Merchant #2 to tile 17,25', got)
        self.assertIn('build 2 Citizen Farm at tile 10,14 (queued)', got)
        undecoded = sorted({int(ln.split()[1], 16) for ln in got if ln.startswith('command 0x')})
        self.assertEqual(undecoded, [0x12, 0x20, 0x21, 0x49, 0x4C])
        codes = [bytes.fromhex(ev['hex'])[0] for ev in evs]
        quiet = sum(1 for c in codes if c in (0x00, 0x48, 0x4F))
        self.assertEqual(len(got), len(evs) - quiet)               # every other command has its line

    def test_camera_is_silent(self):
        cam = bytes.fromhex('4805600f000060060000')            # live bytes, 2026-12-07
        self.assertIsNone(self.feed(cmd_ev(cam)))
        self.assertIsNone(self.feed(cmd_ev(bytes.fromhex('4805700f000060060000'))))

    def test_player_speed_is_silent(self):
        for h in ('4f0800000000000000', '4f0800010000010000'):  # live bytes, 2026-12-07: they flip every 8 frames
            self.assertIsNone(self.feed(cmd_ev(bytes.fromhex(h))))

    def test_the_hook_drops_the_same_codes(self):
        # agent.js never sends them (15 a second on Frida's channel otherwise): its list is this one
        import re
        js = (Path(__file__).resolve().parents[1] / 'agent.js').read_text(encoding='utf-8')
        m = re.search(r'const YOU_SILENT = \[([^\]]*)\]', js)
        self.assertIsNotNone(m)
        self.assertEqual({int(x, 16) for x in m.group(1).split(',')}, commands.SILENT)

    def test_unknown_prints_hex(self):
        self.feed(group_ev([1, 2, 3, 4], [0x32] * 4))
        raw = bytes([0x1B, 2, 0, 0, 0])            # process_alarm: layout not decoded
        line = self.feed(cmd_ev(raw))
        self.assertEqual(line, 'command 0x1B %s (group of 4) bytes 1b 02 00 00 00' % command_names.NAMES[0x1B])
        # a code past the table
        self.assertEqual(self.feed(cmd_ev(bytes([0x60, 1]))), 'command 0x60 (no handler) (group of 4) bytes 60 01')

    def test_train_and_research_lines(self):
        self.feed(group_ev([12], [0x1A0]))
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Bii', 0x18, 0x32, 3))), 'train 3 Citizen at Town Center #12')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Bii', 0x18, 0x230, 1))), 'research Agriculture')

    def test_orders_with_targets(self):
        self.feed(group_ev([5, 6], [0x3C, 0x3C]))
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biiii', 0x04, 77, 1, 0, 2))),
                         'attack 2 Hoplite object 77 of player 2')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biii', 0x1F, 20, 0, 1))),
                         'guard 2 Hoplite object 20 of player 1 (queued)')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biib', 0x0A, 192 * 3, 192 * 4, 2))),
                         'patrol 2 Hoplite to tile 3,4')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biii', 0x14, 2001, 0, 2))),
                         'garrison 2 Hoplite into object 2001 of player 1')
        self.feed(group_ev([5], [0x32]))
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Bii', 0x13, 2003, 2))), 'gather Citizen #5 at object 2003')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biiiiii', 0x19, 192 * 10, 192 * 11, 192 * 10, 192 * 11,
                                                      0x1B0, 2))),
                         'build Citizen #5 Farm at tile 10,11')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biiii', 0x06, 2001, 0, 2, 13))),
                         'repair Citizen #5 object 2001 of player 1')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Bi', 0x15, 0))), 'delete Citizen #5')

    def test_use_ability(self):
        self.feed(group_ev([5], [0x3C]))
        # 0:17 1:id 5:who 9:type 13:x 17:y
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biiiii', 0x17, -1, -1, 0x300, 192 * 7, 192 * 8))),
                         'use Fervor Hoplite #5 at tile 7,8')
        self.assertEqual(self.feed(cmd_ev(struct.pack('<Biiiii', 0x17, 40, 2, 0x300, 0, 0))),
                         'use Fervor Hoplite #5 on object 40 of player 3')

    def test_short_bytes_fall_back_to_hex(self):
        self.feed(group_ev([5], [0x32]))
        line = self.feed(cmd_ev(bytes([0x07, 1, 2])))
        self.assertTrue(line.startswith('command 0x07 CommandPackage::process_move_to'), line)
        self.assertTrue(line.endswith('bytes 07 01 02'), line)


if __name__ == '__main__':
    unittest.main()
