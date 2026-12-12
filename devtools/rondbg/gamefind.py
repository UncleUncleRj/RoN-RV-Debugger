"""Finding and checking the game folder: the one place the engine's knowledge of a good install lives.

find_game() picks the folder (an argument, RON_DIR, the default Steam path, any Steam library);
check_game() reports what is there: the exe's variant, the symbol files, rise2.ini, RON Revived, the plugin
loader. setup_check.py prints that report and common.py takes its GAME from find_game().

Standard library only, and nothing from the engine: setup_check imports this before it decides the folder,
since common.py fixes GAME when it is imported. Nothing here writes anything.
"""
import hashlib
import os
import re
import struct
from pathlib import Path

DEFAULT_GAME = r"C:\Program Files (x86)\Steam\steamapps\common\Rise of Nations"
STEAM_APP = '287450'
EXE_NAME = 'riseofnations.exe'
STOCK_SHA256 = '30478a44b577cb11ebcbbbf53d3e93ba02fd2aacf3bdefa6552c9b6449625079'

# SHA-256 of an exe -> its variant. 'stock+4gb' is the stock exe with the 4 GB (LAA) flag set; the two listed
# carry the PE CheckSum 0x00985604 or 0. exe_variant() also accepts the flag with any other checksum.
EXE_HASHES = {
    STOCK_SHA256: 'stock',
    '6ff7194c73b38c52d2ee5b62be98e63fa5ac36ae8e66059d6493f78eb7c65e94': 'stock+4gb',
    '75d9b49109d5eefe8ab9d73dc53f44f0e193c445b63c5b2e8e11ed9b90a6ef41': 'stock+4gb',
}
LAA_FLAG = 0x20  # IMAGE_FILE_LARGE_ADDRESS_AWARE in the PE FileHeader's Characteristics

SBL_FILES = (('rise_z.map', 'no-sbl-map'), ('rise.pdb', 'no-sbl-pdb'), ('d3dgl.map', 'no-d3dgl-map'))
REVIVED = 'RON Revived'
LOADER_DLL = 'shfolder.dll'
WINMM_DLL = 'winmm.dll'             # the older RON Revived build's file in the game folder
CAMERA_INI = 'ron_camera.ini'       # RON Revived's settings

PROBLEM_TEXT = {
    'no-game': 'No Rise of Nations folder was found. Choose the folder that holds riseofnations.exe.',
    'no-exe': 'This folder has no riseofnations.exe. Choose the Rise of Nations folder.',
    'exe-unsupported': 'riseofnations.exe is not the stock Steam Extended Edition exe (2024-06-20), with or '
                       'without the 4 GB flag. A patched exe or another build is not supported. Steam\'s '
                       '"Verify integrity of game files" puts the stock exe back.',
    'no-sbl-map': 'sbl\\rise_z.map is missing (the game\'s symbol map). Steam\'s "Verify integrity of game '
                  'files" puts it back.',
    'no-sbl-pdb': 'sbl\\rise.pdb is missing (the game\'s type database). Steam\'s "Verify integrity of game '
                  'files" puts it back.',
    'no-d3dgl-map': 'sbl\\d3dgl.map is missing (the renderer\'s symbol map). Steam\'s "Verify integrity of '
                    'game files" puts it back.',
    'no-rise2-ini': 'The game\'s settings file rise2.ini is missing. Start the game once from Steam, then '
                    'close it.',
}


def _steam_roots():
    """Steam's own folders, from the registry."""
    roots = []
    try:
        import winreg
    except ImportError:
        return roots
    for hive, key, name in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
                            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')):
        try:
            with winreg.OpenKey(hive, key) as k:
                roots.append(Path(winreg.QueryValueEx(k, name)[0]))
        except OSError:
            pass
    return roots


def steam_libraries():
    """Steam library folders: Steam's own folders and those in their steamapps\\libraryfolders.vdf."""
    libs = []
    for r in _steam_roots():
        libs.append(r)
        try:
            text = (r / 'steamapps' / 'libraryfolders.vdf').read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            libs.append(Path(m.group(1).replace('\\\\', '\\')))
    return libs


