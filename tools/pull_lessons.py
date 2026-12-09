r"""Pull the lessons and tips written in the agent's workspace into the agent template (agent\).

    python -P -E tools/pull_lessons.py [--workspace DIR] [--check]

The person teaches the agent in the window's Talk box (`learn ...`, `correction ...`), and the agent writes those
lessons, and its own `symptom -> fix` tips, into the workspace's ronplay.md. They are dev notes for teaching the agent
to play (user, 2026-12-09), so they belong in agent\ronplay.md, which every build ships. For each file that
agent\manifest.json lists under "merged":

- The added lines are the workspace's lines that are not in the template the program last wrote there
  (<workspace>\.rvdbg\base\<file>, written by the host at each start), not in agent\<file>, and not pulled before
  (<workspace>\.rvdbg\pulled\<file>.txt). Headings and blank lines never count. Each goes to the end of its section
  (its `## ` heading) in agent\<file>; a section agent\<file> lacks is added at the end.
- A line pulled before that agent\<file> no longer holds was deleted or reworded there on purpose: it leaves the
  workspace's copy too, so the agent stops following it (kept in <workspace>\.rvdbg\removed\<file>.txt).

The program's start does the same merge the other way (src\RoNRVDebugger\Setup\NotesMerge.cs): the template plus the
workspace's added lines. Both follow tests\build\notes_merge_cases.json.

--workspace: default the program's setting (workspaceDir in %LOCALAPPDATA%\RoN-RV-Debugger\settings.json), else
Documents\RoN-RV-Debugger. --check writes nothing. Pull in a task worktree off main's latest commit and merge it at
once: a pull on a branch that is dropped later would remove nothing, but the lines would wait in the workspace only.
Standard library only. Exit 0 with a summary; 1 with --check when something waits; 2 with one error: line.
"""
import argparse
import datetime
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _key(line):
    """A line as the merge compares it: without trailing white space (and without its CR)."""
    return line.rstrip()


def _structure(key):
    """Headings and blank lines: the file's shape, never an added line."""
    return not key or key.lstrip().startswith('#')


def _sections(lines):
    """Each line's section: the key of the last `## ` heading at or above it ('' before the first)."""
    out, current = [], ''
    for line in lines:
        k = _key(line)
        if k.startswith('## '):
            current = k
        out.append(current)
    return out


def added_lines(target, workspace, base=None, skip=()):
    """(section, line) for each workspace line that neither the target, the base nor skip holds, in the workspace's
    order, each once."""
    known = {_key(line) for line in target} | set(skip)
    if base is not None:
        known |= {_key(line) for line in base}
    out, seen = [], set()
    for line, section in zip(workspace, _sections(workspace)):
        k = _key(line)
        if _structure(k) or k in known or k in seen:
            continue
        seen.add(k)
        out.append((section, k))
    return out


def _span(lines, section):
    """(start, end) of a section's lines in lines: its heading up to the next `## ` heading; '' is the part before the
    first heading. None when lines have no such heading."""
    headings = [i for i, line in enumerate(lines) if _key(line).startswith('## ')]
    if section == '':
        return 0, (headings[0] if headings else len(lines))
    for n, i in enumerate(headings):
        if _key(lines[i]) == section:
            return i, (headings[n + 1] if n + 1 < len(headings) else len(lines))
    return None


def insert(target, added):
    """target's lines with each added line at the end of its section (after its last non-blank line); a section the
    target lacks goes at the end, after a blank line."""
    lines = list(target)
    for section in dict.fromkeys(s for s, _ in added):
        new = [line for s, line in added if s == section]
        span = _span(lines, section)
        if span is None:
            if lines and _key(lines[-1]):
                lines.append('')
            lines += [section] + new
            continue
        start, end = span
        at = end        # back over trailing blank lines; a heading's own line is not blank, so it stays above
        while at > start and not _key(lines[at - 1]):
            at -= 1
        lines[at:at] = new
    return lines


def split(text):
    """(lines without their endings, the newline the text uses, whether it ends with one)."""
    newline = '\r\n' if '\r\n' in text else '\n'
    final = text.endswith('\n')
    lines = text.split('\n')
    if final:
        lines.pop()
    return [line[:-1] if line.endswith('\r') else line for line in lines], newline, final


def merge(target_text, workspace_text, base_text=None, skip=()):
    """(the target with the workspace's added lines, those (section, line) pairs). No added line: the target as it is."""
    target, newline, final = split(target_text)
    base = None if base_text is None else split(base_text)[0]
    added = added_lines(target, split(workspace_text)[0], base, skip)
    if not added:
        return target_text, []
    return newline.join(insert(target, added)) + (newline if final else ''), added


