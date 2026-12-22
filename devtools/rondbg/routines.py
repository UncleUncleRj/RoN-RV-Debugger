"""Routines and notes: what a Code Mode program keeps between sessions.

A routine is a TypeScript program saved under a name (`<folder>/routines/<name>.ts`); its first two lines are
`// saved:` and `// description:` and the rest is the code, so the folder alone holds everything and `index.toon`
is only a readable listing made from it. Notes are one JSON object, `<folder>/notes.json`. Every write goes to a
temporary file first and replaces the old one in a single step, so a crash leaves the old file whole.
"""
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

import toon

NAME_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,47}')
_SAVED = '// saved: '
_DESC = '// description: '


def check_name(name):
    """The routine name, or ValueError when it is not one."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError('a routine name is 1-48 characters: a-z, 0-9, _ and -, starting with a letter or digit')
    return name


def _write_atomic(path, text):
    """Write text next to `path`, then replace `path` with it; the temporary file never outlives a failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


class Store:
    def __init__(self, folder):
        self.folder = Path(folder)
        self._lock = threading.Lock()

    def _file(self, name):
        return self.folder / 'routines' / (check_name(name) + '.ts')

    @staticmethod
    def _parse(name, text):
        saved, _, rest = text.partition('\n')
        desc, _, code = rest.partition('\n')
        if not (saved.startswith(_SAVED) and desc.startswith(_DESC)):
            raise RuntimeError('the saved routine %s is damaged' % name)
        return {'name': name, 'description': desc[len(_DESC):], 'code': code, 'saved': saved[len(_SAVED):]}

    def _all(self):
        out = []
        for f in sorted((self.folder / 'routines').glob('*.ts')):
            if NAME_RE.fullmatch(f.stem):
                out.append(self._parse(f.stem, f.read_text(encoding='utf-8', newline='')))
        return out

    def save(self, name, code, description=''):
        """Save (or replace) a routine -> {name, description, saved}."""
        f = self._file(name)
        if not isinstance(code, str) or not code.strip():
            raise ValueError('a routine needs its program text (code)')
        if not isinstance(description, str):
            raise ValueError('the description must be text')
        desc = ' '.join(description.split())
        saved = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        with self._lock:
            _write_atomic(f, '%s%s\n%s%s\n%s' % (_SAVED, saved, _DESC, desc, code))
            self._write_index()
        return {'name': name, 'description': desc, 'saved': saved}

    def get(self, name):
        """-> {name, description, code, saved}; KeyError when there is no such routine."""
        f = self._file(name)
        with self._lock:
            if not f.is_file():
                raise KeyError('no saved routine named %s' % name)
            return self._parse(name, f.read_text(encoding='utf-8', newline=''))

    def list(self):
        """Every routine as {name, description, saved}, without the code."""
        with self._lock:
            return [{k: r[k] for k in ('name', 'description', 'saved')} for r in self._all()]

    def remove(self, name):
        """True when the routine existed."""
        f = self._file(name)
        with self._lock:
            if not f.is_file():
                return False
            f.unlink()
            self._write_index()
            return True

    def _write_index(self):
        rows = [{k: r[k] for k in ('name', 'description', 'saved')} for r in self._all()]
        _write_atomic(self.folder / 'routines' / 'index.toon', toon.encode(rows) + '\n')

    def _notes(self):
        f = self.folder / 'notes.json'
        if not f.is_file():
            return {}
        try:
            return json.loads(f.read_text(encoding='utf-8'))
        except ValueError as e:
            raise RuntimeError('the notes file is damaged: %s' % e) from e

    def note_get(self, key):
        """The note's value, or None when there is none."""
        with self._lock:
            return self._notes().get(self._key(key))

    def note_set(self, key, value):
        """Keep value (anything JSON can hold) under key."""
        self._key(key)
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as e:
            raise ValueError('a note value must be JSON (text, numbers, true/false, null, lists, objects): %s' % e)
        with self._lock:
            notes = self._notes()
            notes[key] = value
            _write_atomic(self.folder / 'notes.json', json.dumps(notes, ensure_ascii=False, indent=1))

    @staticmethod
    def _key(key):
        if not isinstance(key, str) or not key:
            raise ValueError('a note key is non-empty text')
        return key
