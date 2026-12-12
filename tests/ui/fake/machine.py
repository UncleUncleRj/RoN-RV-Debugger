"""The fake PC the host sees: its folders, Claude Code, the mark keys, the setup's game check (the three
answers of /host/setup/game) and the text the fake terminal shows."""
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


def game_check_ok():
    """The game check with everything in place: the stock exe with the 4 GB flag, the symbols, rise2.ini,
    RON Revived and the loader."""
    return {'ok': True, 'game_dir': GAME_DIR, 'found_by': 'steam-default',
            'exe': {'present': True, 'variant': 'stock+4gb', 'sha256': '7c1e' + '0' * 56 + '9f2a'},
            'sbl': {'rise_z.map': True, 'rise.pdb': True, 'd3dgl.map': True},
            'user_dir': USER + '\\AppData\\Roaming\\Microsoft Games\\Rise of Nations', 'rise2_ini': True,
            'revived': {'version': '2026.11.30', 'folder': 'RON Revived', 'play_button': 1},
            'loader': {'version': '1.1.0'}, 'problems': []}


def game_check_problems():
    """The game check of the setup-problems scenario: an unsupported exe, no rise.pdb, no rise2.ini."""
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


def game_check_missing(d):
    """The game check of folder d, which holds no Rise of Nations."""
    return {'ok': False, 'game_dir': d, 'found_by': 'argument', 'exe': {'present': False, 'variant': None,
                                                                         'sha256': None},
            'sbl': {'rise_z.map': False, 'rise.pdb': False, 'd3dgl.map': False}, 'user_dir': None,
            'rise2_ini': False, 'revived': None, 'loader': None,
            'problems': [{'code': 'no-game', 'text': 'No Rise of Nations in that folder.'}]}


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
