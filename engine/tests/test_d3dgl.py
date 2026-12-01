import sys
import unittest
from pathlib import Path

import pefile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
from common import D3DGL_DLL, D3DGL_IMAGE, D3DGL_ORIGINAL, bytes_match  # noqa: E402
from game import d3dgl_cfg, d3dgl_offsets  # noqa: E402


class D3dglTest(unittest.TestCase):
    def test_offsets(self):
        o = d3dgl_offsets()
        self.assertEqual(o['is_active'], 0xFB36C)
        self.assertEqual(o['dont_minimize_on_tab'], 0xF50E4)
        self.assertEqual(o['on_activate'], 0x12650)
        self.assertEqual(o['is_window_active'], 0xC530)
        self.assertEqual(o['flip'], 0x23290)

    def test_original_bytes(self):
        pe = pefile.PE(str(D3DGL_DLL), fast_load=True)
        o = d3dgl_offsets()
        for key, (at, pat) in D3DGL_ORIGINAL.items():
            data = pe.get_data(o[key] + at, 8)
            self.assertTrue(bytes_match(data, pat), '%s: %s' % (key, data.hex()))
        # the reader really reads the flag: mov eax, [D3DGL_IMAGE + is_active]
        data = pe.get_data(o['is_window_active'] + 1, 4)
        self.assertEqual(int.from_bytes(data, 'little'), D3DGL_IMAGE + o['is_active'])
        # flip opens with cmp dword [is_active], 0 (83 3D <addr> 00) right before the je
        data = pe.get_data(o['flip'], 7)
        self.assertEqual(data[:2], b'\x83\x3d')
        self.assertEqual(int.from_bytes(data[2:6], 'little'), D3DGL_IMAGE + o['is_active'])

    def test_cfg_shape(self):
        c = d3dgl_cfg()
        self.assertIn('off', c)
        self.assertEqual(c['orig']['flip'], [7, '7418'])

    def test_bytes_match(self):
        self.assertTrue(bytes_match(b'\xa1\x01\x02\x03\x04\xc3', 'a1????????c3'))
        self.assertFalse(bytes_match(b'\xa1\x01\x02\x03\x04\xc2', 'a1????????c3'))
        self.assertFalse(bytes_match(b'\xa1', 'a1c3'))


if __name__ == '__main__':
    unittest.main()
