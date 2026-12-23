"""Shared paths, constants and small helpers for rondbg."""
import hashlib
import json
import os
from pathlib import Path

import appmode  # app mode: RoN-RV-Debugger's folders, names and version
import gamefind  # the game folder and the exe hashes (setup_check.py uses them too)

VERSION = appmode.VERSION                           # app mode
DEFAULT_GAME = gamefind.DEFAULT_GAME
STEAM_APP = gamefind.STEAM_APP
HERE = Path(__file__).resolve().parent
CONFIG_FILE = appmode.state_path('config.json')     # app mode: never %LOCALAPPDATA%\rondbg


def find_game():
    """The game folder: RON_DIR, else config.json's "game" (only if it holds riseofnations.exe), else what
    gamefind finds (the default Steam path, any Steam library that has app 287450), else the default path."""
    arg = None
    if not os.environ.get('RON_DIR'):
        try:
            cfg = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
            if cfg.get('game') and (Path(cfg['game']) / 'riseofnations.exe').exists():
                arg = cfg['game']
        except (OSError, ValueError):
            pass
    return gamefind.find_game(arg)[0] or Path(DEFAULT_GAME)


GAME = find_game()
EXE = GAME / 'riseofnations.exe'
MAP = GAME / 'sbl' / 'rise_z.map'
PDB = GAME / 'sbl' / 'rise.pdb'
STOCK_SHA256 = gamefind.STOCK_SHA256
IMAGE_BASE = 0x400000

USER_DIR = Path(os.environ['APPDATA']) / 'Microsoft Games' / 'Rise of Nations'
TMP = appmode.STATE                     # app mode: <state> holds what %TEMP%\rondbg held
CACHE_DIR = appmode.state_path('cache')     # app mode: symbol, type, hash and Atlas caches
PORT_FILE = appmode.PORT_FILE           # app mode
MARKER = TMP / 'restore.json'
BACKUP_DIR = TMP / 'backup'


# app mode: only runs_root looks for a RoN workspace, and only for standalone rondbg with its default state.
# The workspace's run folders, below the workspace's root:
WORKSPACE_RUNS = ('decomp', 'ron-ee-6674863f', 'runs')


def runs_root(here=HERE):
    """Run folders. App mode, or a state folder given in RVDBG_STATE: <state>\\runs. Standalone rondbg with its
    default state: RVDBG_RUNS, else the runs folder of the RoN workspace rondbg sits in (the first parent holding
    decomp\\ron-ee-6674863f), else <state>\\runs."""
    if not appmode.APP and not os.environ.get('RVDBG_STATE'):
        if os.environ.get('RVDBG_RUNS'):
            return Path(os.environ['RVDBG_RUNS'])
        for p in Path(here).parents:
            if (p / 'decomp' / 'ron-ee-6674863f').is_dir():
                return p.joinpath(*WORKSPACE_RUNS)
    return appmode.state_path('runs')   # app mode


def user_shots_dir():
    """Where the person's own screenshots (the window's Save screenshot) go: RVDBG_USER_SHOTS, else
    <Pictures>\\RoN-RV-Debugger. The agent's screenshots stay in the run folder."""
    return appmode.user_shots()         # app mode


def pdb_types_script():
    """The PDB type reader pdbtypes.py loads: the copy in vendor/."""
    return HERE / 'vendor' / 'pdb_types.py'     # app mode: the engine's own copy (engine/UPSTREAM.md)


# Engine entry points the agent needs, by the map's names (resolved through Symbols at start-up).
AGENT_SYMBOLS = {
    'modal_idle': '?modal_idle@System@@SAXXZ',
    'do_frame': '?do_frame@Game@@QAEXXZ',
    'game_loop': '?loop@Game@@QAEHXZ',
    'game_init': '?init@Game@@QAEHHHH@Z',        # sets up every match, a loaded save too: counted
    'do_save': '?do_save@SaveGame@@UAEHPAVCloudFile@@@Z',   # writes a save, with Game::playing at 0 meanwhile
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
    'game_type': '?game_type@@3W4GameIndex@@A',  # GameIndex: the mode Main::run_game_loop runs (gamekind.py)
    # the on_left_click functions an engine press may call (hooks/deferred-calls.js): they never read the point
    'button_click': '?on_left_click@Button@@UAEXHH@Z',
    'checkbox_click': '?on_left_click@CheckBox@@UAEXHH@Z',
    'dropbutton_click': '?on_left_click@DropButton@@UAEXHH@Z',
    # the quit guard (hooks/quit-guard.js): the stock way out crashes here when Steam did not start
    'cancel_ticket': '?CancelSteamAuthTicket@SteamAuthentication@@QAEXXZ',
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
# taken from its own map (VA - D3DGL_IMAGE).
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


def exe_variant(data):
    """'stock' for the stock exe; 'stock+4gb' for the stock exe with the 4 GB (LAA) flag set, whatever
    the PE CheckSum (a tool that sets the flag may also write one; the stock exe has 0); None otherwise.
    gamefind.EXE_HASHES is the table; STOCK_SHA256 is read at each call."""
    return gamefind.exe_variant(data, {**gamefind.EXE_HASHES, STOCK_SHA256: 'stock'})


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
    """Stock VA -> live address in the exe loaded at base (exe addresses only)."""
    return va - IMAGE_BASE + base
