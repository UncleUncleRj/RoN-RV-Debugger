"""Shared paths, constants and small helpers for rondbg."""
import hashlib
import json
import os
import struct
from pathlib import Path

import appmode  # app mode: RoN-RV-Debugger's folders, names and version

VERSION = appmode.VERSION                           # app mode
DEFAULT_GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Rise of Nations"
STEAM_APP = '287450'
HERE = Path(__file__).resolve().parent
CONFIG_FILE = appmode.state_path('config.json')     # app mode: never %LOCALAPPDATA%\rondbg


def _steam_libraries():
    """Steam library folders, from the registry and steamapps\\libraryfolders.vdf."""
    roots = []
    try:
        import winreg
        for hive, key, name in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                                (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(Path(winreg.QueryValueEx(k, name)[0]))
            except OSError:
                pass
    except ImportError:
        pass
    libs = []
    for r in roots:
        libs.append(r)
        vdf = r / 'steamapps' / 'libraryfolders.vdf'
        try:
            import re
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding='utf-8', errors='replace')):
                libs.append(Path(m.group(1).replace('\\\\', '\\')))
        except OSError:
            pass
    return libs


def find_game():
    """The game folder: RON_DIR, else config.json's "game", else the default Steam path, else any
    Steam library that has app 287450."""
    if os.environ.get('RON_DIR'):
        return Path(os.environ['RON_DIR'])
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
        if cfg.get('game') and (Path(cfg['game']) / 'riseofnations.exe').exists():
            return Path(cfg['game'])
    except (OSError, ValueError):
        pass
    if (Path(DEFAULT_GAME) / 'riseofnations.exe').exists():
        return Path(DEFAULT_GAME)
    for lib in _steam_libraries():
        p = lib / 'steamapps' / 'common' / 'Rise of Nations'
        if (p / 'riseofnations.exe').exists():
            return p
    return Path(DEFAULT_GAME)


GAME = find_game()
EXE = GAME / 'riseofnations.exe'
MAP = GAME / 'sbl' / 'rise_z.map'
PDB = GAME / 'sbl' / 'rise.pdb'
STOCK_SHA256 = '30478a44b577cb11ebcbbbf53d3e93ba02fd2aacf3bdefa6552c9b6449625079'
IMAGE_BASE = 0x400000

USER_DIR = Path(os.environ['APPDATA']) / 'Microsoft Games' / 'Rise of Nations'
TMP = appmode.STATE                     # app mode: <state> holds what %TEMP%\rondbg held
CACHE_DIR = appmode.state_path('cache')     # app mode: symbol, type, hash and Atlas caches
PORT_FILE = appmode.PORT_FILE           # app mode
MARKER = TMP / 'restore.json'
BACKUP_DIR = TMP / 'backup'


# app mode: no project_root() or in_project(). Nothing walks up the folder tree to a RoN workspace.
def runs_root():
    """Run folders: <state>\\runs."""
    return appmode.state_path('runs')   # app mode


def user_shots_dir():
    """Where the user's own screenshots (the window's Save screenshot) go: RVDBG_USER_SHOTS, else
    <Pictures>\\RoN-RV-Debugger. The agent's screenshots stay in the run folder."""
    return appmode.user_shots()         # app mode


def pdb_types_script():
    return HERE / 'vendor' / 'pdb_types.py'     # app mode: the engine's own copy (engine/UPSTREAM.md)


# Engine entry points the agent needs, by the map's names (resolved through Symbols at start-up).
AGENT_SYMBOLS = {
    'modal_idle': '?modal_idle@System@@SAXXZ',
    'do_frame': '?do_frame@Game@@QAEXXZ',
    'game_loop': '?loop@Game@@QAEHXZ',
    'turn_control': 'turn_control',              # TurnControl object; +0x10 bit 0 = paused
    'game': '?game@@3VGame@@A',
    'console_win': '?console_win@MiscAccess@@2PAVConsoleWin@@A',
    'parse_cmd': '?parse_cmd@ConsoleWin@@QAEHABVString@@HH@Z',
    'console_say': '?console_say@ConsoleWin@@QAEXABVString@@@Z',
    'string_ctor': '??0String@@QAE@PBD@Z',
    'string_dtor': '??1String@@QAE@XZ',
    'string_str': '?str@String@@QBEPB_WXZ',
    'scene_render': '?render@Scene@@UAEHHHH@Z',  # counted: proof the game draws (headless)
    'window_modal': '?modal@Window@@2PAV1@A',    # non-null while a modal window swallows input
    'system_init': '?init@System@@QAEHPADPAUHINSTANCE__@@@Z',            # loads graphics + sound; load capture DLL first
    'on_activate_app': '?OnActivateApp@SysMessageHandler@@UAEXHK@Z',     # calls soundsys->on_focus(active)
}
# Console reply lines live in ConsoleWin::text, a ConsLinkList (LinkListBase of LLNode<String>):
# (class, member) pairs whose offsets the agent needs, read from rise.pdb at start-up.
CONSOLE_LIST_FIELDS = {
    'text': ('ConsoleWin', 'text'),
    'max_lines': ('ConsLinkList', 'max_lines'),
    'length': ('LinkListBase<String,unsigned char,LLNode<String,unsigned char> >', 'length'),
    'head': ('LinkListBase<String,unsigned char,LLNode<String,unsigned char> >', 'head_node'),
    'node_next': ('LLNode<String,unsigned char>', 'next'),
    'node_data': ('LLNode<String,unsigned char>', 'data'),
}
# Not in the map as a named variable: the automation flag (Atlas, devtools page).
AUTOMATION_FLAG_VA = 0xE38B70
MP_FLAG = (0x820, 0x04)          # game+0x820 & 4: multiplayer (Atlas, devtools page)