def default_workspace():
    """The program's workspaceDir setting, else Documents\\RoN-RV-Debugger."""
    local = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData' / 'Local')
    try:
        settings = json.loads((Path(local) / 'RoN-RV-Debugger' / 'settings.json').read_text(encoding='utf-8'))
        if isinstance(settings, dict) and isinstance(settings.get('workspaceDir'), str) and settings['workspaceDir']:
            return Path(settings['workspaceDir'])
    except (OSError, ValueError):
        pass
    return Path.home() / 'Documents' / 'RoN-RV-Debugger'


def _read(path):
    return path.read_bytes().decode('utf-8') if path.is_file() else None


def _write(path, text):
    """Written whole (a temporary file, then a move), so a reader never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.pull-tmp')
    tmp.write_bytes(text.encode('utf-8'))
    os.replace(tmp, path)


def pull(template_dir, workspace, rel, write=True):
    """Pull one merged file. Returns (added (section, line) pairs, lines removed from the workspace's copy)."""
    mine, ours = workspace / rel, template_dir / rel
    if not mine.is_file():
        return [], []
    state = workspace / '.rvdbg'
    pulled_file = state / 'pulled' / (rel + '.txt')
    pulled = [k for k in (split(_read(pulled_file) or '')[0]) if k]
    target_text = _read(ours)
    target_keys = {_key(line) for line in split(target_text)[0]}

    gone = {k for k in pulled if k not in target_keys}     # deleted or reworded in agent\ on purpose
    ws_text = _read(mine)
    ws_lines, ws_newline, ws_final = split(ws_text)
    removed = [line for line in ws_lines if _key(line) in gone]
    if removed:
        ws_lines = [line for line in ws_lines if _key(line) not in gone]
        ws_text = ws_newline.join(ws_lines) + (ws_newline if ws_final else '')

    base_file = state / 'base' / rel
    base_text = _read(base_file)
    merged, added = merge(target_text, ws_text, base_text, [k for k in pulled if k not in gone])
    if write:
        if base_text is None:
            # A workspace the program has not merged yet (from before merged files): agent\<file> before this pull
            # stands for the template it came from, so a line edited there later is not pulled back. The program's
            # next start writes the real one.
            _write(base_file, target_text)
        if added:
            _write(ours, merged)
        if removed:
            log = state / 'removed' / (rel + '.txt')
            stamp = datetime.datetime.now().isoformat(timespec='seconds')
            _write(log, (_read(log) or '') + ''.join('%s %s\n' % (stamp, line) for line in removed))
            _write(mine, ws_text)
        keep = [k for k in pulled if k not in gone] + [line for _, line in added]
        if added or gone:
            _write(pulled_file, ''.join(k + '\n' for k in keep))
    return added, removed


def merged_files(template_dir):
    manifest = json.loads((template_dir / 'manifest.json').read_text(encoding='utf-8'))
    files = manifest.get('merged', [])
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise ValueError('agent\\manifest.json: merged must list paths')
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description='Pull the workspace\'s lessons and tips into agent\\.')
    ap.add_argument('--workspace', type=Path, help='the agent\'s workspace (default: the program\'s setting)')
    ap.add_argument('--template', type=Path, default=REPO / 'agent', help=argparse.SUPPRESS)
    ap.add_argument('--check', action='store_true', help='write nothing; exit 1 when something waits')
    a = ap.parse_args(argv)
    workspace = a.workspace or default_workspace()
    try:
        files = merged_files(a.template)
    except (OSError, ValueError) as e:
        print('error: %s' % e)
        return 2
    if not workspace.is_dir():
        print('no workspace at %s: nothing to pull' % workspace)
        return 0
    waiting = 0
    for rel in files:
        try:
            added, removed = pull(a.template, workspace, rel, write=not a.check)
        except (OSError, UnicodeDecodeError) as e:
            print('error: %s: %s' % (rel, e))
            return 2
        waiting += len(added) + len(removed)
        sections = {}
        for section, _ in added:
            sections[section or '(top)'] = sections.get(section or '(top)', 0) + 1
        verb = ('%d to pull' if a.check else 'pulled %d') % len(added)
        where = ', '.join('%s %d' % (s.lstrip('# ').split(' (')[0], n) for s, n in sections.items())
        print('%s: %s%s; %s from the workspace' % (rel, verb, ' (%s)' % where if where else '',
                                                   ('%d to remove' if a.check else 'removed %d') % len(removed)))
        for _, line in added[:3]:
            print('  + ' + line[:110])
        for line in removed[:3]:
            print('  - ' + line[:110])
    return 1 if a.check and waiting else 0


if __name__ == '__main__':
    sys.exit(main())
