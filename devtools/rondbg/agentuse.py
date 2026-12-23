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

A stand-alone player (playercli.py) is a Claude Code session of its own: its runner names the session id (add_player),
and its transcript lies in the same folder as the main session's. It counts as a helper, like a subagent player.

The handover (docs/design.md, "What the player costs"): each reply re-reads the whole context, so a player's cost per
reply grows with its history. Each subagent transcript has <name>.meta.json beside it (agentType); the meter keeps
each helper's latest context (input + cache writes + cache reads of its last reply), and handover_due() tells the
engine once the newest ron-player's passes HANDOVER_TOKENS (again each HANDOVER_AGAIN more; a stand-alone player's
limits are HANDOVER_SOLO and HANDOVER_SOLO_AGAIN): the engine then asks the player to end, and the main agent, or the
stand-alone players' runner, starts a fresh one that goes on from its notes.

The model: the main session runs on the model picked in the window, and so should the player. model_mismatch() says
once per player transcript when the newest ron-player replies on another family (haiku, sonnet, opus, fable).
"""
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

POLL_S = 1.5                    # how often the transcripts are read for new lines
READ_CAP = 8 * 1024 * 1024      # at most this much of one file a pass (a long transcript is caught up over passes)
KEYS = ('input', 'cache_write', 'cache_read', 'output')     # the counts of a reply, as summary() names them
PLAYER = 'ron-player'           # the agent type that plays the matches
# A player whose context passes this is asked to hand over. A fresh one starts near 14k, and a handover costs about
# 100k tokens in all; what the history costs on every reply has added up to that at about 14k of it, so handing over
# there is cheapest: sooner pays for more handovers, later for more history.
HANDOVER_TOKENS = 30_000
HANDOVER_AGAIN = 6_000          # asked again each time it grows this much more: a line that was missed comes back soon
# A subagent that has grown this much since it was first asked has read the line twice and plays on: the engine then
# takes no more turns from it (daemon._handover_refusal), for nothing else ends a subagent of the main session.
HANDOVER_END = 6_000
# A stand-alone player's handover costs the main agent nothing, only about two replies of its own. It is at about
# 12k after its handshake and grows about 800 tokens a reply, so a reply costs least, all told, with the limit
# between 17k and 21k; this one keeps a player for about 10 replies.
HANDOVER_SOLO = 20_000
HANDOVER_SOLO_AGAIN = 4_000
# A model may take the engine's line for a stranger's words in a tool result and play on. One that has grown this
# much since it was first asked has read the line twice: its runner ends it and starts the fresh player itself.
HANDOVER_SOLO_END = 6_000
SOLO_KEPT = 5                   # the newest stand-alone sessions looked for, and kept in the state file
_UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.I)
# KEYS -> the usage fields of a transcript line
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
    family = _FAMILY.search(s)
    if not family:
        return s
    version = _VERSION_BEFORE.search(s) or _VERSION_AFTER.search(s)
    name = family.group(1).title()
    if not version:
        return name
    return '%s %s' % (name, version.group(1) + ('.' + version.group(2) if version.group(2) else ''))


def family_of(model_id):
    """'claude-haiku-4-5-20251001' -> 'haiku'; None when the id names no known family."""
    family = _FAMILY.search(str(model_id or ''))
    return family.group(1).lower() if family else None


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


def context_of(counts):
    """The context one reply read: its input, cache writes and cache reads (not what it wrote)."""
    return counts['input'] + counts['cache_write'] + counts['cache_read']


def projects_folder():
    """Claude Code's transcripts, a folder for each working folder: <config>\\projects."""
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude') / 'projects'


class _File:
    """One transcript being read: how far, and for a helper's (a subagent's, or a stand-alone player's: solo) its
    type, latest context and model."""

    def __init__(self, path, helper, solo=False):
        self.path, self.helper, self.solo = Path(path), helper, solo
        self.off, self.partial = 0, b''     # bytes read so far; the last line's start while it is not whole
        # a helper's agent type (<name>.meta.json agentType), once read; a stand-alone player has no such file
        self.kind = PLAYER if solo else None
        self.context = 0            # the context of its latest reply
        self.model = None           # the model of its latest reply
        self.other_model_told = False   # model_mismatch() has named this player
        self.seq = 0                # when its latest reply was read (the meter's count): the newest helper is highest
        self.told = None            # the context at which the engine last asked it to hand over
        self.asked = None           # the context at which it was first asked
        self.last_t = None          # when its latest reply was written (the line's timestamp, Unix seconds)

    def read_kind(self):
        """A helper's agent type from <name>.meta.json ('' when it names none), read once; None until it can be."""
        if self.kind is None and self.helper:
            try:
                meta = json.loads(self.path.with_suffix('.meta.json').read_text(encoding='utf-8'))
                self.kind = str(meta.get('agentType') or '') if isinstance(meta, dict) else ''
            except (OSError, ValueError):
                pass                # not written yet: tried again on the next pass
        return self.kind


