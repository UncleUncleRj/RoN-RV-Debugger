"""The agent's Claude Code session in the window: the model it runs on and the tokens the session has used (app mode).

Claude Code writes each session to a transcript, one JSON object a line (<config>\\projects\\<folder>\\<session>.jsonl),
and its subagents' to <session>\\subagents\\*.jsonl beside it. Each reply of the model is an "assistant" line with
message.model and message.usage: input_tokens, cache_creation_input_tokens (cache writes), cache_read_input_tokens
(cache reads) and output_tokens. A reply in several parts (thinking, text, tool calls) is written as several lines
with the same message.id and its usage repeated, the last the complete one, so a reply counts once, by its id, with
the last usage seen. Lines of model "<synthetic>" (Claude Code's own notices) cost nothing and are left out.

The session's hooks (session-settings.json: SessionStart, Notification) run rvdbg agent-event, which passes the
hook's transcript_path and session_id; the engine keeps them in agent-session.json in its state folder (a restarted
engine finds the session again) and reads the transcripts as they grow, on a thread of its own. /clear starts a new
session, and the window then counts that one.

The count starts when the program started (since, RVDBG_PROGRAM_STARTED; appmode.PROGRAM_STARTED): replies written
before it, by the line's timestamp, are left out, so a session that ran before the program opened (resumed, or one
outside the program that drives the engine) shows only what it used since. A line without a timestamp counts.
"""
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

POLL_S = 1.5                    # how often the transcripts are read for new lines
READ_CAP = 8 * 1024 * 1024      # at most this much of one file a pass (a long transcript is caught up over passes)
KEYS = ('input', 'cache_write', 'cache_read', 'output')
_FIELDS = {'input': 'input_tokens', 'cache_write': 'cache_creation_input_tokens',
           'cache_read': 'cache_read_input_tokens', 'output': 'output_tokens'}
_FAMILY = re.compile(r'(opus|sonnet|haiku|fable)', re.I)
_VERSION_AFTER = re.compile(r'(?:opus|sonnet|haiku|fable)-(\d{1,2})(?:-(\d{1,2}))?(?:-|$|\[)', re.I)
_VERSION_BEFORE = re.compile(r'claude-(\d+)(?:-(\d{1,2}))?-(?:opus|sonnet|haiku|fable)', re.I)


def model_name(model_id):
    """'claude-opus-5-5' -> 'Opus 5.5', 'claude-haiku-4-5-20251001' -> 'Haiku 4.5', 'claude-3-5-sonnet-x' ->
    'Sonnet 3.5'; another id as it is; None for none."""
    if not model_id:
        return None
    s = str(model_id)
    fam = _FAMILY.search(s)
    if not fam:
        return s
    m = _VERSION_BEFORE.search(s) or _VERSION_AFTER.search(s)
    name = fam.group(1).title()
    if not m:
        return name
    return '%s %s' % (name, m.group(1) + ('.' + m.group(2) if m.group(2) else ''))


def reply_of(obj):
    """(key, model, {input, cache_write, cache_read, output}) of one transcript line, or None when it is not a
    model's reply."""
    if not isinstance(obj, dict) or obj.get('type') != 'assistant':
        return None
    msg = obj.get('message')
    if not isinstance(msg, dict):
        return None
    model = msg.get('model')
    usage = msg.get('usage')
    if not isinstance(usage, dict) or model == '<synthetic>':
        return None
    key = msg.get('id') or obj.get('requestId') or obj.get('uuid')
    if not key:
        return None
    counts = {}
    for k, field in _FIELDS.items():
        v = usage.get(field)
        counts[k] = int(v) if isinstance(v, (int, float)) and v >= 0 else 0
    return str(key), (str(model) if model else None), counts


def time_of(obj):
    """The transcript line's timestamp in Unix seconds ('2026-12-11T08:50:54.044Z'), or None."""
    ts = obj.get('timestamp') if isinstance(obj, dict) else None
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


class _File:
    def __init__(self, path, helper):
        self.path, self.helper = Path(path), helper
        self.off, self.partial = 0, b''


