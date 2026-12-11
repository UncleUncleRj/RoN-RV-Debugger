"""Fake RoN-RV-Debugger host and engine, for building and checking the window's UI without the game.

It stands in for the C# host (contract C7: the /host/* routes and their guard; C8: the /host/term WebSocket)
and for the engine behind the host's proxy (/api/*, /stream.mjpg, /audio.pcm and /events, in the shapes
rondbg's viewer serves them, plus the C4 talk-state and agent events).

Every load of / or /index.html starts a fresh canned world. ?scenario= on the page's URL picks it:
first-run, setup-problems, ready, playing, online, agent-waiting, engine-failed, theater, first-agent,
first-guide, you-playing (the person plays a battle in the game's own window: the You card) or after-battle (an
automation match ended and the game quit: the after-battle report) (default ready);
?mode=window|browser sets the page's rvdbg-mode (default window). A cookie carries the world to the page's
later requests, so pages loaded one after another never share state.

    python -P -E tests\\ui\\fake_backend.py --port 5290 [--ui DIR]

Standard library only. The picture is a generated test card (a DC-only baseline JPEG: every 8x8 block is
one flat colour, so no DCT is needed), the sound is silence, and the terminal shows a fake Claude Code
banner and echoes what is typed. GET /__fake/calls lists the POST and PUT requests the page has sent.
"""
import argparse
import base64
import hashlib
import json
import queue
import re
import secrets
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
UI_DIR = HERE.parent.parent / 'ui'
TOKEN = secrets.token_hex(16)            # the host's per-start cookie value (C7)
STOP = threading.Event()
SCENARIOS = ('first-run', 'setup-problems', 'ready', 'playing', 'online', 'agent-waiting', 'engine-failed',
             'theater', 'first-agent', 'first-guide', 'you-playing', 'after-battle')
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; media-src 'self'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
         '.svg': 'image/svg+xml', '.ttf': 'font/ttf', '.woff2': 'font/woff2', '.png': 'image/png',
         '.ico': 'image/x-icon', '.json': 'application/json', '.txt': 'text/plain; charset=utf-8',
         '': 'text/plain; charset=utf-8'}
FPS = 15

USER = 'C:\\Users\\tester'
GAME_DIR = 'C:\\Program Files (x86)\\Steam\\steamapps\\common\\Rise of Nations'
WORKSPACE = USER + '\\Documents\\RoN-RV-Debugger'
CLAUDE = {'path': USER + '\\.local\\bin\\claude.exe', 'version': '2.1.333', 'foundBy': 'local-bin'}
PICKED_GAME = 'D:\\Spiele\\Rise of Nations'           # what the folder window "chooses" (POST /host/pick-folder)
PICKED_WORKSPACE = 'D:\\Agent\\RoN-RV-Debugger'
RUNS = USER + '\\AppData\\Local\\RoN-RV-Debugger\\runs'
GOODBYE = ('RoN: Revived Debugger - Sorry! I had to force exit the game. This could be to change a setting, to fix '
           'a bug, or some other reason. A human likely chose to do this. Take care!')     # devtools/rondbg/revived.py
MARK_KEY = 'Ctrl+Shift+F9'
SEVERE_KEY = 'Ctrl+Shift+F10'
PLAY_LOCK_REASON = 'Play-by-LMH until a battle starts (a Main Menu start)'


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


PLAY_NAMES = {'wire': 'Play-by-Wire', 'hybrid': 'Hybrid', 'lmh': 'Play-by-LMH'}   # rules.PLAY_MODES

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


# ---- canned data ----------------------------------------------------------------------------------
NATIONS = ['Random', 'Americans', 'Aztecs', 'Bantu', 'British', 'Chinese', 'Dutch', 'Egyptians', 'French',
           'Germans', 'Greeks', 'Incas', 'Indians', 'Iroquois', 'Japanese', 'Koreans', 'Lakota', 'Maya',
           'Mongols', 'Nubians', 'Persians', 'Romans', 'Russians', 'Spanish', 'Turks']
RULES = (
    ('gamestyles', 'Teams & allies', 'game'), ('mapstyles', 'Map', 'game'), ('mapsizes', 'Map size', 'game'),
    ('gamerules', 'Game rules', 'game'), ('difficulties', 'Difficulty', 'game'),
    ('gamespeeds', 'Game speed', 'game'), ('startingresources', 'Starting resources', 'rules'),
    ('startingtowns', 'Starting town', 'rules'), ('startingtechs', 'Starting age', 'rules'),
    ('endingtechs', 'Ending age', 'rules'), ('rushrules', 'Peace rules', 'rules'),
    ('poplimits', 'Population limit', 'rules'), ('techcosts', 'Technology costs', 'rules'),
    ('revealmaps', 'Map reveal', 'rules'), ('cannontimes', 'Cannon times', 'rules'),
    ('eliminations', 'Elimination', 'victory'), ('victories', 'Victory', 'victory'),
    ('wonderwins', 'Wonder victory', 'victory'), ('scores', 'Score victory', 'victory'),
    ('popwins', 'Territory victory', 'victory'), ('timelimits', 'Time limit', 'victory'),
    ('chairs', 'Musical chairs', 'victory'), ('econwins', 'Economic victory', 'victory'),
    ('defenderresources', "Defender's resources", 'uneven'), ('defendertechs', "Defender's age", 'uneven'),
)
LISTS = {
    'gamestyles': 'Diplomacy,Survival of the Fittest,Assassin!,Barbarians at the Gates!,Teams of 2,Teams of 3,'
                  'Teams of 4,Team Diplomacy,Custom Diplomacy,Custom Teams',
    'mapstyles': '#ICON84Random,#ICON85Random Land Map,#ICON86Random Sea Map,#ICON90Old World,'
                 '#ICON91Great Sahara,#ICON93Himalayas,#ICON96Mediterranean,#ICON98Great Lakes,'
                 '#ICON100New World',
    'mapsizes': 'Tiny,Arena,Small (2/3-player),Standard (4-player),Large (5/6-player),Huge (7/8-player)',
    'gamespeeds': 'Very Slow,Slow,Normal,Fast',
    'gamerules': 'Standard,Custom,No Rush,Sudden Death,Deathmatch,Nomad,Fast Game',
    'difficulties': 'Easiest,Easy,Moderate,Tough,Tougher,Toughest',
    'startingtowns': 'Nomad,City Center Only,Small Town,Large Town',
    'startingresources': 'Low,Standard,x2,x3,x5,Infinite,Random',
    'defenderresources': 'Same Resources,Double Resources,Triple Resources',
    'techcosts': 'Cheap,Normal,Expensive',
    'revealmaps': 'No Ally LOS,Normal,Explored,All Visible',
    'poplimits': '50,100,150,200,300',
    'rushrules': 'Standard,Peace until Classical Age,Peace for first 10 minutes,Non Violent',
    'cannontimes': 'None,1 Cannon Time,2 Cannon Times',
    'startingtechs': 'Ancient Age,Classical Age,Medieval Age,Gunpowder Age,Information Age',
    'defendertechs': 'Same Age,+1 Age,+2 Age',
    'endingtechs': 'Classical Age,Medieval Age,Gunpowder Age,Information Age',
    'eliminations': 'Conquest,Capital,Sudden Death',
    'victories': 'Standard,Conquest,Score,Time Limit,Wonder,Territory',
    'wonderwins': '4 Wonder Points,8 Wonder Points,No Wonder Victory',
    'scores': '1000,5000,10000',
    'popwins': '50% of World Territory,70% of World Territory,No Territory Victory',
    'timelimits': '30 Minutes,60 Minutes,2 Hours',
    'chairs': '5  Minutes,10 Minutes',
    'econwins': '+300 Average Income,+600 Average Income',
    'PLAYER#_HANDICAP': 'Standard,Skill +1,Skill +2,Skill +3',
}
STANDARD_FIXED = ['startingresources', 'defenderresources', 'techcosts', 'revealmaps', 'poplimits', 'rushrules',
                  'startingtechs', 'defendertechs', 'endingtechs', 'eliminations', 'victories', 'wonderwins',
                  'scores', 'popwins', 'timelimits', 'chairs', 'econwins']


# battle.TEAM_KIND, by the place in the gamestyles list
TEAM_KIND = ('none', 'none', 'none', 'fixed', 'pick', 'pick', 'pick', 'pick+none', 'none', 'none', 'pick',
             'pick+none', 'pick+none')


def team_style(lists, style):
    names = lists['gamestyles']
    kind = TEAM_KIND[names.index(style)] if style in names and names.index(style) < len(TEAM_KIND) else 'none'
    if kind == 'fixed':
        return {'kind': 'fixed', 'fixed': {'agent': '1', 'computers': '2'}}
    if kind.startswith('pick'):
        return {'kind': 'pick', 'choices': ['Random', '1', '2', '3', '4'] + (['None'] if kind == 'pick+none' else [])}
    return {'kind': 'none'}


