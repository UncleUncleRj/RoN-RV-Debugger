"""The picture: a generated test card, encoded as a DC-only baseline JPEG, and one-colour PNGs that stand in
for the engine's flags."""
import base64
import struct
import threading

# ---- the picture: a test card as DC-only baseline JPEG -------------------------------------------------
GLYPHS = {
    'A': '.###.|#...#|#...#|#####|#...#|#...#|#...#', 'B': '####.|#...#|#...#|####.|#...#|#...#|####.',
    'C': '.###.|#...#|#....|#....|#....|#...#|.###.', 'D': '####.|#...#|#...#|#...#|#...#|#...#|####.',
    'E': '#####|#....|#....|####.|#....|#....|#####', 'F': '#####|#....|#....|####.|#....|#....|#....',
    'G': '.###.|#...#|#....|#.###|#...#|#...#|.###.', 'K': '#...#|#..#.|#.#..|##...|#.#..|#..#.|#...#',
    'M': '#...#|##.##|#.#.#|#.#.#|#...#|#...#|#...#', 'N': '#...#|##..#|#.#.#|#..##|#...#|#...#|#...#',
    'O': '.###.|#...#|#...#|#...#|#...#|#...#|.###.', 'R': '####.|#...#|#...#|####.|#.#..|#..#.|#...#',
    'S': '.####|#....|#....|.###.|....#|....#|####.', 'T': '#####|..#..|..#..|..#..|..#..|..#..|..#..',
    'U': '#...#|#...#|#...#|#...#|#...#|#...#|.###.', 'V': '#...#|#...#|#...#|#...#|#...#|.#.#.|..#..',
    '-': '.....|.....|.....|#####|.....|.....|.....', ' ': '.....|.....|.....|.....|.....|.....|.....',
    '0': '.###.|#...#|#..##|#.#.#|##..#|#...#|.###.', '1': '..#..|.##..|..#..|..#..|..#..|..#..|.###.',
    '2': '.###.|#...#|....#|...#.|..#..|.#...|#####', '3': '####.|....#|....#|.###.|....#|....#|####.',
    '4': '...#.|..##.|.#.#.|#..#.|#####|...#.|...#.', '5': '#####|#....|####.|....#|....#|#...#|.###.',
    '6': '.###.|#....|#....|####.|#...#|#...#|.###.', '7': '#####|....#|...#.|..#..|.#...|.#...|.#...',
    '8': '.###.|#...#|#...#|.###.|#...#|#...#|.###.', '9': '.###.|#...#|#...#|.####|....#|....#|.###.',
}
COLS, ROWS = 160, 90                     # 8x8 blocks: a 1280 x 720 picture