class Meter:
    """One session's use, read from its transcripts: set() names the session (the hook's transcript_path), summary()
    is what the window shows. start() reads on a thread every POLL_S; poll() is one pass (the tests call it).
    since (Unix seconds): replies written before it are not counted; None counts the whole session."""

    def __init__(self, state_file=None, clock=time.time, since=None):
        self.state_file = Path(state_file) if state_file else None
        self.clock = clock
        self.since = since
        self.lock = threading.Lock()
        self._save_lock = threading.Lock()
        self.transcript = self.session = None
        self.files = {}             # path -> _File: the session's transcript, its subagents' and stand-alone players'
        self.players = []           # the newest stand-alone players' session ids, the latest last
        self.seq = 0                # counts up each time a pass finds a helper's new reply (gives each _File its seq)
        self.shake_t = None         # when the latest player shook hands (new_player): who replied before is gone
        self._reset()
        self._thread = None
        self._stop = threading.Event()

    def _reset(self):
        self.files = {p: f for p, f in self.files.items() if f.solo}    # a stand-alone player plays on
        self.replies = {}           # key -> (helper, model, counts)
        self.main_model = None      # the model of the main agent's latest reply
        self.updated = None         # clock() when a pass last found a reply

    # -- the session -------------------------------------------------------------------------------------------
    def load(self):
        """The session the last hook named and the last stand-alone players, from the state file (a restarted
        engine)."""
        if not self.state_file:
            return
        try:
            d = json.loads(self.state_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(d, dict):
            return
        if d.get('transcript'):
            self.set(d['transcript'], d.get('session'), save=False)
        for session in d['players'] if isinstance(d.get('players'), list) else ():
            self.add_player(session, save=False)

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
        if save:
            self._save()
        return True

    def add_player(self, session, save=True):
        """A stand-alone player's session id: its transcript is read as the newest player's once it is there. False
        for anything but a UUID."""
        session = str(session or '').strip().lower()
        if not _UUID.fullmatch(session):
            return False
        with self.lock:
            self.players = ([s for s in self.players if s != session] + [session])[-SOLO_KEPT:]
        if save:
            self._save()
        return True

    def _save(self):
        """Keep the session and the stand-alone players in the state file."""
        if not self.state_file:
            return
        with self._save_lock:
            with self.lock:
                state = {'transcript': self.transcript, 'session': self.session, 'players': self.players,
                         't': round(self.clock(), 3)}
            try:
                tmp = self.state_file.with_suffix('.tmp')
                tmp.write_text(json.dumps(state), encoding='utf-8')
                tmp.replace(self.state_file)
            except OSError:
                pass

    # -- reading -----------------------------------------------------------------------------------------------
    def start(self):
        """Read on a thread of its own every POLL_S (once; a second call does nothing)."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name='agent-use', daemon=True)
            self._thread.start()

    def stop(self):
        """End the reading thread after its pass."""
        self._stop.set()

    def _loop(self):
        """The reading thread: one poll every POLL_S; a failed pass is tried again on the next."""
        while not self._stop.wait(POLL_S):
            try:
                self.poll()
            except Exception:
                pass

    @staticmethod
    def _find_new(main, players, files):
        """Add to files what is not read yet: the subagents' transcripts of the session `main` (None: no session
        known) and the stand-alone players', which may not be written yet."""
        try:
            for p in (Path(main).with_suffix('') / 'subagents').glob('*.jsonl') if main else ():
                if str(p) not in files:
                    files[str(p)] = _File(p, helper=True)
            known = {f.path.stem.lower() for f in files.values() if f.solo}
            for name in [s + '.jsonl' for s in players if s not in known]:
                beside = Path(main).with_name(name) if main else None
                p = beside if beside and beside.is_file() else next(projects_folder().glob('*/' + name), None)
                if p:
                    files[str(p)] = _File(p, helper=True, solo=True)
        except OSError:
            pass

    def poll(self):
        """One pass: new transcripts found, every file's new whole lines read."""
        with self.lock:
            main, players, files = self.transcript, list(self.players), dict(self.files)
        self._find_new(main, players, files)
        found = []
        latest = []                         # (helper's _File, the model and counts of its newest reply)
        for f in files.values():
            got = self._read(f, self.since)
            found.extend(got)
            if got and f.helper:
                latest.append((f, got[-1][2], got[-1][3]))
            f.read_kind()
        with self.lock:
            same = self.transcript == main  # else a new session meanwhile: this pass belonged to the old one
            for k, f in files.items():
                if same or f.solo:
                    self.files.setdefault(k, f)
            for f, model, counts in latest:
                self.seq += 1
                f.context, f.seq = context_of(counts), self.seq
                f.model = model or f.model
            if not same:
                return
            for helper, key, model, counts in found:
                self.replies[key] = (helper, model, counts)
                if not helper and model:
                    self.main_model = model
            if found:
                self.updated = self.clock()

    @staticmethod
    def _read(f, since=None):
        """File f's replies since the last pass, [(helper, key, model, counts)], from at most READ_CAP new bytes and
        whole lines only; replies before since are left out."""
        try:
            size = f.path.stat().st_size
        except OSError:
            return []
        if size < f.off:                    # written anew
            f.off, f.partial = 0, b''
        if size == f.off:
            return []
        try:
            with open(f.path, 'rb') as stream:
                stream.seek(f.off)
                data = stream.read(min(size - f.off, READ_CAP))
        except OSError:
            return []
        f.off += len(data)
        parts = (f.partial + data).split(b'\n')
        f.partial = parts.pop()
        out = []
        for raw in parts:
            if b'"assistant"' not in raw:     # not a reply: skipped without parsing
                continue
            try:
                obj = json.loads(raw.decode('utf-8', 'replace'))
            except ValueError:
                continue
            r = reply_of(obj)
            t = time_of(obj) if r else None
            if t is not None:
                f.last_t = t
                if since is not None and t < since:
                    continue
            if r:
                out.append((f.helper,) + r)
        return out

    # -- the handover -------------------------------------------------------------------------------------------
    def new_player(self, at=None):
        """A player shakes hands (at: Unix seconds, now by default): the players before it have ended, whatever their
        transcripts say, and this one counts from its next reply on. Without it the new player's first call would
        get the handover line meant for the one before, whose large context is still the newest the meter knows."""
        with self.lock:
            self.shake_t = time.time() if at is None else at

    def player(self):
        """The newest ron-player's transcript (_File; the one that replied last, and since the latest handshake),
        or None."""
        with self.lock:
            players = [f for f in self.files.values() if f.helper and f.kind == PLAYER and f.seq and
                       (self.shake_t is None or (f.last_t is not None and f.last_t > self.shake_t))]
            return max(players, key=lambda f: f.seq) if players else None

    def handover_due(self, limit=None, again=None):
        """(the newest player's context, its limit) when it is time to ask it to hand over (it passed limit, or grew
        again more since it was last asked), else None. Asking is remembered: the next call says None until it grows
        again. limit and again: by the player's kind, a subagent or a stand-alone player, unless given."""
        f = self.player()
        if f is None:
            return None
        limit = limit or (HANDOVER_SOLO if f.solo else HANDOVER_TOKENS)
        again = again or (HANDOVER_SOLO_AGAIN if f.solo else HANDOVER_AGAIN)
        if f.context < limit:
            return None
        with self.lock:
            if f.told is not None and f.context < f.told + again:
                return None
            f.told = f.context
            f.asked = f.context if f.asked is None else f.asked
            return f.context, limit

    def handover_overdue(self, session, end=HANDOVER_SOLO_END):
        """Whether the stand-alone player of this session was asked to hand over and has grown end more since."""
        session = str(session or '').strip().lower()
        with self.lock:
            return any(f.solo and f.path.stem.lower() == session and f.asked is not None and
                       f.context >= f.asked + end for f in self.files.values())

    def overdue(self):
        """(the playing player's context, the context at which it was first asked) when it was asked to hand over
        and has grown HANDOVER_END (a stand-alone one: HANDOVER_SOLO_END) more since, else None."""
        f = self.player()
        if f is None or f.asked is None:
            return None
        end = HANDOVER_SOLO_END if f.solo else HANDOVER_END
        return (f.context, f.asked) if f.context >= f.asked + end else None

    def handover_asked(self):
        """Whether the newest player was asked to hand over."""
        f = self.player()
        return f is not None and f.told is not None

    # -- the player's model --------------------------------------------------------------------------------------
    def model_mismatch(self):
        """(the player's model name, the main session's) when the newest player's latest reply ran on another family
        than the main session's, else None. Told once per player transcript."""
        f = self.player()
        if f is None:
            return None
        with self.lock:
            mine, theirs = family_of(f.model), family_of(self.main_model)
            if f.other_model_told or not mine or not theirs or mine == theirs:
                return None
            f.other_model_told = True
            return model_name(f.model), model_name(self.main_model)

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
