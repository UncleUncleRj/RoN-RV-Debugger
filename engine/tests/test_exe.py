import hashlib
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import common  # noqa: E402

PE = 0x80


def fake_pe(characteristics, checksum):
    b = bytearray(0x200)
    b[0:2] = b'MZ'
    struct.pack_into('<I', b, 0x3C, PE)
    b[PE:PE + 4] = b'PE\0\0'
    struct.pack_into('<H', b, PE + 22, characteristics)
    struct.pack_into('<I', b, PE + 88, checksum)
    for i in range(PE + 100, len(b)):
        b[i] = i & 0xFF
    return bytes(b)


class ExeVariantTest(unittest.TestCase):
    def test_variant_stock_and_4gb(self):
        stock = fake_pe(0x0102, 0)
        with mock.patch.object(common, 'STOCK_SHA256', hashlib.sha256(stock).hexdigest()):
            self.assertEqual(common.exe_variant(stock), 'stock')
            self.assertEqual(common.exe_variant(fake_pe(0x0122, 0x00985604)), 'stock+4gb')
            self.assertEqual(common.exe_variant(fake_pe(0x0122, 0)), 'stock+4gb')
            self.assertIsNone(common.exe_variant(fake_pe(0x0102, 0x00985604)))
            self.assertIsNone(common.exe_variant(b'x' * 0x200))
            self.assertIsNone(common.exe_variant(b''))


if __name__ == '__main__':
    unittest.main()