class Meter:
    """One session's use, read from its transcripts: set() names the session (the hook's transcript_path), summary()
    is what the window shows. start() reads on a thread every POLL_S; poll() is one pass (the tests call it).
    since (Unix seconds): replies written before it are not counted; None counts the whole session."""

    def __init__(self, state_file=None, clock=time.time, since=None):
        self.state_file = Path(state_file) if state_file else None
        self.clock = clock
        self.since = since
        self.lock = threading.Lock()
        self.transcript = self.session = None
        self._reset()
        self._thread = None
        self._stop = threading.Event()

    def _reset(self):
        self.files = {}             # path -> _File: the session's transcript and its subagents'
        self.replies = {}           # key -> (helper, model, counts)
        self.main_model = None      # the model of the main agent's latest reply
        self.updated = None

    # -- the session -------------------------------------------------------------------------------------------
    def load(self):
        """The session the last hook named, from the state file (a restarted engine)."""
        if not self.state_file:
            return
        try:
            d = json.loads(self.state_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if isinstance(d, dict) and d.get('transcript'):
            self.set(d['transcript'], d.get('session'), save=False)

    def set(self, transcript, session=None, save=True):
        """The session to count (a hook's transcript_path and session_id); a new one starts the count again."""
        path = str(transcript or '').strip()
        if not path.lower().endswith('.jsonl'):
            return False
        with self.lock:
            if path == self.transcript:
                return False
            self.transcript, self.session = path, (str(session) if session else Path(path).stem)
            self._reset()
            self.files[path] = _File(path, helper=False)
        if save and self.state_file:
            try:
                tmp = self.state_file.with_suffix('.tmp')
                tmp.write_text(json.dumps({'transcript': path, 'session': self.session, 't': round(self.clock(), 3)}),
                               encoding='utf-8')
                tmp.replace(self.state_file)
            except OSError:
                pass
        return True

    # -- reading -----------------------------------------------------------------------------------------------
    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name='agent-use', daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.wait(POLL_S):
            try:
                self.poll()
            except Exception:
                pass

    def poll(self):
        """One pass: the subagents' transcripts found, every file's new whole lines read."""
        with self.lock:
            main = self.transcript
            if not main:
                return
            sub = Path(main).with_suffix('') / 'subagents'
            files = dict(self.files)
        try:
            for p in sub.glob('*.jsonl'):
                if str(p) not in files:
                    files[str(p)] = _File(p, helper=True)
        except OSError:
            pass
        found = []
        for f in files.values():
            found.extend(self._read(f, self.since))
        with self.lock:
            if self.transcript != main:
                return                      # a new session meanwhile: this pass belonged to the old one
            for k, f in files.items():
                self.files.setdefault(k, f)
            for helper, key, model, counts in found:
                self.replies[key] = (helper, model, counts)
                if not helper and model:
                    self.main_model = model
            if found:
                self.updated = self.clock()

    @staticmethod
    def _read(f, since=None):
        try:
            size = f.path.stat().st_size
        except OSError:
            return []
        if size < f.off:                    # written anew
            f.off, f.partial = 0, b''
        if size == f.off:
            return []
        try:
            with open(f.path, 'rb') as fh:
                fh.seek(f.off)
                data = fh.read(min(size - f.off, READ_CAP))
        except OSError:
            return []
        f.off += len(data)
        parts = (f.partial + data).split(b'\n')
        f.partial = parts.pop()
        out = []
        for raw in parts:
            if b'"assistant"' not in raw:
                continue
            try:
                obj = json.loads(raw.decode('utf-8', 'replace'))
            except ValueError:
                continue
            r = reply_of(obj)
            if r and since is not None:
                t = time_of(obj)
                if t is not None and t < since:
                    continue
            if r:
                out.append((f.helper,) + r)
        return out

    # -- what the window shows -----------------------------------------------------------------------------------
    def summary(self):
        """{'session', 'model', 'model_name', 'total', 'input', 'cache_write', 'cache_read', 'output', 'replies',
        'helpers': {'total', 'replies', 'models'}, 'updated', 'since'} or None before a session is known."""
        with self.lock:
            if not self.transcript:
                return None
            main = dict.fromkeys(KEYS, 0)
            helpers = dict.fromkeys(KEYS, 0)
            n_main = n_help = 0
            help_models = set()
            for helper, model, counts in self.replies.values():
                into = helpers if helper else main
                for k in KEYS:
                    into[k] += counts[k]
                if helper:
                    n_help += 1
                    if model:
                        help_models.add(model)
                else:
                    n_main += 1
            out = {k: main[k] + helpers[k] for k in KEYS}
            out.update(total=sum(out[k] for k in KEYS), replies=n_main + n_help, session=self.session,
                       model=self.main_model, model_name=model_name(self.main_model), updated=self.updated,
                       since=self.since, helpers={'total': sum(helpers.values()), 'replies': n_help,
                                'models': sorted(model_name(m) for m in help_models)})
            return out
