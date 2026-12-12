"""The RoN: Revived switch (docs/revived-switch.md): RON Revived on or off for the next start, in the plugin
loader's own list, <game>\\plugins\\load-order.txt (a leading - turns a plugin off; the loader reads it at each
start and writes it only then and from its own in-game Plugins panel), and the goodbye said in the chat before a
multiplayer game is closed for the change.

Only the line of RON Revived's plugin id changes; comments, the other lines, their order, the BOM and the line
endings stay. The person alone flips it (the window's route; the agent has no tool for it)."""
import os
import re
from pathlib import Path

import gamefind
import installed
import mods
from gametext import CHAT_MAX

GOODBYE = ('RoN: Revived Debugger - Sorry! I had to force exit the game. This could be to change a setting, to fix '
           'a bug, or some other reason. A human likely chose to do this. Take care!')
# the header line the loader itself writes at the top of load-order.txt
HEADER = '# Load order: top loads first; the lowest plugin wins. A leading - turns a plugin off.'
ORDER = 'load-order.txt'
NO_LOADER = 'The plugin loader (shfolder.dll) is not installed'
WINMM = 'The older RON Revived build (winmm.dll) has no on/off switch'
_BOM = '﻿'                         # the byte-order mark, as the decoded text holds it


def plugin_id(game_dir):
    """The id (DLL stem) of RON Revived's plugin in <game>\\plugins\\: the DLL whose same-name .ini names RON Revived
    ([Plugin] Name), else "RON Revived" when its DLL is there; None when it is not installed as a plugin."""
    plugins = Path(game_dir) / 'plugins'
    try:
        dlls = sorted(p for p in plugins.iterdir() if p.is_file() and p.suffix.lower() == '.dll')
    except OSError:
        dlls = []
    want = gamefind.REVIVED.lower()
    for dll in dlls:
        ini = gamefind._ini(plugins / (dll.stem + '.ini'))
        if ini and (ini.get(('plugin', 'name')) or ini.get(('', 'name')) or '').strip().lower() == want:
            return dll.stem
    return gamefind.REVIVED if (plugins / (gamefind.REVIVED + '.dll')).is_file() else None


def _key(line):
    """The plugin a load-order.txt line lists (lower case, without its leading -); None for a blank or comment
    line."""
    s = line.strip()
    if not s or s.startswith('#'):
        return None
    return s.lstrip('-').strip().lower()


def edit_order(text, plugin, on):
    """load-order.txt's text with `plugin` turned on or off: its first listed line gets or loses the leading -
    (its own spelling kept; a later duplicate is left, as the loader ignores it); not listed and off: -<plugin> is
    added at the bottom (on needs nothing: the loader appends a found plugin turned on). The text's own line ending
    is kept (CRLF when it has none)."""
    match = re.search(r'\r\n|\n', text)
    newline = match.group(0) if match else '\r\n'
    lines = text.splitlines(keepends=True)
    want = plugin.strip().lower()
    for i, line in enumerate(lines):
        bare = line.lstrip(_BOM) if i == 0 else line
        if _key(bare) != want:
            continue
        body = bare.rstrip('\r\n')
        end = bare[len(body):]
        name = body.strip().lstrip('-').strip()
        lines[i] = (line[:len(line) - len(bare)]) + ('' if on else '-') + name + end
        return ''.join(lines)
    if on:
        return text
    if text and not text.endswith(('\n', '\r')):
        text += newline
    return text + '-' + plugin + newline


def state(game_dir):
    """The switch's state -> {'installed', 'available', 'reason', 'plugin', 'on', 'version'}. installed: RON Revived
    is here, as a plugin or as the older winmm.dll build; available: the switch works (a plugin, and the loader
    installed); reason: why it does not; on: the setting the next start uses (not listed counts as on); version: the
    installed one (the plugin's .ini, the winmm build's version resource; None when unknown), which the window shows
    on the switch while no game runs."""
    game = Path(game_dir)
    winmm = gamefind.revived_winmm(game)
    if winmm is not None:
        try:
            version = gamefind.file_version(winmm)
        except OSError:
            version = None
        return {'installed': True, 'available': False, 'reason': WINMM, 'plugin': None, 'on': None,
                'version': version}
    plugin = plugin_id(game)
    if plugin is None:
        return {'installed': False, 'available': False, 'reason': None, 'plugin': None, 'on': None, 'version': None}
    on = installed._load_order(game / 'plugins').get(plugin.lower(), (None, True))[1]
    version = mods.plugin_meta(game / 'plugins', plugin)['version']
    if not (game / gamefind.LOADER_DLL).is_file():
        return {'installed': True, 'available': False, 'reason': NO_LOADER, 'plugin': plugin, 'on': on,
                'version': version}
    return {'installed': True, 'available': True, 'reason': None, 'plugin': plugin, 'on': on, 'version': version}


def set_on(game_dir, on):
    """Turn RON Revived on or off in load-order.txt -> {'plugin', 'on', 'changed'}; RuntimeError(reason) when the
    switch does not work here. Written through a temporary file swapped in; nothing is written when the file
    already says so."""
    on = bool(on)
    switch = state(game_dir)
    if not switch['available']:
        raise RuntimeError(switch['reason'] or 'RON Revived is not installed as a plugin')
    path = Path(game_dir) / 'plugins' / ORDER
    try:
        old = path.read_bytes().decode('utf-8', errors='replace')
    except FileNotFoundError:
        old = None
    new = edit_order(old if old is not None else HEADER + '\r\n', switch['plugin'], on)
    if old is None and not on:
        pass                                # a new file: the loader's header and the line
    elif old is None or new == old:
        return {'plugin': switch['plugin'], 'on': on, 'changed': False}
    tmp = path.with_name(ORDER + '.tmp')
    tmp.write_bytes(new.encode('utf-8'))
    os.replace(tmp, path)
    return {'plugin': switch['plugin'], 'on': on, 'changed': True}


def _pack(pieces, limit, sep=' '):
    """The pieces joined by sep into as few lines of at most limit characters as their order allows (a piece
    longer than limit is a line of its own)."""
    out, line = [], ''
    for p in pieces:
        if not line:
            line = p
        elif len(line) + len(sep) + len(p) <= limit:
            line += sep + p
        else:
            out.append(line)
            line = p
    if line:
        out.append(line)
    return out


def goodbye_lines(text, limit=CHAT_MAX):
    """The goodbye as chat lines of at most `limit` characters: whitespace collapsed, whole sentences packed
    together, a longer sentence packed by words, a longer word cut. [] for no text."""
    text = ' '.join(str(text or '').split())
    if not text:
        return []
    pieces = []
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if len(sentence) <= limit:
            pieces.append(sentence)
            continue
        words = []
        for w in sentence.split(' '):
            words += [w[i:i + limit] for i in range(0, len(w), limit)]
        pieces += _pack(words, limit)
    return _pack(pieces, limit)

GOODBYE_GAP_S = 2.0      # after the goodbye's last line, before the game is closed: time for it to go out
GOODBYE_RETRY_S = 10.0   # a line the game's flood check holds back is tried again each second for this long