def find_game(arg=None):
    """The game folder and how it was found -> (Path|None, found_by): the argument, else RON_DIR (neither is
    checked), else the default Steam path, else any Steam library that has app 287450, else (None, 'none')."""
    if arg:
        return Path(arg), 'argument'
    if os.environ.get('RON_DIR'):
        return Path(os.environ['RON_DIR']), 'RON_DIR'
    if (Path(DEFAULT_GAME) / EXE_NAME).exists():
        return Path(DEFAULT_GAME), 'steam-default'
    for lib in steam_libraries():
        p = lib / 'steamapps' / 'common' / 'Rise of Nations'
        if (p / EXE_NAME).exists():
            return p, 'steam-library'
    return None, 'none'


def exe_variant(data, hashes=None):
    """'stock' or 'stock+4gb' for the exe's bytes, else None. An exe not in the table counts as 'stock+4gb'
    when it has the 4 GB flag and, with the flag and the PE CheckSum cleared, its hash is a 'stock' one: a
    tool that sets the flag may also write a checksum (the stock exe has 0)."""
    hashes = EXE_HASHES if hashes is None else hashes
    variant = hashes.get(hashlib.sha256(data).hexdigest())
    if variant or len(data) < 0x40:
        return variant
    pe = struct.unpack_from('<I', data, 0x3C)[0]          # e_lfanew: the PE header's offset
    if pe + 92 > len(data) or data[pe:pe + 4] != b'PE\0\0':
        return None
    flags = struct.unpack_from('<H', data, pe + 22)[0]    # FileHeader.Characteristics
    if not flags & LAA_FLAG:
        return None
    cleared = bytearray(data)
    struct.pack_into('<H', cleared, pe + 22, flags & ~LAA_FLAG)
    struct.pack_into('<I', cleared, pe + 88, 0)           # OptionalHeader.CheckSum
    return 'stock+4gb' if hashes.get(hashlib.sha256(cleared).hexdigest()) == 'stock' else None


def file_version(path):
    """The file version from a DLL's or exe's version resource, as '1.1.0' (a fourth part only when it is
    not 0), or None when it has none."""
    import ctypes
    from ctypes import wintypes
    ver = ctypes.WinDLL('version', use_last_error=True)
    ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(wintypes.UINT)]
    size = ver.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(str(path), 0, size, buf):
        return None
    p, n = ctypes.c_void_p(), wintypes.UINT()
    if not ver.VerQueryValueW(buf, '\\', ctypes.byref(p), ctypes.byref(n)) or n.value < 52:
        return None
    # VS_FIXEDFILEINFO: dwSignature, dwStrucVersion, dwFileVersionMS, dwFileVersionLS, ...
    sig, _, ms, ls = struct.unpack('<4I', ctypes.string_at(p.value, 16))
    if sig != 0xFEEF04BD:
        return None
    parts = [ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF]
    return '.'.join(str(x) for x in (parts if parts[3] else parts[:3]))


def _ini(path):
    """A Windows .ini file -> {(section, key): value}, both lower-case; the first value of a key wins.
    None when the file cannot be read."""
    try:
        text = Path(path).read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return None
    out, section = {}, ''
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] in ';#':
            continue
        if s.startswith('[') and s.endswith(']'):
            section = s[1:-1].strip().lower()
        elif '=' in s:
            k, v = s.split('=', 1)
            out.setdefault((section, k.strip().lower()), v.strip())
    return out


def _play_button(cam):
    """[qol] play_button of a ron_camera.ini read by _ini (None: no file), 1 when unset (RON Revived's default)."""
    try:
        return int((cam or {}).get(('qol', 'play_button'), '1'))
    except ValueError:
        return 1


def revived_winmm(game):
    """The older RON Revived build: a winmm.dll proxy straight in the game folder, with its ron_camera.ini beside
    it (no plugin loader) -> the DLL's path, else None. Only that pair counts: a winmm.dll alone may be another
    program's. The plugin loader loads no plugins while any winmm.dll is in the game folder."""
    dll = Path(game) / WINMM_DLL
    return dll if dll.is_file() and (Path(game) / CAMERA_INI).is_file() else None


