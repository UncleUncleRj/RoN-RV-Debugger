"""The host routes (/host/*) of the viewer page in a browser, answered by the engine itself.

In the app the C# host answers them (src/RoNRVDebugger/Server/HostServer.cs), with the same shapes. Standalone rondbg
has no host, so it answers only what the page needs without one: what it is (/host/info), the page's choices
(/host/prefs) and opening its own folders in Explorer (/host/open). The page hides the rest: the setup, updates, the
agent's terminal, the mark keys and the program's settings.
"""
import json
import os
from pathlib import Path

import appmode

PREFIX = '/host/'
PREFS_FILE = 'viewer-prefs.json'
PREFS_MAX = 65536               # as the app's host allows
NOT_HERE = {'error': 'only the RoN-RV-Debugger program does this'}


def info():
    """/host/info: the engine answers, so it runs; no agent, setup or update of its own."""
    return {'version': appmode.VERSION, 'build': None, 'mode': 'standalone',
            'engine': {'state': 'running', 'error': None}, 'setupDone': True, 'agent': {'state': 'none'},
            'askModel': False, 'update': None}


def load_prefs():
    """The page's saved choices, {} when there are none or the file does not read."""
    try:
        prefs = json.loads(appmode.state_path(PREFS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return prefs if isinstance(prefs, dict) else {}


def save_prefs(prefs):
    path = appmode.state_path(PREFS_FILE)
    part = path.with_suffix('.part')
    part.write_text(json.dumps(prefs, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(part, path)


def _folder_inside(path, parent, what):
    """The folder `path` names when it is a real one directly inside `parent`, else ValueError."""
    given = Path(path) if isinstance(path, str) else Path()
    if not given.is_absolute() or '..' in given.parts:
        raise ValueError('path must be the full path of %s' % what)
    if os.path.normcase(given.parent) != os.path.normcase(parent):
        raise ValueError('path is not %s' % what)
    if not given.is_dir() or given.is_symlink() or given.is_junction():
        raise ValueError('%s does not exist' % given)
    return given


def folder(what, path=None):
    """The folder /host/open opens for `what`; ValueError says why there is none."""
    import common               # finds the game folder when imported, so not at the top
    runs = common.runs_root()
    if what == 'run':
        return _folder_inside(path, runs, 'a run folder')
    if what == 'incident':
        incidents = Path(path).parent if isinstance(path, str) else Path()
        if incidents.name.lower() != 'incidents':
            raise ValueError('path is not an incident folder')
        _folder_inside(str(incidents.parent), runs, 'a run folder')
        return _folder_inside(path, incidents, 'an incident folder')
    own = {'logs': appmode.STATE, 'shots': appmode.user_shots(), 'runs': runs}.get(what)
    if own is None:
        raise ValueError('what must be runs, run, incident, logs or shots')
    own.mkdir(parents=True, exist_ok=True)
    return own


def get(path):
    """(status, JSON) of a GET."""
    if path == '/host/info':
        return 200, info()
    if path == '/host/prefs':
        return 200, load_prefs()
    return 404, NOT_HERE


def write(method, path, body):
    """(status, JSON) of a POST or PUT; body is the parsed JSON, None when it was not JSON."""
    if (method, path) == ('PUT', '/host/prefs'):
        if not isinstance(body, dict):
            return 400, {'error': 'prefs must be a JSON object'}
        try:
            save_prefs(body)
        except OSError as e:
            return 500, {'error': 'not saved: %s' % e}
        return 200, body
    if (method, path) == ('POST', '/host/open'):
        body = body if isinstance(body, dict) else {}
        try:
            os.startfile(folder(body.get('what'), body.get('path')))
        except ValueError as e:
            return 400, {'error': str(e)}
        except OSError as e:
            return 500, {'error': 'Explorer did not open it: %s' % e}
        return 200, {'ok': True}
    return 404, NOT_HERE
