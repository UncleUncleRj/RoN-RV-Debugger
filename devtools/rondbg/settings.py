"""Test settings: INI edits that keep every other byte, backups with a crash-proof marker, run folders.

Settings files in %APPDATA%\\Microsoft Games\\Rise of Nations are ANSI with CRLF; edits work on bytes
(latin-1 round-trips every byte). The marker (restore.json) lists each backed-up file and is removed
only after a full restore, so Backup.recover() puts files back after a crash of the daemon or game.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

QUIET_RISE2 = {'Fullscreen': '0', 'Windowed Width': '1920', 'Windowed Height': '1080',     # 1080p
               'Sound Enabled': '0', 'SkipIntroMovies': '1'}
RISE2_SECTION = 'RISE OF NATIONS'
RECORD_DIR_KEY = 'RecordGameDirectory'    # rise.ini: the folder the game records into (You play: the run's)
DEFAULT_SIZE = '1920x1080'


def parse_size(text):
    """'1920x1080' -> (1920, 1080); a window between 800x600 and 3840x2160."""
    import re
    m = re.fullmatch(r'\s*(\d{3,4})\s*[xX*]\s*(\d{3,4})\s*', str(text or ''))
    if not m:
        raise ValueError('size must look like 1920x1080, got %r' % text)
    w, h = int(m.group(1)), int(m.group(2))
    if not (800 <= w <= 3840 and 600 <= h <= 2160):
        raise ValueError('size %dx%d is outside 800x600..3840x2160' % (w, h))
    return w, h


def _eol(text):
    """The text's line ending: CRLF whenever any CRLF is present (even beside bare LF lines) or there is no line
    break at all; LF only when every line break is a bare LF."""
    return '\r\n' if '\r\n' in text or '\n' not in text else '\n'


def get_ini(data, section, key):
    """The value of key in [section] of an ini's bytes (names compare without case), or None."""
    text = data.decode('latin-1')
    cur = None
    for line in re.split(r'\r?\n', text):
        s = line.strip()
        m = re.fullmatch(r'\[(.+)\]', s)
        if m:
            cur = m.group(1).strip().lower()
        elif cur == section.lower() and '=' in s and s.split('=', 1)[0].strip().lower() == key.lower():
            return s.split('=', 1)[1].strip()
    return None


def set_ini(data, section, key, value):
    """Set key=value in [section]; adds the key or the section if missing. Keeps other bytes."""
    text = data.decode('latin-1')
    eol = _eol(text)
    lines = text.split(eol)
    cur, sec_start, last_key = None, None, None
    for i, line in enumerate(lines):
        s = line.strip()
        m = re.fullmatch(r'\[(.+)\]', s)
        if m:
            if cur == section.lower():
                break
            cur = m.group(1).strip().lower()
            if cur == section.lower():
                sec_start, last_key = i, i
            continue
        if cur == section.lower() and s:
            last_key = i
            if '=' in s and s.split('=', 1)[0].strip().lower() == key.lower():
                lines[i] = line.split('=', 1)[0] + '=' + value
                return eol.join(lines).encode('latin-1')
    if sec_start is None:
        tail = '' if text.endswith(eol) or not text else eol
        return (text + tail + '[%s]%s%s=%s%s' % (section, eol, key, value, eol)).encode('latin-1')
    lines.insert(last_key + 1, '%s=%s' % (key, value))
    return eol.join(lines).encode('latin-1')


def del_ini(data, section, key):
    """Remove key from [section] (every line that sets it). Keeps other bytes."""
    text = data.decode('latin-1')
    eol = _eol(text)
    out, cur = [], None
    for line in text.split(eol):
        s = line.strip()
        m = re.fullmatch(r'\[(.+)\]', s)
        if m:
            cur = m.group(1).strip().lower()
        elif cur == section.lower() and '=' in s and s.split('=', 1)[0].strip().lower() == key.lower():
            continue
        out.append(line)
    return eol.join(out).encode('latin-1')


def ini_has_keys(data):
    """True when an ini holds any key=value line (sections and blank lines alone do not count)."""
    return any('=' in s and not s.startswith((';', '[')) for s in
               (ln.strip() for ln in re.split(r'\r?\n', data.decode('latin-1'))))


def ini_value(text):
    """text as set_ini takes it, for a file the game reads in the system's ANSI code page
    (GetPrivateProfileStringW on an ANSI file): the code page's bytes, carried as latin-1 characters.
    UnicodeEncodeError when the code page has no bytes for a character of it."""
    return text.encode('mbcs', 'strict').decode('latin-1')


