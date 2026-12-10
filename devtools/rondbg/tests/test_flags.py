"""Nation flags for the Players strip (flags.py): the cells a mod declares, the files the game would read."""
import base64
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flags  # noqa: E402

RED, BLUE, CLEAR = (255, 0, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)


def tga(pixels, w, h, rle=False, top_first=False):
    """pixels: rows top first of (r, g, b, a) -> a 32-bit .tga (bottom row first unless top_first)."""
    rows = pixels if top_first else pixels[::-1]
    flat = [p for row in rows for p in row]
    head = struct.pack('<BBB5xHHHHBB', 0, 0, 10 if rle else 2, 0, 0, w, h, 32, 0x28 if top_first else 0x08)
    if not rle:
        return head + b''.join(bytes((b, g, r, a)) for r, g, b, a in flat)
    body = b''
    for r, g, b, a in flat:                     # one run packet per pixel: enough to exercise the reader
        body += bytes((0x80, b, g, r, a))
    return head + body


def decode_png(url):
    """data URL -> (w, h, RGBA rows top first), for 8-bit RGBA PNGs with filter 0 (what flags.png writes)."""
    data = base64.b64decode(url.split(',', 1)[1])
    w, h = struct.unpack('>II', data[16:24])
    pos, idat = 8, b''
    while pos < len(data):
        n = struct.unpack('>I', data[pos:pos + 4])[0]
        if data[pos + 4:pos + 8] == b'IDAT':
            idat += data[pos + 8:pos + 8 + n]
        pos += 12 + n
    raw = zlib.decompress(idat)
    rows = []
    for y in range(h):
        line = raw[y * (w * 4 + 1) + 1:(y + 1) * (w * 4 + 1)]
        rows.append([tuple(line[x * 4:x * 4 + 4]) for x in range(w)])
    return w, h, rows


SETUPWIN = '''<SETUPWIN>
    <IFACETEXLOAD id="TEX_FLAGS" file=".\\art\\mod\\flags.tga" pixformat="PF_32"/>
    <IFACETEX name="flag_0" texture="TEX_FLAGS" left="0" top="0" width="2" height="2"/>
    <IFACETEX name="flag_24" texture="TEX_FLAGS" left="2" top="0" width="2" height="2"/>
    <IFACETEX name="flag_italy" texture="TEX_FLAGS" left="0" top="2" width="2" height="2"/>
    <IFACETEX name="flag_far" texture="TEX_FLAGS" left="64" top="0" width="2" height="2"/>
    <IFACETEX name="combo_left" texture="TEX_FLAGS" left="0" top="0" width="2" height="2"/>
</SETUPWIN>
'''


def atlas_pixels():
    """4 x 4: flag_0 red (top left), flag_24 blue (top right), flag_italy red over clear (bottom left)."""
    top = [[RED, RED, BLUE, BLUE]] * 2
    bottom = [[RED, RED, CLEAR, CLEAR], [CLEAR, CLEAR, CLEAR, CLEAR]]
    return top + bottom


class FlagsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.game = Path(self.tmp.name)
        (self.game / 'plugins').mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def plugin(self, stem, folder, xml=SETUPWIN, atlas=None):
        (self.game / 'plugins' / (stem + '.ini')).write_text('[Plugin]\r\nName=%s\r\nFolder=%s\r\n' % (stem, folder))
        root = self.game / 'plugins' / folder
        if xml is not None:
            (root / 'Data').mkdir(parents=True)
            (root / 'Data' / 'setupwin.xml').write_text(xml)
        if atlas is not None:
            (root / 'art' / 'mod').mkdir(parents=True)
            (root / 'art' / 'mod' / 'flags.tga').write_bytes(atlas)
        return root

    def test_cells_by_tribe_and_by_name(self):
        self.plugin('My Mod', 'My Mod', atlas=tga(atlas_pixels(), 4, 4))
        r = flags.load(self.game, ['My Mod'])
        self.assertEqual(sorted(r['tribes']), [0, 24])
        self.assertEqual(sorted(r['names']), ['italy'])            # flag_far lies outside the atlas; combo_left is not a flag
        self.assertTrue(r['source'].endswith('setupwin.xml'))
        self.assertEqual(decode_png(r['tribes'][0]), (2, 2, [[RED, RED], [RED, RED]]))
        self.assertEqual(decode_png(r['tribes'][24])[2][0], [BLUE, BLUE])
        self.assertEqual(decode_png(r['names']['italy'])[2], [[RED, RED], [CLEAR, CLEAR]])   # right way up

    def test_run_length_and_top_first_atlases(self):
        for kw in ({'rle': True}, {'top_first': True}, {'rle': True, 'top_first': True}):
            with self.subTest(**kw):
                w, h, rgba = flags.read_tga(self._write(tga(atlas_pixels(), 4, 4, **kw)))
                self.assertEqual((w, h, rgba[:4], rgba[-4:]), (4, 4, bytes(RED), bytes(CLEAR)))

    def _write(self, data):
        p = self.game / 'x.tga'
        p.write_bytes(data)
        return p

    def test_the_lowest_plugin_in_the_load_order_wins(self):
        other = tga([[BLUE] * 4] * 4, 4, 4)
        self.plugin('First', 'First', atlas=tga(atlas_pixels(), 4, 4))
        self.plugin('Second', 'Second', atlas=other)
        (self.game / 'plugins' / 'load-order.txt').write_text('# top loads first\r\nFirst\r\nSecond\r\n')
        r = flags.load(self.game, ['First', 'Second'])
        self.assertIn('Second', r['source'])
        self.assertEqual(decode_png(r['tribes'][0])[2][0], [BLUE, BLUE])
        (self.game / 'plugins' / 'load-order.txt').write_text('Second\r\nFirst\r\n')
        self.assertIn('First', flags.load(self.game, ['First', 'Second'])['source'])

    def test_the_atlas_may_come_from_another_root(self):
        """The setupwin.xml from the plugin, its atlas from the game folder: each file found as the game finds it."""
        self.plugin('My Mod', 'My Mod')
        (self.game / 'art' / 'mod').mkdir(parents=True)
        (self.game / 'art' / 'mod' / 'flags.tga').write_bytes(tga(atlas_pixels(), 4, 4))
        self.assertEqual(sorted(flags.load(self.game, ['My Mod'])['tribes']), [0, 24])

    def test_no_flags_without_the_mod(self):
        self.plugin('My Mod', 'My Mod', atlas=tga(atlas_pixels(), 4, 4))
        r = flags.load(self.game, [])                               # the plugin is not loaded
        self.assertEqual(r, {'tribes': {}, 'names': {}, 'source': None})
        (self.game / 'Data').mkdir()
        (self.game / 'Data' / 'setupwin.xml').write_text('<SETUPWIN/>')
        self.assertIsNone(flags.load(self.game, [])['source'])     # the stock file declares no flags

    def test_a_bad_atlas_gives_no_flags(self):
        self.plugin('My Mod', 'My Mod', atlas=b'\x00\x00\x01' + bytes(15))
        r = flags.load(self.game, ['My Mod'])
        self.assertEqual((r['tribes'], r['names']), ({}, {}))

    def test_paths_never_leave_the_roots(self):
        """An atlas named ..\\..\\flags.tga is not read, even where that file exists (here: the game folder)."""
        self.plugin('My Mod', 'My Mod', xml=SETUPWIN.replace('.\\art\\mod\\flags.tga', '..\\..\\flags.tga'))
        (self.game / 'flags.tga').write_bytes(tga(atlas_pixels(), 4, 4))
        self.assertEqual(flags.load(self.game, ['My Mod'])['tribes'], {})

    def test_cached_keeps_the_answer_until_the_file_changes(self):
        root = self.plugin('My Mod', 'My Mod', atlas=tga(atlas_pixels(), 4, 4))
        a = flags.cached(self.game, ('My Mod',))
        self.assertIs(flags.cached(self.game, ('My Mod',)), a)
        xml = root / 'Data' / 'setupwin.xml'
        xml.write_text(SETUPWIN.replace('flag_24', 'flag_25'))
        import os
        st = xml.stat()
        os.utime(xml, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
        self.assertEqual(sorted(flags.cached(self.game, ('My Mod',))['tribes']), [0, 25])

    def test_norm_name(self):
        self.assertEqual(flags.norm_name('Italy '), 'italy')
        self.assertEqual(flags.norm_name(None), '')


if __name__ == '__main__':
    unittest.main()
