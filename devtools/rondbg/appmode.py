"""App mode: RoN-RV-Debugger's folders, names and version, the one place they live.

rondbg, the engine's upstream, keeps its state in %TEMP%\\rondbg and %LOCALAPPDATA%\\rondbg and finds the
RoN workspace by walking up from its own folder. This engine does neither: everything it writes goes under
one state folder, and the call sites that differ from upstream carry the comment "# app mode"
(engine/UPSTREAM.md). The RoN-RV-Debugger host sets the environment:

  RVDBG_APP=1        app mode
  RVDBG_STATE        the state folder; required in app mode, else (standalone rondbg)
                     %LOCALAPPDATA%\\rondbg\\state, apart from the app's
  RVDBG_VERSION      the program's version; else version.txt beside this file (the build writes it),
                     else 0.0.0-dev
  RVDBG_USER_SHOTS   the person's own screenshots; else <Pictures>\\RoN-RV-Debugger
  RVDBG_HTTP_PORT    the HTTP server's port (0 picks a free one); else the viewer's own default
  RVDBG_HTTP_SECRET  app mode: the secret every HTTP request must carry as X-Rvdbg-Secret
  RVDBG_PROGRAM_STARTED  when the program started (Unix seconds), so a restarted engine keeps it: the agent
                     readout counts from it (agentuse.py); else this engine's start

Standard library only: setup checks and tests load this file on its own.
"""
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

PRODUCT = 'RoN-RV-Debugger'
HERE = Path(__file__).resolve().parent
APP = os.environ.get('RVDBG_APP') == '1'


def standalone_state():
    """Standalone rondbg's default state folder, %LOCALAPPDATA%\\rondbg\\state (app mode: where the engine looks
    for a standalone rondbg that holds the engine slot, slot.py)."""
    local = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
    return Path(local) / 'rondbg' / 'state'


def _state_folder():
    """RVDBG_STATE; required in app mode, else standalone rondbg's default."""
    if os.environ.get('RVDBG_STATE'):
        return Path(os.environ['RVDBG_STATE'])
    if APP:
        raise SystemExit('error: RVDBG_STATE must name the state folder in app mode (RVDBG_APP=1)')
    return standalone_state()       # standalone rondbg: never the app's state folder


STATE = _state_folder()
STATE.mkdir(parents=True, exist_ok=True)


def state_path(*parts):
    """A path under the state folder."""
    return STATE.joinpath(*parts)


def _version():
    """RVDBG_VERSION, else version.txt beside this file, else 0.0.0-dev."""
    v = os.environ.get('RVDBG_VERSION', '').strip()
    if v:
        return v
    try:
        v = (HERE / 'version.txt').read_text(encoding='utf-8-sig').strip()
    except OSError:
        v = ''
    return v or '0.0.0-dev'


VERSION = _version()


def _program_started():
    """When the program started, in Unix seconds: RVDBG_PROGRAM_STARTED, else now (this engine's start)."""
    try:
        v = float(os.environ.get('RVDBG_PROGRAM_STARTED', '').strip())
        if v > 0:
            return v
    except ValueError:
        pass
    return time.time()


PROGRAM_STARTED = _program_started()
MUTEX = 'Local\\rvdbg-daemon'
PORT_FILE = STATE / 'port.json'


def _pictures():
    """The Pictures known folder (it follows OneDrive or a moved folder); ~\\Pictures if the shell says nothing."""
    try:
        import ctypes
        import uuid
        guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID('33E28130-4E1E-4676-835A-98395C3BC3BB').bytes_le)
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
            try:
                return Path(out.value)
            finally:
                ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:
        pass
    return Path.home() / 'Pictures'


def user_shots():
    """Where the person's own screenshots go, read now: RVDBG_USER_SHOTS, else <Pictures>\\RoN-RV-Debugger."""
    if os.environ.get('RVDBG_USER_SHOTS'):
        return Path(os.environ['RVDBG_USER_SHOTS'])
    return _pictures() / PRODUCT


USER_SHOTS = user_shots()


def http_port(default):
    """The HTTP server's port: RVDBG_HTTP_PORT (0 picks a free one), else default."""
    text = os.environ.get('RVDBG_HTTP_PORT', '').strip()
    if not text:
        return default
    try:
        port = int(text)
    except ValueError:
        port = -1
    if not 0 <= port <= 65535:
        raise SystemExit('error: RVDBG_HTTP_PORT must be a port number (0 picks a free one), not %r' % text)
    return port


def http_secret():
    """The secret every HTTP request must carry as X-Rvdbg-Secret: RVDBG_HTTP_SECRET in app mode, where only
    the host's proxy may reach the engine ('' when the host gave none: then every request is refused).
    None outside app mode, where the viewer's browser checks apply instead."""
    if not APP:
        return None
    return os.environ.get('RVDBG_HTTP_SECRET', '').strip()


TMP_MAX_AGE_S = 3600


def _stderr(line):
    """use_state_tmp's default log: one line to stderr."""
    print(line, file=sys.stderr, flush=True)


def use_state_tmp(log=_stderr, max_age_s=TMP_MAX_AGE_S):
    """Point TEMP and TMP at <state>\\tmp (unless the host already did), then delete its subfolders that have
    not changed for max_age_s. Frida unpacks its helpers there, about 15 MB a session, and leaves them
    behind while they are loaded. Each old folder is renamed before it is deleted: Windows refuses to
    rename a folder while a file in it is open, so a folder in use is kept whole and logged, never half
    deleted. Links and junctions are never followed. -> (removed, kept): folder names."""
    tmp = STATE / 'tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    if os.environ.get('TEMP') != str(tmp) or os.environ.get('TMP') != str(tmp):
        os.environ['TEMP'] = os.environ['TMP'] = str(tmp)
    now = time.time()
    removed, kept = [], []
    for p in sorted(tmp.iterdir()):
        try:
            if p.is_symlink() or p.is_junction() or not p.is_dir() or now - p.stat().st_mtime < max_age_s:
                continue
        except OSError:
            continue
        gone = tmp / ('deleting-' + secrets.token_hex(4))
        try:
            p.rename(gone)
        except PermissionError as e:
            kept.append(p.name)
            log('tmp: kept %s, still in use (%s)' % (p, e))
            continue
        except OSError as e:
            log('tmp: could not move %s aside (%s)' % (p, e))
            continue
        errors = []
        shutil.rmtree(gone, onexc=lambda _fn, path, exc: errors.append('%s: %s' % (path, exc)))
        if errors:
            kept.append(p.name)
            log('tmp: could not delete all of %s (now %s): %s' % (p.name, gone.name, errors[0]))
        else:
            removed.append(p.name)
    if removed:
        log('tmp: deleted %d old folder(s) in %s' % (len(removed), tmp))
    return removed, kept