# The renderer, d3dgl.dll, is relocatable: its addresses are offsets from its load address,
# taken from its own map (VA - D3DGL_IMAGE). notes/headless-play.md "What the design rests on".
D3DGL_DLL = GAME / 'd3dgl.dll'
D3DGL_MAP = GAME / 'sbl' / 'd3dgl.map'
D3DGL_IMAGE = 0x10000000
D3DGL_SYMBOLS = {
    'is_active': '?is_active@MessageHandler@@2HA',                         # draw + present gate
    'dont_minimize_on_tab': '?dont_minimize_on_tab@MessageHandler@@2HA',
    'on_activate': '?OnActivate@MessageHandler@@SAXPAUHWND__@@I0H@Z',      # ecx hwnd, edx state
    'is_window_active': '?is_window_active@SGLSys@@UAEHXZ',                 # mov eax,[is_active]; ret
    'flip': '?flip@D3D11GLSys@@UAEXPAU?$RectTemplate@F@@@Z',                # this+0x508 swap chain
}
D3DGL_ORIGINAL = {                     # bytes the patch fallback expects (offset into the symbol, hex)
    'is_window_active': (0, 'a1????????c3'),    # mov eax, [is_active]; ret
    'flip': (7, '7418'),                        # je +0x18 after cmp [is_active], 0
}


def bytes_match(data, pattern):
    """True when data starts with the hex pattern; '??' matches any byte."""
    pairs = [pattern[i:i + 2] for i in range(0, len(pattern), 2)]
    if len(data) < len(pairs):
        return False
    return all(p == '??' or int(p, 16) == data[i] for i, p in enumerate(pairs))


LAA_FLAG = 0x20  # IMAGE_FILE_LARGE_ADDRESS_AWARE in the PE FileHeader's Characteristics


def exe_variant(data):
    """'stock' for the stock exe; 'stock+4gb' for the stock exe with the 4 GB (LAA) flag set, whatever
    the PE CheckSum (a tool that sets the flag may also write one; the stock exe has 0); None otherwise."""
    if hashlib.sha256(data).hexdigest() == STOCK_SHA256:
        return 'stock'
    if len(data) < 0x40:
        return None
    pe = struct.unpack_from('<I', data, 0x3C)[0]
    if pe + 92 > len(data) or data[pe:pe + 4] != b'PE\0\0':
        return None
    ch = struct.unpack_from('<H', data, pe + 22)[0]
    if not ch & LAA_FLAG:
        return None
    b = bytearray(data)
    struct.pack_into('<H', b, pe + 22, ch & ~LAA_FLAG)
    struct.pack_into('<I', b, pe + 88, 0)
    return 'stock+4gb' if hashlib.sha256(b).hexdigest() == STOCK_SHA256 else None


def sha256_file(path, cache=CACHE_DIR / 'hash-cache.json'):    # app mode: in <state>\cache
    """SHA-256 of a file, cached on (size, mtime)."""
    st = os.stat(path)
    key = '%s|%d|%d' % (path, st.st_size, st.st_mtime_ns)
    try:
        c = json.loads(cache.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        c = {}
    if key in c:
        return c[key]
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    c = {key: h.hexdigest()}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(c), encoding='utf-8')
    return c[key]


def to_va(addr, base):
    """Live address -> stock VA (exe addresses only)."""
    return addr - base + IMAGE_BASE


def to_live(va, base):
    return va - IMAGE_BASE + base