def battle_options():
    lists = {k: v.split(',') for k, v in LISTS.items()}
    defaults = {k: v[0] for k, v in lists.items() if k != 'PLAYER#_HANDICAP'}
    defaults.update({'gamestyles': 'Survival of the Fittest', 'mapstyles': '#ICON85Random Land Map',
                     'mapsizes': 'Small (2/3-player)', 'gamespeeds': 'Normal', 'difficulties': 'Moderate',
                     'startingtowns': 'Small Town', 'startingresources': 'Standard', 'techcosts': 'Normal',
                     'revealmaps': 'Normal', 'poplimits': '200'})
    return {'lists': lists, 'defaults': defaults,
            'players': [{'tribe': 'Americans', 'who': 0, 'handicap': 'Standard', 'team': 'Random',
                         'name': 'Agent Smith'},
                        {'tribe': 'Random', 'who': 1, 'handicap': 'Standard', 'team': 'Random', 'name': None}],
            'nations': NATIONS, 'rules': [{'key': k, 'label': l, 'group': g} for k, l, g in RULES],
            'standard_fixed': STANDARD_FIXED, 'colours': 8, 'max_players': 8, 'agent_name': 'Agent Smith',
            'team_styles': {s: team_style(lists, s) for s in lists['gamestyles']}}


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


# the engine's tribe indexes (rules.xml order) of the nations the fake players use
TRIBES = {'Americans': 1, 'French': 13, 'Egyptians': 11, 'Mongols': 21, 'British': 5, 'Germans': 14}
COLOURS = ['#ff0000', '#0000ff', '#ff00ff', '#00ff00', '#ffff00', '#00ffff', '#ffffff', '#ff6900']


def full_player(n, name, nation, you=False, human=False, age='Classical', age_index=1, score=1240, mult=1.0,
                defeated=False, techs=(2, 1, 2, 1), slot=None, team=None):
    """n: the game's player number (the colour); slot: the lobby row (default n); team: 1-4, 0 none (default)."""
    t = {'food': 1234, 'timber': 456, 'wealth': 789, 'knowledge': 120, 'metal': 64, 'oil': 0}
    r = {'food': 24, 'timber': 18, 'wealth': 6, 'knowledge': 3, 'metal': -2, 'oil': 0}
    return {'player': n, 'leader': n - 1, 'slot': slot or n, 'team': team if team is not None else 0,
            'colour': COLOURS[(n - 1) % 8], 'tribe': TRIBES.get(nation),
            'name': name, 'nation': nation, 'you': you, 'human': human, 'age': age,
            'age_index': age_index, 'score': score, 'defeated': defeated, 'shared': False,
            'treasury': {k: int(v * mult) for k, v in t.items()}, 'rate': {k: int(v * mult) for k, v in r.items()},
            'cities': 2 if not defeated else 0, 'military': int(9 * mult),
            'techs': dict(zip(('military', 'civic', 'commerce', 'science'), techs))}