def revived_info(game):
    """RON Revived -> {"kind", "version", "folder", "play_button"}, or None when it is not there.
    kind "winmm": the older build (revived_winmm); it wins over the plugin, since the loader then loads no
    plugins. Its version comes from the DLL's version resource (none known so far: None), folder is None (its
    files sit in the game folder) and play_button from <game>\\ron_camera.ini.
    kind "plugin": RON Revived as a loader plugin. The version and folder come from plugins\\RON Revived.ini;
    play_button from [qol] play_button in plugins\\<folder>\\ron_camera.ini.
    play_button is 1 when unset (RON Revived's own default)."""
    dll = revived_winmm(game)
    if dll is not None:
        try:
            version = file_version(dll)
        except OSError:
            version = None
        return {'kind': 'winmm', 'version': version, 'folder': None,
                'play_button': _play_button(_ini(Path(game) / CAMERA_INI))}
    plugins = Path(game) / 'plugins'
    ini = _ini(plugins / (REVIVED + '.ini'))
    if ini is None and not (plugins / (REVIVED + '.dll')).exists():
        return None
    ini = ini or {}

    def key(name):
        return ini.get(('plugin', name), ini.get(('', name)))
    folder = key('folder')
    cam = None
    if folder and Path(folder).name == folder and folder not in ('.', '..'):
        cam = _ini(plugins / folder / CAMERA_INI)
    return {'kind': 'plugin', 'version': key('version'), 'folder': folder, 'play_button': _play_button(cam)}


def loader_info(game):
    """The plugin loader (shfolder.dll in the game folder) -> {"version"}, or None when it is not there."""
    dll = Path(game) / LOADER_DLL
    if not dll.is_file():
        return None
    try:
        return {'version': file_version(dll)}
    except OSError:
        return {'version': None}


def user_dir():
    """The game's settings folder, %APPDATA%\\Microsoft Games\\Rise of Nations, read now."""
    appdata = os.environ.get('APPDATA') or str(Path.home() / 'AppData' / 'Roaming')
    return Path(appdata) / 'Microsoft Games' / 'Rise of Nations'


def check_game(game, found_by='argument'):
    """The report on a game folder: the exe and its variant, the sbl files, rise2.ini,
    RON Revived, the plugin loader, and the problems, each {"code", "text"}. "ok" is true when there are none.
    A folder that is missing gets only no-game; one without the exe only no-exe (it is not the game's)."""
    codes = []
    exe = {'present': False, 'variant': None, 'sha256': None}
    sbl = {name: False for name, _ in SBL_FILES}
    revived = loader = None
    game = Path(game) if game else None
    if game is None or not game.is_dir():
        codes.append('no-game')
    elif not (game / EXE_NAME).is_file():
        codes.append('no-exe')
    else:
        path = game / EXE_NAME
        data = path.read_bytes()
        exe = {'present': True, 'variant': exe_variant(data) or 'unsupported',
               'sha256': hashlib.sha256(data).hexdigest()}
        if exe['variant'] == 'unsupported':
            codes.append('exe-unsupported')
        for name, code in SBL_FILES:
            sbl[name] = (game / 'sbl' / name).is_file()
            if not sbl[name]:
                codes.append(code)
        revived = revived_info(game)
        loader = loader_info(game)
    settings_dir = user_dir()
    rise2 = (settings_dir / 'rise2.ini').is_file()
    if not rise2:
        codes.append('no-rise2-ini')
    return {'ok': not codes, 'game_dir': str(game) if game else None, 'found_by': found_by,
            'exe': exe, 'sbl': sbl, 'user_dir': str(settings_dir), 'rise2_ini': rise2,
            'revived': revived, 'loader': loader,
            'problems': [{'code': c, 'text': PROBLEM_TEXT[c]} for c in codes]}
