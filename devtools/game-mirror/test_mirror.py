"""Tests for mirror.py's handling of the exe header (no game folder needed).

    python -I devtools/game-mirror/test_mirror.py
"""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mirror  # noqa: E402

PE = 0x80


def fake_pe(characteristics=0x0122, checksum=0x00985604):
    """A 0x200-byte PE header stand-in: the LAA bit (0x20) set and a CheckSum, as the install's exe."""
    b = bytearray(0x200)
    b[0:2] = b"MZ"
    struct.pack_into("<I", b, 0x3C, PE)
    b[PE:PE + 4] = b"PE\0\0"
    struct.pack_into("<H", b, PE + 22, characteristics)
    struct.pack_into("<I", b, PE + 88, checksum)
    for i in range(PE + 100, len(b)):
        b[i] = i & 0xFF
    return b


class NormalizeExe(unittest.TestCase):
    def test_normalize_clears_flag_and_checksum(self):
        before = fake_pe()
        out = mirror.normalize_exe(bytearray(before))
        self.assertEqual(struct.unpack_from("<H", out, PE + 22)[0], 0x0102)
        self.assertEqual(struct.unpack_from("<I", out, PE + 88)[0], 0)
        changed = [i for i in range(len(before)) if before[i] != out[i]]
        self.assertTrue(changed)
        self.assertTrue(all(PE + 22 <= i < PE + 24 or PE + 88 <= i < PE + 92 for i in changed), changed)

    def test_set_laa_sets_only_the_flag(self):
        before = fake_pe(characteristics=0x0102, checksum=0)
        out = mirror.set_laa(bytearray(before))
        self.assertEqual(struct.unpack_from("<H", out, PE + 22)[0], 0x0122)
        self.assertEqual(struct.unpack_from("<I", out, PE + 88)[0], 0)
        changed = [i for i in range(len(before)) if before[i] != out[i]]
        self.assertEqual(changed, [PE + 22])


if __name__ == "__main__":
    unittest.main()