def after_report():
    """An after-battle report (devtools/rondbg/aftermatch.py Collector.report): 4 players in 2 teams, Musical Chairs
    every 5 minutes; Bismarck out at the 5:00 check, the agent at 15:00."""
    def climb(base, rate, wobble, until=13500):
        pts, v = [], base
        for i, f in enumerate(range(0, until + 1, 150)):
            v += rate + (wobble if i % 7 in (2, 3) else -wobble // 2)
            pts.append([f, max(0, int(v))])
        return pts
    rows = [
        ('Agent Smith', 'Indians', 1, 1, True, climb(80, 14, 9), 13500, 'Medieval', 1, 14),
        ('Qin Shi Huang', 'Chinese', 2, 1, False, climb(90, 17, 12), None, 'Gunpowder', 3, 22),
        ('Napoleon', 'French', 3, 2, False, climb(70, 19, 6), None, 'Gunpowder', 2, 31),
        ('Bismarck', 'Germans', 4, 2, False, climb(60, 6, 4, 4500), 4500, 'Classical', 0, 0)]
    players = []
    for name, nation, n, team, you, pts, out, age, cities, army in rows:
        players.append({'player': n, 'name': name, 'nation': nation, 'team': team, 'colour': COLOURS[(n - 1) % 8],
                        'age': age, 'cities': cities, 'military': army, 'pop': army + 20, 'human': False, 'you': you,
                        'team_score': None, 'score': pts[-1][1], 'peak': max(v for _, v in pts), 'out': out,
                        'scores': pts})
    moments = [(0, 'contact', 'First sight of Napoleon (French)'), (2310, 'age', 'You reached the Classical Age'),
               (3600, 'attack', 'First attack on you: Napoleon\'s Hoplites near Delhi'),
               (4500, 'out', 'Bismarck (Germans) is out: the lowest score at the 5:00 chair'),
               (6120, 'city', 'You founded Agra'), (8610, 'age', 'Napoleon reached the Gunpowder Age'),
               (9000, 'out', 'Bismarck has no score left to check'),
               (11400, 'loss', 'You lost a Barracks at Agra'), (13500, 'out', 'You are out: the lowest score at the '
                                                                          '15:00 chair')]
    return {'run': RUNS + '\\2026-12-10-004', 'match': 1, 'player': 'agent', 'automation': True, 'start': 0,
            'end': 13500, 'length': '15:00', 'how': 'defeated', 'result': 'defeat',
            'reason': 'Eliminated by Musical Chairs at the 15:00 chair: every 5 minutes the player with the lowest '
                      'score is out. Your score was 2,154, the next lowest 2,610 (Qin Shi Huang).',
            'setup': 'Random Quick Match: 4 players, 2 v 2, you with 1 ally; Random Land Map, Small; Musical Chairs '
                     '(5 Minutes), Sudden Death; Normal speed',
            'rules': [{'key': 'mapstyles', 'label': 'Map', 'value': 'Random Land Map'},
                      {'key': 'mapsizes', 'label': 'Map size', 'value': 'Small (2/3-player)'},
                      {'key': 'victories', 'label': 'Victory', 'value': 'Musical Chairs'},
                      {'key': 'chairs', 'label': 'Musical Chairs', 'value': '5  Minutes'},
                      {'key': 'eliminations', 'label': 'Elimination', 'value': 'Sudden Death'},
                      {'key': 'gamespeeds', 'label': 'Game speed', 'value': 'Normal'}],
            'chairs': 5, 'players': players, 'moments': [{'frame': f, 'kind': k, 'text': t} for f, k, t in moments],
            'counts': {'trained': 31, 'built': 12, 'researched': 9, 'units_lost': 17, 'buildings_lost': 1,
                       'killed': 11, 'destroyed': 0, 'cities_taken': 0, 'cities_lost': 0, 'attacks': 4,
                       'captured': 0},
            'notices': [{'frame': 13500, 'text': 'Agent Smith defeated.'}], 'problems': {'total': 2, 'severe': 0},
            'file': 'aftermatch.txt'}


def c5_ok():
    return {'ok': True, 'game_dir': GAME_DIR, 'found_by': 'steam-default',
            'exe': {'present': True, 'variant': 'stock+4gb', 'sha256': '7c1e' + '0' * 56 + '9f2a'},
            'sbl': {'rise_z.map': True, 'rise.pdb': True, 'd3dgl.map': True},
            'user_dir': USER + '\\AppData\\Roaming\\Microsoft Games\\Rise of Nations', 'rise2_ini': True,
            'revived': {'version': '2026.11.30', 'folder': 'RON Revived', 'play_button': 1},
            'loader': {'version': '1.1.0'}, 'problems': []}


def c5_problems():
    return {'ok': False, 'game_dir': 'D:\\Games\\Rise of Nations', 'found_by': 'steam-library',
            'exe': {'present': True, 'variant': 'unsupported', 'sha256': 'ab12' + '0' * 56 + 'cd34'},
            'sbl': {'rise_z.map': True, 'rise.pdb': False, 'd3dgl.map': True},
            'user_dir': USER + '\\AppData\\Roaming\\Microsoft Games\\Rise of Nations', 'rise2_ini': False,
            'revived': None, 'loader': None,
            'problems': [
                {'code': 'exe-unsupported', 'text': 'riseofnations.exe is not the Extended Edition build '
                                                    'RoN-RV-Debugger knows (a patched or another build).'},
                {'code': 'no-sbl-pdb', 'text': 'sbl\\rise.pdb is missing: verify the game files in Steam.'},
                {'code': 'no-rise2-ini', 'text': 'rise2.ini is missing: start the game once, then check again.'}]}


def c5_none(d):
    return {'ok': False, 'game_dir': d, 'found_by': 'argument', 'exe': {'present': False, 'variant': None,
                                                                         'sha256': None},
            'sbl': {'rise_z.map': False, 'rise.pdb': False, 'd3dgl.map': False}, 'user_dir': None,
            'rise2_ini': False, 'revived': None, 'loader': None,
            'problems': [{'code': 'no-game', 'text': 'No Rise of Nations in that folder.'}]}


def sse(event, data):
    return ('event: %s\ndata: %s\n\n' % (event, json.dumps(data, separators=(',', ':')))).encode()


def iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


# ---- a world: one page's canned host + engine ----------------------------------------------------------
class World:
    def __init__(self, scenario, mode):
        self.scenario = scenario
        self.mode = mode
        self.lock = threading.RLock()
        self.t0 = time.time()
        self.calls = []
        self.host_subs = []
        self.engine_subs = []
        self.term_subs = []
        self.scroll = ''
        self.line = ''
        self.next_id = 1
        self.messages = {}           # id -> {'kind', 'read', 'answered'}
        self.backlog = []            # (event, data) replayed to a new /events connection
        self.prefs = {}
        self.settings = {'schema': 1, 'gameDir': GAME_DIR, 'workspaceDir': WORKSPACE, 'claudePath': None,
                         'setupDone': True, 'startAgentWithGame': True, 'agentModel': 'default',
                         'useOwnClaudeSetup': False, 'autoPlay': True}
        self.engine = {'state': 'running', 'error': None}
        self.claude = dict(CLAUDE)
        self.agent = self._agent_state('none')
        self.setup = {'game': c5_ok(), 'warm': {'state': 'done', 'step': None}, 'claude': dict(CLAUDE),
                      'workspace': {'dir': WORKSPACE, 'state': 'ok'}, 'done': True}
        self.game = None
        self.players = None
        self.online = False
        self.play_mode = 'hybrid'    # the Play switch: 'wire', 'hybrid' or 'lmh'
        self.sight = 'engine'        # Matrix Vision: 'engine' (on) or 'insight' (off)
        self.player = 'agent'        # who plays the running game: 'agent' or 'you' (You play)
        self.recording = True
        self.menu_start = False      # a Start the Game (Main Menu) start: Play locked on LMH until a battle
        self.you = None              # the You card (Recorder.card()) while a You run lives, and after its end
        self.marked_key = None       # the mark key the host holds registered (/host/markkey), or None
        self.marked_severe = None    # ... and the severe mark key beside it
        self.debug = None            # the debug status (op_debug_status) of the session, kept after its game ends
        self.stream_opens = 0        # GET /stream.mjpg count (a You game must not open the picture stream)
        self.busy = None
        self.last_start = False
        # the RoN: Revived switch (revived.state; POST /__fake/revived changes it for the checks); revived_loaded:
        # what the running game loaded after an Apply & Restart (None: from mods)
        self.revived = {'installed': True, 'available': True, 'reason': None, 'on': True, 'version': '2026.12.08'}
        self.revived_loaded = None
        self.frame0 = 0
        self.agent_event = None      # (delay, kind, message) sent after /events connects
        self.trusted = True          # False: Claude Code's first question is whether to trust the workspace
        self.trust_pending = False   # the trust question is on the screen
        self.after = None            # the last after-battle report (GET /api/aftermatch; aftermatch.py's shape)
        self.agent_usage = None      # the agent session's model and tokens (agentuse.Meter.summary())
        getattr(self, '_scene_' + scenario.replace('-', '_'))()
        self.prefs.setdefault('guideSeen', True)    # the Guide shows by itself only where a scenario asks

    # the scenarios
    def _scene_ready(self):
        pass

    def _scene_first_run(self):
        self.settings.update(gameDir=None, workspaceDir=None, setupDone=False)
        self.engine = {'state': 'stopped', 'error': None}
        self.setup = {'game': None, 'warm': {'state': 'idle', 'step': None}, 'claude': dict(CLAUDE),
                      'workspace': {'dir': WORKSPACE, 'state': 'missing'}, 'done': False}

    def _scene_setup_problems(self):
        self.settings.update(gameDir=None, workspaceDir=None, setupDone=False)
        self.engine = {'state': 'stopped', 'error': None}
        self.claude = None
        self.agent = self._agent_state('none')
        self.setup = {'game': c5_problems(), 'warm': {'state': 'idle', 'step': None}, 'claude': None,
                      'workspace': {'dir': WORKSPACE, 'state': 'missing'}, 'done': False}

    def _scene_playing(self):
        # colours out of seat order, as a Random Quick Match rolls them: the strip follows the lobby slots
        self._start_game(players=[
            full_player(2, 'Napoleon', 'French', age='Medieval', age_index=2, score=1710, mult=1.4,
                        techs=(3, 2, 2, 3), slot=2, team=2),
            full_player(5, 'Cleopatra', 'Egyptians', score=980, mult=0.8, techs=(1, 1, 2, 0), slot=3, team=1),
            full_player(7, 'Genghis Khan', 'Mongols', age='Ancient', age_index=0, score=210, mult=0.2,
                        defeated=True, techs=(1, 0, 0, 0), slot=4),
            full_player(8, 'Agent Smith', 'Americans', you=True, slot=1, team=1)])
        self.agent_usage = {'session': 'f00d', 'model': 'claude-opus-5-5', 'model_name': 'Opus 5.5',
                            'input': 4210, 'cache_write': 182400, 'cache_read': 2961000, 'output': 38750,
                            'total': 3186360, 'replies': 214, 'updated': time.time(),
                            'helpers': {'total': 96400, 'replies': 9, 'models': ['Haiku 4.5']}}
        self._agent_running()
        self._backlog_playing()
        # the problem lines behind the count (Recorder.recent_problems): the latest five, oldest first
        self.debug.update(problems=12, severe=1, recent=[
            {'at': '04:51', 'kind': 'plugin', 'text': 'RON Revived.log: warning: map_unit_cap clamped to 400', 'n': 1},
            {'at': '07:12', 'kind': 'warning', 'text': 'WARNING: Safe to Ignore: unit 233 has no target [UnitAI::think]',
             'n': 3},
            {'at': '09:40', 'kind': 'script', 'text': 'Script error: line 41: unknown variable rally_x', 'n': 1},
            {'at': '11:02', 'kind': 'severe', 'text': 'ERROR: Pathing: no route for unit 412 -> incidents\\01-11.02-error',
             'n': 1},
            {'at': '11:30', 'kind': 'warning', 'text': 'WARNING: Safe to Ignore: PROBABLY a warning', 'n': 1}],
            last={
            'kind': 'error', 'text': 'Pathing: no route for unit 412', 'at': '11:02',
            'folder': self.debug['folder'] + '\\incidents\\01-11.02-error'})

    def _scene_online(self):
        me = full_player(1, 'Agent Smith', 'British', you=True, age='Medieval', age_index=2, score=1530)
        other = {'player': 2, 'name': 'Ironsides_77', 'nation': 'Germans', 'human': True, 'you': False,
                 'age': 'Medieval', 'age_index': 2, 'score': 1810, 'defeated': False, 'shared': True}
        self._start_game(players=[me, other], mp=True)
        self.online = True
        self.play_mode = 'hybrid'    # online starts: Hybrid with Matrix Vision off
        self.sight = 'insight'
        self.last_start = False
        self._agent_running()
        self._backlog_playing(online=True)

    def _scene_agent_waiting(self):
        self._scene_playing()
        self.prefs = {'agentCollapsed': True, 'panelTab': 'output'}
        self.scroll += ('\r\n\x1b[1mBash command\x1b[0m\r\n  rvdbg.cmd inbox --wait 3600\r\n'
                        'Do you want to proceed?\r\n\x1b[38;2;111;179;165m> 1. Yes\x1b[0m\r\n  2. No\r\n')
        self.agent_event = (1.0, 'permission_prompt', 'Claude needs your permission to use Bash')

    def _scene_theater(self):
        self._scene_playing()
        self.prefs = {'theater': True}
        self.agent_event = (1.0, 'permission_prompt', 'Claude needs your permission to use Bash')

    def _scene_first_agent(self):
        # the first agent start: in theater mode, with a workspace Claude Code has not been told to trust
        self.prefs = {'theater': True}
        self.trusted = False

    def _scene_first_guide(self):
        # the game screen for the first time after setup: the Guide shows by itself
        self._scene_playing()
        self.prefs = {'guideSeen': False}

    def _scene_you_playing(self):
        # the person plays a battle in the game's own window; the debugger records it
        self._start_game(players=[
            full_player(1, 'Wellington', 'British', you=True),
            full_player(2, 'Napoleon', 'French', age='Medieval', age_index=2, score=1710, mult=1.4)])
        self.game['mode'] = 'visible'
        self.player = 'you'
        self.you = {'recording': True, 'lines': 214, 'warnings': 3, 'shots': 2,
                    'last': {'kind': 'error', 'text': 'Pathing: no route for unit 412 (level 2)', 'frame': 2455},
                    'ended': None, 'run': RUNS + '\\2026-12-07-004'}
        self._agent_running()

    def _scene_after_battle(self):
        # a Random Quick Match under -automation ended (the agent out at a Musical Chairs check) and the game quit
        self.after = after_report()
        self._agent_running()

    def _scene_engine_failed(self):
        self.engine = {'state': 'failed', 'error': 'engine exited (code 3)'}
        self._agent_running()

    # helpers
    def _agent_state(self, state, kind=None, code=None):
        running = state in ('starting', 'running')
        return {'state': state, 'pid': 4321 if running else None,
                'startedAt': iso(getattr(self, 'session_t', self.t0)) if state != 'none' else None,
                'exitCode': code, 'kind': kind if state != 'none' else None, 'mode': 'isolated',
                'claude': {'path': self.claude['path'], 'version': self.claude['version']} if self.claude else None}

    def _agent_running(self):
        self.agent = self._agent_state('running', kind='agent')
        self.scroll = banner()

    def _start_game(self, players, mp=False, ctw=False):
        self.game = {'frame': 754 * FPS, 'playing': True, 'mp': mp, 'paused': False, 'speed': 2,
                     'mode': 'headless', 'drawn': 11310, 'presented': 11290, 'flips': 11290, 'headlessError': None,
                     'modal': False, 'captureDll': 'loaded', 'input': {'x': 640, 'y': 360, 'busy': False},
                     'pid': 5150, 'run': '%03d' % (61 + self.next_id), 'exe_variant': 'stock+4gb',
                     'activeCleared': 0, 'ctw': ctw}
        self.frame0 = self.game['frame']
        self.t_game = time.time()
        self.players = players
        self.last_start = True
        self.debug = {'mode': 'multiplayer' if mp else 'single', 'problems': 0, 'recent': [], 'severe': 0, 'last': None,
                      'folder': RUNS + '\\2026-12-08-%03d' % (10 + self.next_id)}

    def _start_you(self, recording, playing=True):
        self.player = 'you'
        self.recording = recording
        self.menu_start = False
        self.game['mode'] = 'visible'
        self.game['playing'] = playing
        self.you = {'recording': recording, 'lines': 1, 'warnings': 0, 'shots': 0, 'last': None, 'ended': None,
                    'run': RUNS + '\\2026-12-07-%03d' % (4 + self.next_id)}
        self.debug['folder'] = self.you['run']

    def play_locked(self):
        return self.menu_start and self.player == 'agent' and not (self.game and self.game['playing'])

    def _backlog_playing(self, online=False):
        t = self.t0 - 120
        f = 700 * FPS

        def act(op, args, result=None, source='mcp', ms=40, dt=4.0):
            nonlocal t, f
            t += dt
            f += int(dt * FPS)
            self.backlog.append(('action', {'t': round(t, 3), 'frame': f, 'source': source, 'op': op, 'args': args,
                                            'result': result or {}, 'ms': ms}))

        def log(src, text):
            nonlocal t, f
            t += 1.0
            f += FPS
            self.backlog.append(('log', {'src': src, 'text': text, 'frame': f, 't': round(t, 3)}))

        log('L', 'RON Revived.dll loaded from plugins')
        log('H', 'headless: drawing at 60/s, window cloaked')
        act('start', {'autostart': True}, {'run': self.game['run']}, source='cli', ms=11200)
        act('look', {}, {'path': USER + '\\AppData\\Local\\RoN-RV-Debugger\\state\\look.jpg'}, ms=180)
        log('A', 'Script: tribe Americans loaded (3 strings)')
        self._say('build a church', t + 2, f + 30)
        t += 6
        self.backlog.append(('message-read', {'id': 1, 'read': round(t, 3)}))
        act('reply', {'text': 'On it: a church in the capital, then more citizens on wood.', 'to': [1]}, ms=3)
        self.backlog.append(('message-answered', {'ids': [1], 'answered': round(t, 3)}))
        self.messages[1]['read'] = self.messages[1]['answered'] = t
        act('click', {'x': 512, 'y': 300}, {'changes': ['selection: Citizen -> Temple']}, ms=310)
        # the engine's play check (docs/play-check.md): one that names broken rules, answered; one that holds
        act('play_check', {'at': '2:00', 'items': [{'rule': 'C3', 'text': 'Sulphur with no Merchant'},
                                                   {'rule': 'C4', 'text': '3 idle Citizens'}], 'old': 0},
            source='engine', ms=0)
        act('reply', {'text': 'Play check: a Merchant to the Sulphur, the idle Citizens to the new camp.',
                      'check': '2:00'}, ms=3)
        act('play_check', {'at': '4:00', 'items': [], 'old': 1}, source='engine', ms=0)
        act('key', {'key': 'h'}, {}, ms=120)
        act('drag', {'x1': 300, 'y1': 420, 'x2': 520, 'y2': 560, 'button': 'right'}, {}, ms=420)
        act('wheel', {'x': 640, 'y': 360, 'delta': -240}, {'changes': ['THE CAMERA MOVED']}, ms=90)
        if not online:
            act('click', {'x': 1180, 'y': 650, 'button': 'right'}, {'no_change': True}, ms=260)
        self.backlog.append(('popup', {'caption': 'Rise of Nations', 'text': 'Your capital is under attack!',
                                       'answer': 'OK', 'frame': f, 't': round(t + 1, 3)}))
        t += 2
        log('W', 'D3D: device reset after a resolution change')
        self._say('and research the next age', t + 2, f + 40)
        t += 4
        self.backlog.append(('message-read', {'id': 2, 'read': round(t, 3)}))
        self.messages[2]['read'] = t
        if not online:
            self._say('Pressed Pause: the user paused the match. Leave it paused until they resume it; resume it '
                      'yourself only after a long time with no word from them.', t + 2, f + 60, kind='pause')
            t += 3
            self._say('Pressed Play: the user resumed the match. Play on.', t + 2, f + 61, kind='resume')
        act('type', {'text': 'gg'}, {'error': 'Input is refused while a window holds the input'}, ms=5)
        act('look', {}, {'stale': True, 'warning': 'OLD PICTURE: made before the last click'}, ms=150)

    def _say(self, text, t, frame, kind='say', live=False):
        mid = self.next_id
        self.next_id += 1
        self.messages[mid] = {'kind': kind, 'read': None, 'answered': None}
        ev = ('action', {'t': round(t, 3), 'frame': frame, 'source': 'viewer', 'op': 'say',
                         'args': {'id': mid, 'text': text, 'kind': kind}, 'result': {}, 'ms': 1})
        if live:
            self.push_engine(*ev)
        else:
            self.backlog.append(ev)
        return mid

    def talk_state(self):
        out = []
        for n, m in sorted(self.messages.items()):
            if m['kind'] != 'say':
                st = 'no-answer-needed'
            elif m['answered']:
                st = 'answered'
            elif m['read']:
                st = 'read'
            else:
                st = 'unread'
            out.append({'n': n, 'kind': m['kind'], 'state': st})
        return out

    # the toolbar's kind of game and which game (gamekind.py, mods.py)
    def kind(self, g):
        if not g:
            return None
        if self.online:
            return {'where': 'online', 'where_label': 'Online multiplayer', 'type': 3, 'kind': 'Online game',
                    'detail': 'Teams of 2, Standard rules, Random Land Map, Small (2/3-player)', 'options': {}}
        if g.get('ctw'):
            return {'where': 'single', 'where_label': 'Single player', 'type': 9, 'kind': 'Conquer the World',
                    'detail': None, 'options': {}}
        return {'where': 'single', 'where_label': 'Single player', 'type': 1, 'kind': 'Quick Battle',
                'detail': 'Diplomacy, Standard rules, Random Land Map, Small (2/3-player)', 'options': {}}

    def mods(self, g):
        if not g:
            return None
        revived = {'file': 'RON Revived.dll', 'name': 'RON Revived', 'version': '2026.12.01',
                   'author': 'The RON Revived team', 'description': 'A smoother camera and interface.'}
        loader = {'file': 'shfolder.dll', 'version': '1.1.1'}
        if self.online:
            return {'kind': 'revived', 'label': 'RoN: Revived', 'loader': loader, 'plugins': [revived]}
        if g.get('ctw'):
            return {'kind': 'vanilla', 'label': 'Vanilla Rise of Nations', 'loader': None, 'plugins': []}
        return {'kind': 'modded', 'label': 'Modded Game', 'loader': loader,
                'plugins': [revived, {'file': 'Bigger Maps.dll', 'name': 'Bigger Maps', 'version': '0.3',
                                      'author': None, 'description': None}]}

    def revived_status(self, g):
        r = dict(self.revived)
        loaded = None
        if g:
            loaded = self.revived_loaded if self.revived_loaded is not None else any(
                p['name'] == 'RON Revived' for p in (self.mods(g) or {}).get('plugins') or ())
        r.update(loaded=loaded, pending=bool(loaded is not None and r.get('on') is not None and r['on'] != loaded),
                 multiplayer=bool(self.online or (g and g.get('mp'))), goodbye=GOODBYE)
        return r

    # the engine's status snapshot (viewer.py snapshot())
    def frame_now(self):
        g = self.game
        if not g:
            return None
        if g['paused'] or not g['playing']:
            return g['frame']
        return self.frame0 + int((time.time() - self.t_game) * FPS)

    def snapshot(self):
        with self.lock:
            g = None
            if self.game:
                g = dict(self.game)
                g['frame'] = self.frame_now()
            return {'game': g,
                    'capture': {'ready': True, 'width': 1280, 'height': 720, 'encode_ms': 4, 'error': None,
                                'lag': 2, 'seq': 9000, 'game_frame': (g['frame'] - 2) if g else None, 'wanted': True}
                    if g else None,
                    'audio': {'state': 'hooked', 'sample_rate': 48000, 'error': None, 'callbacks': 1234,
                              'active_cbs': 345} if g else None,
                    'players': self.players if g and g['playing'] else None,
                    'kind': self.kind(g), 'mods': self.mods(g), 'revived': self.revived_status(g),
                    'streams': 1 if g else 0, 'audio_streams': 1 if g else 0, 'url': '', 't': round(time.time(), 3),
                    'busy': self.busy, 'can_restart': bool(self.last_start) and not self.online,
                    'online': self.online, 'play_mode': self.play_mode, 'sight': self.sight,
                    'player': self.player, 'recording': self.recording, 'play_locked': self.play_locked(),
                    'you': dict(self.you) if self.you else None,
                    'debug': json.loads(json.dumps(self.debug)) if self.debug else None,
                    'agent_usage': self.agent_usage,
                    'unread': sum(1 for m in self.messages.values() if not m['read'])}

    # event fan-out
    def push_engine(self, event, data):
        with self.lock:
            if event in ('action', 'log', 'popup', 'message-read', 'message-answered'):
                self.backlog.append((event, data))
                del self.backlog[:-200]
            for q in list(self.engine_subs):
                q.put((event, data))

    def push_host(self, evt):
        with self.lock:
            for q in list(self.host_subs):
                q.put(evt)

    def later(self, delay, fn, *args):
        tm = threading.Timer(delay, self._run_later, (fn, args))
        tm.daemon = True
        tm.start()

    def _run_later(self, fn, args):
        if not STOP.is_set():
            with self.lock:
                fn(*args)

    # the terminal session (a fake Claude Code)
    def term_send(self, msg):
        data = json.dumps(msg)
        for ws in list(self.term_subs):
            ws.send_text(data)

    def term_write(self, text):
        self.scroll = (self.scroll + text)[-262144:]
        self.term_send({'type': 'output', 'data': text})

    def term_input(self, data):
        if self.agent['state'] != 'running' or self.agent['kind'] != 'agent':
            return
        if self.trust_pending:
            # the trust question: 1 trusts the folder, 2 or Enter (the marker starts on No) ends Claude Code
            for ch in data:
                if ch == '1':
                    self.trust_pending = False
                    self.trusted = True
                    self.term_write('\x1b[2J\x1b[H' + banner())
                    return
                if ch in '2\r':
                    self.trust_pending = False
                    self.term_write('\x1b[2J\x1b[H')
                    self.end_session(1)
                    return
            return
        for ch in data:
            if ch in '\r\n':
                said, self.line = self.line, ''
                self.term_write('\r\n\x1b[38;2;111;179;165m\u25cf\x1b[0m (fake backend) You said: %s\r\n> ' % said)
            elif ch in '\x7f\b':
                if self.line:
                    self.line = self.line[:-1]
                    self.term_write('\b \b')
            elif ch >= ' ':
                self.line += ch
                self.term_write(ch)

    def set_agent(self, state, kind=None, code=None):
        self.agent = self._agent_state(state, kind=kind, code=code)
        self.push_host(dict(self.agent, type='agent'))

    def start_session(self, kind, resume=False):
        self.session_t = time.time()
        self.set_agent('starting', kind=kind)
        self.scroll = ''
        self.term_send({'type': 'hello', 'state': self.agent})

        def run():
            self.set_agent('running', kind=kind)
            if kind == 'agent' and not self.trusted:
                self.trust_pending = True
                self.term_write(trust_question())
            elif kind == 'agent':
                self.term_write(banner(resume))
            else:
                self.term_write('Installing Claude Code (fake backend)...\r\n')
                self.later(0.8, self.term_write, 'Downloading the latest Claude Code build... done\r\n')
                self.later(1.6, self.term_write, '\x1b[32mClaude Code installed.\x1b[0m\r\n')
                self.later(2.0, self.end_session, 0)
        self.later(0.5, run)

    def end_session(self, code):
        if self.agent['kind'] == 'installer' and code == 0:
            self.claude = dict(CLAUDE)
            self.setup['claude'] = dict(CLAUDE)
            self.push_host({'type': 'setup', 'claude': dict(CLAUDE)})
        self.term_send({'type': 'exit', 'code': code})
        self.set_agent('exited', kind=self.agent['kind'], code=code)

    def set_engine(self, state, error=None):
        self.engine = {'state': state, 'error': error}
        self.push_host({'type': 'engine', 'state': state, 'error': error})


def trust_question():
    """Claude Code's trust question for a new workspace (in its words), with the marker on No."""
    c = '\x1b[38;2;227;179;90m'
    r = '\x1b[0m'
    return '\r\n'.join([
        c + '\x1b[1mAccessing workspace:' + r, '', ' ' + WORKSPACE, '',
        ' Quick safety check: Is this a project you created or one you trust? (Like your own code, a well-known',
        ' open source project, or work from your team). If not, take a moment to review what\'s in this folder first.',
        '', " Claude Code'll be able to read, edit, and execute files here.", '',
        '   1. Yes, I trust this folder', c + ' \u276f 2. No, exit' + r, '',
        ' \x1b[2mEnter to confirm \u00b7 Esc to cancel\x1b[0m', ''])


def banner(resume=False):
    c = '\x1b[38;2;111;179;165m'
    r = '\x1b[0m'
    w = 52
    rows = ['\u273b Welcome to Claude Code!', '', '  (fake backend: a stand-in for the real one)', '',
            '  cwd: ' + WORKSPACE]
    out = [c + '\u256d' + '\u2500' * w + '\u256e' + r]
    out += [c + '\u2502' + r + ' ' + row.ljust(w - 1) + c + '\u2502' + r for row in rows]
    out.append(c + '\u2570' + '\u2500' * w + '\u256f' + r)
    out.append('')
    out.append(('Resuming the last conversation.' if resume else
                '\x1b[2m> Read CLAUDE.md, check status, arm the inbox, greet the person.\x1b[0m'))
    out.append('')
    out.append('\x1b[38;2;111;179;165m\u25cf\x1b[0m Ready. Type here, or use Talk to Agent.')
    return '\r\n'.join(out) + '\r\n> '


WORLDS = {}
WORLDS_LOCK = threading.Lock()


def new_world(scenario, mode):
    sid = secrets.token_hex(8)
    with WORLDS_LOCK:
        WORLDS[sid] = World(scenario, mode)
        if len(WORLDS) > 64:
            for k in list(WORLDS)[:-64]:
                del WORLDS[k]
    return sid


# ---- WebSocket (RFC 6455, text frames only) ------------------------------------------------------
class WebSocket:
    GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

    def __init__(self, sock):
        self.sock = sock
        self.wlock = threading.Lock()
        self.closed = False

    def send_text(self, text):
        self._send(0x1, text.encode('utf-8'))

    def _send(self, opcode, payload):
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack('>H', n)
        else:
            head += bytes([127]) + struct.pack('>Q', n)
        with self.wlock:
            if self.closed:
                return
            try:
                self.sock.sendall(head + payload)
            except OSError:
                self.closed = True

    def _read(self, n):
        buf = b''
        while len(buf) < n:
            part = self.sock.recv(n - len(buf))
            if not part:
                raise ConnectionError('closed')
            buf += part
        return buf

    def recv(self):
        """The next text message, or None when the peer closes."""
        while True:
            b0, b1 = self._read(2)
            opcode, masked, n = b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            mask = self._read(4) if masked else b'\0\0\0\0'
            data = bytes(c ^ mask[i % 4] for i, c in enumerate(self._read(n)))
            if opcode == 0x8:
                self._send(0x8, b'')
                return None
            if opcode == 0x9:
                self._send(0xA, data)
                continue
            if opcode == 0x1:
                return data.decode('utf-8', 'replace')


# ---- HTTP -------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = 'fake-rvdbg'
    sys_version = ''

    def log_message(self, fmt, *args):
        pass

    # plumbing
    def _head(self, code, ctype, length=None, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', CSP)
        if length is not None:
            self.send_header('Content-Length', str(length))
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()

    def _send(self, code, ctype, body, extra=None):
        self._head(code, ctype, len(body), extra)
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, 'application/json; charset=utf-8', json.dumps(obj).encode())

    def _cookies(self):
        out = {}
        for part in (self.headers.get('Cookie') or '').split(';'):
            if '=' in part:
                k, v = part.strip().split('=', 1)
                out[k] = v
        return out

    def _guard(self, path, method):
        """The host's guard (C7): loopback Host, the per-start cookie except on the index, same-origin writes."""
        host = self.headers.get('Host') or ''
        port = self.server.server_address[1]
        if host not in ('127.0.0.1:%d' % port, 'localhost:%d' % port):
            return 'bad host'
        if not (method == 'GET' and path in ('/', '/index.html')) and self._cookies().get('rvdbg_host') != TOKEN:
            return 'missing cookie'
        if method in ('POST', 'PUT'):
            origin = self.headers.get('Origin')
            if origin and origin != 'http://' + host:
                return 'cross-origin'
        return None

    def _world(self):
        with WORLDS_LOCK:
            return WORLDS.get(self._cookies().get('rvdbg_fake', ''))

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n > 0 else b''
        try:
            return json.loads(raw.decode('utf-8') or 'null')
        except ValueError:
            return None

    # routes
    def do_GET(self):
        u = urlsplit(self.path)
        path = u.path
        why = self._guard(path, 'GET')
        if why:
            return self._json(403, {'error': why})
        if path in ('/', '/index.html'):
            return self._index(parse_qs(u.query))
        if path == '/host/term' and (self.headers.get('Upgrade') or '').lower() == 'websocket':
            return self._term()
        w = self._world()
        if path.startswith(('/host/', '/api/', '/__fake/')) or path in ('/events', '/stream.mjpg', '/audio.pcm'):
            if w is None:
                return self._json(409, {'error': 'no fake world: load the page first'})
            return self._get_dynamic(w, path)
        return self._static(path)

    def do_PUT(self):
        return self._write('PUT')

    def do_POST(self):
        return self._write('POST')

    def _write(self, method):
        path = urlsplit(self.path).path
        body = self._body()
        why = self._guard(path, method)
        if why:
            return self._json(403, {'error': why})
        w = self._world()
        if w is None:
            return self._json(409, {'error': 'no fake world: load the page first'})
        with w.lock:
            w.calls.append({'method': method, 'path': path, 'body': body, 't': round(time.time() - w.t0, 3)})
        if path == '/__fake/debug':                    # the checks set the debug status (problems, recent, ...)
            with w.lock:
                if w.debug is not None and isinstance(body, dict):
                    w.debug.update(body)
                return self._json(200, dict(w.debug or {}))
        if path == '/__fake/revived':                  # the checks set the switch's state (installed, reason, ...)
            with w.lock:
                w.revived.update(body if isinstance(body, dict) else {})
            return self._json(200, dict(w.revived))
        if path.startswith('/api/'):
            if w.engine['state'] != 'running':
                return self._json(503, {'error': 'engine not running'})
            with w.lock:
                code, obj = engine_post(w, path, body if isinstance(body, dict) else {})
        else:
            with w.lock:
                code, obj = host_write(w, method, path, body)
        if code == 204:
            return self._send(204, 'text/plain', b'')
        return self._json(code, obj)

    def _index(self, q):
        scenario = (q.get('scenario') or ['ready'])[0]
        if scenario not in SCENARIOS:
            return self._json(404, {'error': 'unknown scenario %r; known: %s' % (scenario, ', '.join(SCENARIOS))})
        mode = (q.get('mode') or ['window'])[0]
        if mode not in ('window', 'browser'):
            mode = 'window'
        try:
            html = (UI_DIR / 'index.html').read_text(encoding='utf-8')
        except OSError:
            return self._send(404, 'text/plain; charset=utf-8', b'ui/index.html is missing\n')
        html = re.sub(r'(<meta name="rvdbg-mode" content=")[^"]*(")', r'\g<1>%s\g<2>' % mode, html)
        sid = new_world(scenario, mode)
        cookies = [('Set-Cookie', 'rvdbg_host=%s; HttpOnly; SameSite=Strict; Path=/' % TOKEN),
                   ('Set-Cookie', 'rvdbg_fake=%s; HttpOnly; SameSite=Strict; Path=/' % sid)]
        self._send(200, 'text/html; charset=utf-8', html.encode('utf-8'), cookies)

    def _static(self, path):
        rel = path.lstrip('/')
        p = (UI_DIR / rel).resolve()
        if UI_DIR.resolve() not in p.parents or not p.is_file():
            return self._send(404, 'text/plain; charset=utf-8', b'not found\n')
        ctype = TYPES.get(p.suffix.lower(), 'application/octet-stream') if p.suffix else TYPES['']
        self._send(200, ctype, p.read_bytes())

    def _get_dynamic(self, w, path):
        if path == '/__fake/calls':
            with w.lock:
                return self._json(200, {'scenario': w.scenario, 'calls': list(w.calls),
                                        'streams': w.stream_opens, 'marked_key': w.marked_key,
                                        'marked_severe': w.marked_severe})
        if path == '/host/info':
            with w.lock:
                return self._json(200, {'version': '0.1.0', 'build': 'fake', 'mode': w.mode, 'markKey': MARK_KEY,
                                        'severeKey': SEVERE_KEY,
                                        'engine': dict(w.engine), 'setupDone': w.settings['setupDone'],
                                        'agent': dict(w.agent)})
        if path == '/host/settings':
            with w.lock:
                return self._json(200, dict(w.settings))
        if path == '/host/prefs':
            with w.lock:
                return self._json(200, dict(w.prefs))
        if path == '/host/setup':
            with w.lock:
                return self._json(200, json.loads(json.dumps(w.setup)))
        if path == '/host/agent':
            with w.lock:
                return self._json(200, dict(w.agent))
        if path == '/host/events':
            return self._host_events(w)
        if path.startswith('/host/'):
            return self._json(404, {'error': 'not found'})
        # the engine's routes, as the host proxies them
        if w.engine['state'] != 'running':
            return self._json(503, {'error': 'engine not running'})
        if path == '/events':
            return self._engine_events(w)
        if path == '/stream.mjpg':
            return self._mjpeg(w)
        if path == '/audio.pcm':
            return self._audio(w)
        if path == '/api/battle-options':
            return self._json(200, battle_options())
        if path == '/api/ctw-nations':
            return self._json(200, {'nations': NATIONS})
        if path == '/api/aftermatch':      # the engine's last after-battle report, {} before the first end
            return self._json(200, w.after or {})
        if path == '/api/flags':           # the engine's flags.py: a flag by nation index, one by name (a mod's new nation)
            return self._json(200, {'tribes': {'1': flag_png((60, 90, 200)), '13': flag_png((200, 40, 40))},
                                    'names': {'mongols': flag_png((240, 200, 40))}, 'source': 'setupwin.xml'})
        return self._json(404, {'error': 'not found'})

    # streams
    def _host_events(self, w):
        q = queue.Queue()
        with w.lock:
            w.host_subs.append(q)
            first = [{'type': 'engine', 'state': w.engine['state'], 'error': w.engine['error']},
                     dict(w.agent, type='agent')]
        self._head(200, 'text/event-stream; charset=utf-8')
        try:
            self.wfile.write(b'retry: 2000\n\n')
            for evt in first:
                self.wfile.write(('data: %s\n\n' % json.dumps(evt)).encode())
            idle = 0.0
            while not STOP.is_set():
                try:
                    evt = q.get(timeout=1.0)
                except queue.Empty:
                    idle += 1.0
                    if idle >= 15:
                        self.wfile.write(b': ping\n\n')
                        idle = 0.0
                    continue
                idle = 0.0
                self.wfile.write(('data: %s\n\n' % json.dumps(evt)).encode())
        except OSError:
            pass
        finally:
            with w.lock:
                if q in w.host_subs:
                    w.host_subs.remove(q)

    def _engine_events(self, w):
        q = queue.Queue()
        with w.lock:
            w.engine_subs.append(q)
            backlog = list(w.backlog)
            talk = w.talk_state()
            agent_event = w.agent_event
        self._head(200, 'text/event-stream; charset=utf-8')
        if agent_event:
            delay, kind, message = agent_event
            w.later(delay, lambda: w.push_engine('agent', {'type': 'agent', 'kind': kind, 'message': message,
                                                           't': round(time.time(), 3)}))
        try:
            self.wfile.write(b'retry: 2000\n\n')
            self.wfile.write(sse('status', w.snapshot()))
            for event, data in backlog:
                self.wfile.write(sse(event, data))
            self.wfile.write(sse('talk-state', {'type': 'talk-state', 'messages': talk}))
            last = time.time()
            while not STOP.is_set():
                try:
                    event, data = q.get(timeout=0.25)
                    self.wfile.write(sse(event, data))
                except queue.Empty:
                    pass
                if time.time() - last >= 1.0:
                    self.wfile.write(sse('status', w.snapshot()))
                    last = time.time()
        except OSError:
            pass
        finally:
            with w.lock:
                if q in w.engine_subs:
                    w.engine_subs.remove(q)

    def _mjpeg(self, w):
        with w.lock:
            w.stream_opens += 1
        if not w.game:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'multipart/x-mixed-replace; boundary=frame')
        i = 0
        try:
            while not STOP.is_set() and w.game:
                data = card_frame(i)
                self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ' +
                                 str(len(data)).encode() + b'\r\n\r\n' + data + b'\r\n')
                i += 1
                time.sleep(0.125)
        except OSError:
            pass

    def _audio(self, w):
        if not w.game:
            return self._send(503, 'text/plain; charset=utf-8', b'no game running\n')
        self._head(200, 'application/octet-stream')
        quiet = b'\0' * (4800 * 4)                    # 0.1 s of 48 kHz stereo s16le silence
        packet = struct.pack('<4sIHHI', b'RPKT', 48000, 2, 0, len(quiet)) + quiet
        try:
            while not STOP.is_set() and w.game:
                self.wfile.write(packet)
                time.sleep(0.1)
        except OSError:
            pass

    def _term(self):
        w = self._world()
        if w is None:
            return self._json(409, {'error': 'no fake world'})
        key = self.headers.get('Sec-WebSocket-Key') or ''
        accept = base64.b64encode(hashlib.sha1((key + WebSocket.GUID).encode()).digest()).decode()
        self.wfile.write(('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                          'Sec-WebSocket-Accept: %s\r\n\r\n' % accept).encode())
        self.wfile.flush()
        self.close_connection = True
        ws = WebSocket(self.connection)
        with w.lock:
            ws.send_text(json.dumps({'type': 'hello', 'state': w.agent}))
            if w.scroll:
                ws.send_text(json.dumps({'type': 'output', 'data': w.scroll}))
            w.term_subs.append(ws)
        try:
            while not STOP.is_set():
                text = ws.recv()
                if text is None:
                    break
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                with w.lock:
                    if msg.get('type') == 'input':
                        w.term_input(str(msg.get('data') or ''))
                    elif msg.get('type') == 'resize':
                        w.calls.append({'method': 'WS', 'path': '/host/term', 'body': msg,
                                        't': round(time.time() - w.t0, 3)})
        except (OSError, ConnectionError, ValueError):
            pass
        finally:
            with w.lock:
                if ws in w.term_subs:
                    w.term_subs.remove(ws)


def engine_post(w, path, b):
    """The engine's POST routes (viewer.py), answered from the canned world."""
    if path == '/api/say':
        text = str(b.get('text') or '').replace('\r\n', '\n').strip()[:2000]
        if not text:
            return 200, {'error': 'nothing to say'}
        mid = w._say(text, time.time(), w.frame_now(), live=True)

        def read():
            w.messages[mid]['read'] = time.time()
            w.push_engine('message-read', {'id': mid, 'read': round(time.time(), 3)})

        def answer():
            w.messages[mid]['answered'] = time.time()
            w.push_engine('action', {'t': round(time.time(), 3), 'frame': w.frame_now(), 'source': 'mcp',
                                     'op': 'reply', 'args': {'text': 'Got it.', 'to': [mid]}, 'result': {}, 'ms': 2})
            w.push_engine('message-answered', {'ids': [mid], 'answered': round(time.time(), 3)})
        w.later(1.2, read)
        w.later(2.6, answer)
        return 200, {'id': mid, 'lines': ['MESSAGE FROM THE USER #%d (viewer): %s' % (mid, text)]}
    if path == '/api/control':
        g = w.game
        action = b.get('action')
        if not g or not g['playing']:
            return 200, {'error': 'no match is playing'}
        if g['mp'] or w.online:
            return 200, {'error': 'refused in multiplayer: every player\'s game must keep the same pace'}
        if action == 'toggle':
            action = 'resume' if g['paused'] else 'pause'
        if action in ('pause', 'resume'):
            g['frame'] = w.frame_now()
            w.frame0, w.t_game = g['frame'], time.time()
            g['paused'] = action == 'pause'
            w._say('Pressed Pause: the user paused the match.' if action == 'pause' else
                   'Pressed Play: the user resumed the match. Play on.', time.time(), g['frame'], kind=action,
                   live=True)
        elif action in ('slower', 'faster'):
            g['speed'] = max(0, min(3, g['speed'] + (1 if action == 'faster' else -1)))
            w._say('Pressed %s: the user set the game speed. Keep the speed they set.' % action.title(),
                   time.time(), g['frame'], kind='speed', live=True)
        else:
            return 200, {'error': 'unknown play control %r' % action}
        return 200, {'done': action, 'paused': g['paused'], 'speed': g['speed']}
    if path == '/api/playmode':
        mode = b.get('mode')
        if mode not in PLAY_NAMES:
            return 200, {'error': 'play mode must be one of wire, hybrid, lmh'}
        if w.player == 'you':
            return 200, {'error': 'the person is playing: the agent switches do not apply'}
        if w.play_locked() and mode != 'lmh':
            return 200, {'error': PLAY_LOCK_REASON}
        if mode != w.play_mode:
            w.play_mode = mode
            w._say('Switched to %s.' % PLAY_NAMES[mode], time.time(),
                   w.frame_now(), kind='playmode', live=True)
        return 200, {'play_mode': mode, 'name': PLAY_NAMES[mode]}
    if path == '/api/knowledge':
        sight = b.get('sight')
        if sight not in ('insight', 'engine'):
            return 200, {'error': 'sight must be one of insight, engine'}
        if sight != w.sight:
            w.sight = sight
            w._say('Turned Matrix Vision %s.' % ('off' if sight == 'insight' else 'on'), time.time(),
                   w.frame_now(), kind='sight', live=True)
        return 200, {'sight': sight, 'name': 'Matrix Vision ' + ('off' if sight == 'insight' else 'on')}
    if path == '/api/revived':
        on, action, bye = b.get('on'), b.get('action'), b.get('goodbye', '')
        if not isinstance(on, bool) or action not in ('write', 'restart') or not isinstance(bye, (str, type(None))):
            return 400, {'error': 'the request must be JSON {"on": true | false, "action": "write" | "restart"}'}
        if not w.revived['available']:
            return 200, {'error': w.revived['reason'] or 'RON Revived is not installed as a plugin'}
        if action == 'restart' and not w.game:
            return 200, {'error': 'no game is running: Apply writes the setting for the next start'}
        if w.busy:
            return 200, {'error': 'still busy with %s' % w.busy}
        changed = w.revived['on'] != on
        w.revived['on'] = on
        word = 'on' if on else 'off'
        if action == 'restart':
            w.revived_loaded = on
            w._say('Pressed Apply & Restart: RoN: Revived is turned %s and the game restarts.' % word, time.time(),
                   w.frame_now(), kind='revived', live=True)
            return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action, 'started': 'revived'}
        w._say('The person turned RoN: Revived %s for the next start (plugins\\load-order.txt).' % word, time.time(),
               w.frame_now() if w.game else 0, kind='revived', live=True)
        return 200, {'plugin': 'RON Revived', 'on': on, 'changed': changed, 'action': action}
    if path == '/api/screenshot':
        if not w.game:
            return 200, {'error': 'no game is running'}
        return 200, {'path': USER + '\\Pictures\\RoN-RV-Debugger\\viewer-0001.png', 'width': 1280, 'height': 720,
                     'game_frame': w.frame_now()}
    if path == '/api/mark' and b.get('severe') is True:
        # the severe mark (the You card, the debug status in the agent's games): an incident of its own
        if not w.game or not w.debug:
            return 200, {'error': 'no game is being recorded'}
        d = w.debug
        d['severe'] += 1
        d['problems'] += 1
        at = '%02d:%02d' % divmod((w.frame_now() or 0) // FPS, 60)
        name = '%02d-%s-mark' % (d['severe'], at.replace(':', '.'))
        who = 'you (button)' if w.player == 'you' else 'the person (button)'
        d['last'] = {'kind': 'mark', 'text': 'severe mark: marked by ' + who, 'at': at,
                     'folder': d['folder'] + '\\incidents\\' + name}
        d['recent'] = (d.get('recent') or [])[-4:] + [
            {'at': at, 'kind': 'severe', 'text': 'severe mark: marked by %s -> incidents\\%s' % (who, name), 'n': 1}]
        if w.you and not w.you['ended']:
            w.you['shots'] += 1
            w.you['lines'] += 2
            w.you['last'] = {'kind': 'severe', 'text': 'severe mark: marked by you (button)', 'frame': w.frame_now()}
        return 200, {'mark': 'button', 'severe': True,
                     'lines': ['severe mark (Severe mark)', 'saved in incidents\\' + name]}
    if path == '/api/mark':
        if not w.you or w.you['ended']:
            return 200, {'error': 'no game of yours is running'}
        w.you['shots'] += 1
        w.you['lines'] += 2
        w.you['last'] = {'kind': 'mark', 'text': 'marked by you', 'frame': w.frame_now()}
        return 200, {'ok': True, 'shot': 'shots\\%d-mark.png' % (w.frame_now() or 0)}
    if path == '/api/front':
        if not w.game or w.player != 'you':
            return 200, {'error': 'no game window of yours to bring to the front'}
        return 200, {'ok': True}
    which = path.rsplit('/', 1)[1]
    if which in ('battle', 'quick', 'ctw', 'menu'):
        player = b.get('player', 'agent')
        if player not in ('agent', 'you'):
            return 400, {'error': "player must be 'agent' or 'you'"}
        recording = b.get('recording', True)
        if not isinstance(recording, bool):
            return 400, {'error': 'recording must be true or false'}
        if not isinstance(b.get('steam', True), bool):
            return 400, {'error': 'steam must be true or false'}
    if which in ('end', 'restart', 'ctw', 'battle', 'quick', 'menu'):
        if w.busy:
            return 200, {'error': 'still busy with %s' % w.busy}
        if which != 'end' and w.online:
            return 200, {'error': 'refused in online mode'}
        if which == 'end' and not w.game:
            return 200, {'error': 'no game is running'}
        if which == 'restart' and not w.last_start:
            return 200, {'error': 'nothing to restart: this engine has not started a game yet'}
        if which == 'battle' and not isinstance(b.get('setup'), dict):
            return 200, {'error': 'the request must carry a setup'}
        # the switches each start sets (engine: battle.overrides' agent, default Hybrid, Matrix Vision on)
        agent = {'play': 'hybrid', 'sight': 'engine'}
        if which == 'battle':
            agent.update(b['setup'].get('agent') or {})
            if agent['play'] not in PLAY_NAMES or agent['sight'] not in ('insight', 'engine'):
                return 200, {'error': 'Agent: play must be wire, hybrid or lmh, sight insight or engine'}
        w.busy = which
        texts = {'end': 'Pressed End game: the game is stopped and closed. Do not start another unless asked.',
                 'restart': 'Pressed Restart game: the same match is starting again from the beginning.',
                 'ctw': 'Pressed Start a New CtW Game: a new Conquer the World campaign as the %s is starting.'
                        % (b.get('nation') or 'Americans'),
                 'battle': 'Pressed Start a New Battle: a new match is starting.',
                 'quick': 'Pressed Random Quick Match: a new random match is starting, roll 4242.',
                 'menu': 'Pressed Start the Game (Main Menu): the game is starting at the main menu; '
                         'Play-by-LMH until a battle starts.'}
        if which in ('battle', 'quick', 'ctw', 'menu') and player == 'you':
            w._say('The person started a game and is playing it themselves (You play). Hands off.', time.time(),
                   w.frame_now(), kind='you', live=True)
        else:
            w._say(texts[which], time.time(), w.frame_now(), kind=which, live=True)

        def done():
            w.busy = None
            if which == 'end':
                w.game = None
                w.players = None
                if w.you and not w.you['ended']:
                    w.you['ended'] = 'End pressed'
                    w.you['lines'] += 1
                w.menu_start = False
            else:
                players = w.players or [full_player(1, 'Agent Smith', 'Americans', you=True),
                                        full_player(2, 'Montezuma', 'Aztecs', score=900)]
                w._start_game(players=players, ctw=which == 'ctw')
                w.game['frame'] = 0
                w.frame0 = 0
                if which == 'restart':
                    if w.player == 'you':
                        w._start_you(w.recording)
                    return
                if player == 'you':
                    # a You start: the game's own window, no agent switches; CtW and Main Menu open at a menu
                    w._start_you(recording, playing=which in ('battle', 'quick'))
                    return
                w.player, w.you = 'agent', None
                w.play_mode, w.sight = agent['play'], agent['sight']
                w.menu_start = which == 'menu'
                if which == 'menu':
                    w.game['playing'] = False
                    w.play_mode = 'lmh'
        w.later(1.5, done)
        return 200, {'started': True}
    return 404, {'error': 'not found'}


def host_write(w, method, path, b):
    """The host's PUT and POST routes (C7, C8)."""
    if path == '/host/prefs' and method == 'PUT':
        if not isinstance(b, dict):
            return 400, {'error': 'prefs must be a JSON object'}
        if len(json.dumps(b)) > 65536:
            return 413, {'error': 'prefs over 64 KB'}
        w.prefs = b
        return 200, dict(w.prefs)
    if path == '/host/settings' and method == 'PUT':
        if not isinstance(b, dict):
            return 400, {'error': 'settings must be a JSON object'}
        for k in ('gameDir', 'workspaceDir', 'claudePath', 'startAgentWithGame', 'agentModel', 'useOwnClaudeSetup',
                  'autoPlay'):
            if k in b:
                w.settings[k] = b[k]
        return 200, dict(w.settings)
    if method != 'POST':
        return 405, {'error': 'method not allowed'}
    b = b if isinstance(b, dict) else {}
    if path == '/host/open':
        if b.get('what') == 'run':
            if not isinstance(b.get('path'), str) or not b['path'].startswith(RUNS):
                return 400, {'error': 'path must be a run folder'}
            return 204, None
        if b.get('what') == 'incident':
            if not isinstance(b.get('path'), str) or not b['path'].startswith(RUNS) or '\\incidents\\' not in b['path']:
                return 400, {'error': 'path must be an incident folder'}
            return 204, None
        if b.get('what') not in ('workspace', 'reports', 'logs', 'shots', 'notices'):
            return 400, {'error': 'what must be workspace, reports, logs, shots or notices'}
        return 204, None
    if path == '/host/foreground':
        return 200, {'ok': True}
    if path == '/host/markkey':
        key = b.get('key') or MARK_KEY
        severe = b.get('severeKey') or SEVERE_KEY
        if not isinstance(b.get('on'), bool) or not isinstance(key, str) or not isinstance(severe, str):
            return 400, {'error': 'on must be true or false, key a chord such as Ctrl+Shift+F9'}
        if key == severe:
            return 400, {'ok': False, 'error': 'The severe mark key %s is the mark key too; pick another.' % key}
        if b['on'] and key == 'Ctrl+Alt+F1':
            return 200, {'ok': False, 'key': key, 'error': 'another program holds Ctrl+Alt+F1', 'severeKey': severe}
        w.marked_key = key if b['on'] else None
        w.marked_severe = severe if b['on'] else None
        return 200, {'ok': True, 'key': key, 'severeKey': severe}
    if path == '/host/pick-folder':
        if w.mode != 'window':
            return 409, {'error': 'no window'}
        if 'title' in b and not isinstance(b['title'], str):
            return 400, {'error': 'title must be a string or null.'}
        title = (b.get('title') or '').lower()
        return 200, {'path': PICKED_WORKSPACE if 'workspace' in title else PICKED_GAME}
    if path == '/host/engine/restart':
        # as the host does: the old engine stops (its game closes), then a new engine process starts, whose
        # message numbers begin at 1 again and whose event history is empty
        was_running = w.engine['state'] == 'running'
        w.game = None
        w.players = None
        w.busy = None
        w.messages = {}
        w.next_id = 1
        w.backlog = []
        w.agent_event = None
        if was_running:
            w.set_engine('stopped')
        w.set_engine('starting')
        w.later(1.2, w.set_engine, 'running')
        return 202, {'ok': True}
    if path == '/host/agent/start':
        if not w.claude:
            return 404, {'error': 'Claude Code not found', 'install': True}
        if w.agent['state'] in ('starting', 'running'):
            return 409, {'error': 'a terminal session is running'}
        w.start_session('agent', resume=bool(b.get('resume')))
        return 200, dict(w.agent)
    if path == '/host/agent/stop':
        if w.agent['state'] in ('starting', 'running'):
            w.term_write('\r\n')
            w.end_session(0)
        return 200, dict(w.agent)
    if path == '/host/setup/game':
        d = b.get('dir')
        if d and 'rise of nations' not in d.lower():
            c5 = c5_none(d)
        elif w.scenario == 'setup-problems' and not d:
            c5 = c5_problems()
        else:
            c5 = c5_ok()
            if d:
                c5.update(game_dir=d, found_by='argument')
        w.setup['game'] = c5
        return 200, c5
    if path == '/host/setup/warm':
        if not (w.setup['game'] or {}).get('ok'):
            return 409, {'error': 'check the game first'}
        steps = [(0.2, {'state': 'running', 'step': 'symbols'}), (0.9, {'state': 'running', 'step': 'types'}),
                 (1.6, {'state': 'done', 'step': None})]
        for delay, warm in steps:
            def put(warm=warm):
                w.setup['warm'] = warm
                w.push_host({'type': 'setup', 'warm': warm})
            w.later(delay, put)
        return 202, {'ok': True}
    if path == '/host/setup/claude':
        if b.get('action') == 'install':
            if w.agent['state'] in ('starting', 'running'):
                return 409, {'error': 'a terminal session is running'}
            w.start_session('installer')
            return 202, {'ok': True}
        return 200, (dict(w.claude) if w.claude else None)
    if path == '/host/setup/workspace':
        ws = {'dir': b.get('dir') or WORKSPACE, 'state': 'ok'}
        w.setup['workspace'] = ws
        return 200, ws
    if path == '/host/setup/finish':
        if not (w.setup['game'] or {}).get('ok') or w.setup['workspace']['state'] != 'ok':
            return 409, {'error': 'the game check and the workspace must pass first'}
        w.setup['done'] = True
        w.settings.update(setupDone=True, gameDir=w.setup['game']['game_dir'], workspaceDir=w.setup['workspace']['dir'])
        w.set_engine('starting')
        w.later(1.0, w.set_engine, 'running')
        return 200, {'ok': True}
    return 404, {'error': 'not found'}


def main():
    global UI_DIR
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--port', type=int, default=5290)
    ap.add_argument('--ui', default=str(UI_DIR), help='the UI folder to serve (default: the repository\'s ui)')
    a = ap.parse_args()
    UI_DIR = Path(a.ui).resolve()
    # a page opens its streams, events and API calls at once: Windows refuses connections past the listen
    # queue (socketserver's default is 5), which showed as ERR_CONNECTION_REFUSED in the checks
    ThreadingHTTPServer.request_queue_size = 128
    srv = ThreadingHTTPServer(('127.0.0.1', a.port), Handler)
    srv.daemon_threads = True
    print('fake backend on http://127.0.0.1:%d/?scenario=<%s>' % (a.port, '|'.join(SCENARIOS)), flush=True)
    try:
        srv.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        STOP.set()
        srv.server_close()


if __name__ == '__main__':
    main()