def autostart(data, overrides=None):
    """[CONTROL] USEAUTOSTART=1, plus key=value overrides in the section USESECTION names."""
    data = set_ini(data, 'CONTROL', 'USEAUTOSTART', '1')
    section = get_ini(data, 'CONTROL', 'USESECTION') or 'DEFAULT'
    for k, v in (overrides or {}).items():
        data = set_ini(data, section, k, v)
    return data


class Backup:
    """Back up files of one folder before a run; restore them byte for byte afterwards.

    The marker names the run that owns it and, once known, the game's pid: a run restores only its own
    marker, and nothing restores while the game that marker belongs to is still running."""

    def __init__(self, folder, marker, store):
        self.folder, self.marker, self.store = Path(folder), Path(marker), Path(store)
        self.run = None
        self.written = {}                   # {file: the bytes write() last put there}

    def set_pid(self, pid):
        """Write the game's pid into this run's marker (refused when the marker is another run's)."""
        info = json.loads(self.marker.read_text(encoding='utf-8'))
        if info.get('run') != self.run:
            raise RuntimeError('the restore marker belongs to another run (%s)' % info.get('run'))
        info['pid'] = pid
        tmp = self.marker.with_suffix('.part')
        tmp.write_text(json.dumps(info), encoding='utf-8')
        tmp.replace(self.marker)

    @staticmethod
    def marker_info(marker):
        """A marker's contents, or None when it is missing or unreadable."""
        try:
            return json.loads(Path(marker).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    def save(self, names, run=None, keys=None):
        """names: files restored byte for byte. keys: {file: (section, [key, ...])}, files of which only those
        keys are put back as they were (or removed if they were not there): the rest stays as the game or the
        person left it (You play: their own settings)."""
        if self.marker.exists():
            raise RuntimeError('an earlier run was never restored; run "restore" first (%s)' % self.marker)
        self.store.mkdir(parents=True, exist_ok=True)
        entries = {}
        for n in names:
            src = self.folder / n
            if src.exists():
                dst = self.store / n
                shutil.copy2(src, dst)
                entries[n] = str(dst)
            else:
                entries[n] = None           # did not exist: restore removes it
        keyed = {}
        for n, (section, key_names) in (keys or {}).items():
            src = self.folder / n
            data = src.read_bytes() if src.exists() else b''
            keyed[n] = {'section': section, 'existed': src.exists(),
                        'keys': {k: get_ini(data, section, k) for k in key_names}}
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.marker.with_suffix('.part')
        tmp.write_text(json.dumps({'folder': str(self.folder), 'files': entries, 'keys': keyed, 'run': run,
                                   'pid': None, 'time': datetime.datetime.now().isoformat(timespec='seconds')}),
                       encoding='utf-8')
        tmp.replace(self.marker)
        self.run = run
        return entries

    def restore(self, is_running=None):
        """Restore this run's marker only (another run's marker is left alone)."""
        return Backup.recover(self.marker, expect_run=self.run, is_running=is_running)

    @staticmethod
    def recover(marker, expect_run=None, is_running=None):
        """Restore everything a marker lists, then delete the marker. [] if there is none, or if it
        belongs to a run other than expect_run. Raises if is_running(pid) says the marker's game runs."""
        marker = Path(marker)
        if not marker.exists():
            return []
        info = json.loads(marker.read_text(encoding='utf-8'))
        if expect_run is not None and info.get('run') != expect_run:
            return []
        pid = info.get('pid')
        if pid and is_running and is_running(pid):
            raise RuntimeError('the game started for run %s (pid %d) is still running on the test settings; '
                               'stop it first ("restore --kill" ends it, then restores)' % (info.get('run'), pid))
        folder = Path(info['folder'])
        done = []
        for n, backup in info['files'].items():
            dst = folder / n
            if backup is None:
                if dst.exists():
                    dst.unlink()
                done.append(n + ' (removed)')
            else:
                shutil.copy2(backup, dst)
                done.append(n)
        for n, spec in (info.get('keys') or {}).items():
            dst = folder / n
            if not dst.exists():
                continue                    # nothing of ours left in it
            data = dst.read_bytes()
            for k, v in spec['keys'].items():
                data = del_ini(data, spec['section'], k) if v is None else set_ini(data, spec['section'], k, v)
            if not spec.get('existed') and not ini_has_keys(data):
                dst.unlink()
                done.append(n + ' (removed)')
            else:
                dst.write_bytes(data)
                done.append('%s (%s put back)' % (n, ', '.join(spec['keys'])))
        marker.unlink()
        return done

    def write(self, name, data):
        """Write a file of the backed-up folder."""
        (self.folder / name).write_bytes(data)
        self.written[name] = bytes(data)

    def ours(self, name):
        """The bytes this run left in a file before the game ran: what write() put there, else the backed-up
        original (None when the file did not exist). The file differs from them once the game rewrote it."""
        if name in self.written:
            return self.written[name]
        try:
            info = json.loads(self.marker.read_text(encoding='utf-8'))
            src = (info.get('files') or {}).get(name)
            return Path(src).read_bytes() if src else None
        except (OSError, ValueError):
            return None


# -- coexistence with rondbg (one way: rondbg cannot see this engine) --------------------------------
RONDBG_OWNS = "Another rondbg engine owns the game's settings (its marker names a running game). Stop it first."


def _registry_temp_dirs():
    """TEMP and TMP from HKCU\\Environment, expanded: the temporary folder a program started from Explorer or a
    shell gets."""
    out = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as k:
            for name in ('TEMP', 'TMP'):
                try:
                    out.append(os.path.expandvars(winreg.QueryValueEx(k, name)[0]))
                except OSError:
                    pass
    except (ImportError, OSError):
        pass
    return out


def user_temp_dirs(exclude=None):
    """The folders whose rondbg\\ subfolder upstream rondbg may use for its state (%TEMP%\\rondbg of the shell
    that started it): this process's TEMP and TMP unless they lie in `exclude` (the engine's state folder, where
    the host points them), HKCU\\Environment's TEMP and TMP, and %LOCALAPPDATA%\\Temp, Windows' default."""
    candidates = [os.environ.get('TEMP'), os.environ.get('TMP')] + _registry_temp_dirs()
    if os.environ.get('LOCALAPPDATA'):
        candidates.append(os.path.join(os.environ['LOCALAPPDATA'], 'Temp'))
    skip = os.path.normcase(os.path.abspath(exclude)) if exclude else None
    out, seen = [], set()
    for c in candidates:
        if not c:
            continue
        key = os.path.normcase(os.path.abspath(c))
        if key in seen or (skip and (key == skip or key.startswith(skip.rstrip('\\/') + os.sep))):
            continue
        seen.add(key)
        out.append(Path(c))
    return out


def rondbg_owner(is_alive, exclude=None):
    """Upstream rondbg's restore marker (rondbg\\restore.json) whose pid is a live process -> (marker, pid), else
    None. A marker without a pid, with a dead one, or unreadable owns nothing."""
    for d in user_temp_dirs(exclude):
        marker = d / 'rondbg' / 'restore.json'
        info = Backup.marker_info(marker)
        pid = info.get('pid') if isinstance(info, dict) else None
        if type(pid) is int and pid > 0 and is_alive(pid):
            return marker, pid
    return None


def listing(folder, hash_limit=1 << 20):
    """{relative path: (size, mtime_ns, sha256 or None for big files)}"""
    folder = Path(folder)
    out = {}
    for root, _dirs, files in os.walk(folder):
        for f in files:
            p = Path(root) / f
            try:
                st = p.stat()
            except OSError:
                continue
            h = None
            if st.st_size <= hash_limit:
                try:
                    h = hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    pass
            out[str(p.relative_to(folder))] = (st.st_size, st.st_mtime_ns, h)
    return out


def diff(before, after):
    """Two listing() results -> (added, changed, removed) paths, sorted. A file changed when its size or hash
    differs, or, for a file too big to hash, its mtime."""
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(k for k in set(before) & set(after)
                     if before[k][0] != after[k][0] or before[k][2] != after[k][2]
                     or (before[k][2] is None and before[k][1] != after[k][1]))
    return added, changed, removed


def new_run_dir(root, today=None):
    """Make the next run folder under root, <yyyy-mm-dd>-<nnn> (one past today's highest number) -> its path."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    day = (today or datetime.date.today()).isoformat()
    n = 1
    for p in root.glob(day + '-*'):
        m = re.fullmatch(re.escape(day) + r'-(\d{3})', p.name)
        if m:
            n = max(n, int(m.group(1)) + 1)
    d = root / ('%s-%03d' % (day, n))
    d.mkdir()
    return d