def card_grid(i):
    """The test card at block resolution: one (r, g, b) per 8x8 block; i moves the marker and the counter."""
    bg, line = (34, 52, 42), (46, 68, 54)
    g = [[line if (x % 10 == 0 or y % 10 == 0) else bg for x in range(COLS)] for y in range(ROWS)]

    def rect(x0, y0, w, h, c):
        for y in range(max(0, y0), min(ROWS, y0 + h)):
            for x in range(max(0, x0), min(COLS, x0 + w)):
                g[y][x] = c

    def text(s, y, c):
        x = (COLS - (len(s) * 6 - 1)) // 2
        for ch in s:
            for r, row in enumerate(GLYPHS[ch].split('|')):
                for k, on in enumerate(row):
                    if on == '#':
                        g[y + r][x + k] = c
            x += 6

    bars = ((191, 191, 191), (191, 191, 0), (0, 191, 191), (0, 191, 0), (191, 0, 191), (191, 0, 0), (0, 0, 191))
    for n, c in enumerate(bars):
        rect(10 + n * 20, 4, 20, 12, c)
    text('RON-RV-DEBUGGER', 24, (236, 227, 210))
    text('TEST CARD', 34, (185, 173, 151))
    text('FRAME %04d' % i, 48, (111, 179, 165))
    rect(10 + (i * 5) % 134, 62, 6, 6, (227, 179, 90))
    for n in range(16):
        v = n * 17
        rect(16 + n * 8, 76, 8, 6, (v, v, v))
    for (x, y) in ((1, 1), (COLS - 5, 1), (1, ROWS - 5), (COLS - 5, ROWS - 5)):
        rect(x, y, 4, 1, (255, 255, 255))
        rect(x + (3 if x > COLS // 2 else 0), y, 1, 4, (255, 255, 255))
    return g


def dc_jpeg(grid):
    """A baseline JPEG of flat 8x8 blocks: 4:4:4, a quantiser of 8 (the DC is the level-shifted sample) and
    our own Huffman tables (DC categories as 4-bit codes; AC holds only end-of-block, the 1-bit code 0)."""
    rows, cols = len(grid), len(grid[0])
    out = bytearray(b'\xff\xd8')
    out += b'\xff\xe0' + struct.pack('>H5sBBBHHBB', 16, b'JFIF\0', 1, 1, 0, 1, 1, 0, 0)
    out += b'\xff\xdb' + struct.pack('>HB', 67, 0) + bytes([8] * 64)
    out += b'\xff\xc0' + struct.pack('>HBHHB', 17, 8, rows * 8, cols * 8, 3) + bytes([1, 0x11, 0, 2, 0x11, 0,
                                                                                    3, 0x11, 0])
    out += b'\xff\xc4' + struct.pack('>HB', 31, 0x00) + bytes([0, 0, 0, 12] + [0] * 12) + bytes(range(12))
    out += b'\xff\xc4' + struct.pack('>HB', 20, 0x10) + bytes([1] + [0] * 15) + bytes([0])
    out += b'\xff\xda' + struct.pack('>HB', 12, 3) + bytes([1, 0, 2, 0, 3, 0]) + bytes([0, 63, 0])
    data = bytearray()
    acc = nbits = 0
    pred = [0, 0, 0]
    ycc_cache = {}
    for row in grid:
        for rgb in row:
            ycc = ycc_cache.get(rgb)
            if ycc is None:
                r, gg, b = rgb
                ycc = tuple(min(255, max(0, int(round(v)))) for v in (
                    0.299 * r + 0.587 * gg + 0.114 * b,
                    128 - 0.168736 * r - 0.331264 * gg + 0.5 * b,
                    128 + 0.5 * r - 0.418688 * gg - 0.081312 * b))
                ycc_cache[rgb] = ycc
            for c in range(3):
                dc = ycc[c] - 128
                diff = dc - pred[c]
                pred[c] = dc
                cat = abs(diff).bit_length()
                extra = diff if diff >= 0 else diff + (1 << cat) - 1
                # 4-bit category code, the extra bits, then the 1-bit end of block (0)
                acc = (acc << (5 + cat)) | (cat << (cat + 1)) | (extra << 1)
                nbits += 5 + cat
                while nbits >= 8:
                    nbits -= 8
                    byte = (acc >> nbits) & 0xFF
                    data.append(byte)
                    if byte == 0xFF:
                        data.append(0)
                acc &= (1 << nbits) - 1
    if nbits:
        pad = 8 - nbits
        byte = ((acc << pad) | ((1 << pad) - 1)) & 0xFF
        data.append(byte)
        if byte == 0xFF:
            data.append(0)
    return bytes(out + data + b'\xff\xd9')


_FRAMES = {}
_FRAMES_LOCK = threading.Lock()


def card_frame(i):
    i %= 24
    with _FRAMES_LOCK:
        if i not in _FRAMES:
            _FRAMES[i] = dc_jpeg(card_grid(i))
        return _FRAMES[i]


def flag_png(rgb):
    """A 4 x 4 PNG of one colour as a data URL: a stand-in for a flag cell of the engine's /api/flags."""
    import base64
    import struct
    import zlib

    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF)
    rows = b''.join(b'\x00' + bytes(rgb + (255,)) * 4 for _ in range(4))
    data = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 4, 4, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))
    return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
