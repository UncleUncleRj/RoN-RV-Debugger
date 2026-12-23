"""Stand-alone players, one after the other: one Claude Code run (Runner), what stops it early (Watch), and the loop
that starts a fresh player at each handover until one ends with a report (play).
"""
import itertools
import json
import subprocess
import time
import uuid
from collections import namedtuple

import winproc

TICK_S = 2.0            # how often a running player's surroundings are checked
OVERDUE_TICKS = 5       # every so many of those the engine is asked whether the player ignores its handover
ENGINE_GONE_S = 30.0    # the engine may be away this long (Restart engine) before the player is ended
RETRY_S = 5.0           # the pause before a failed run is tried again
QUICK_TURNS, QUICK_MAX = 4, 3   # this many runs in a row that hand over in fewer turns than that get nothing done
REASON_MAX = 300
DEFAULT_BRIEF = 'A match is running. Play it to its end.'
HANDOVER_BRIEF = 'HANDOVER: play the running match on to its end'
NO_WORDS = 'The player ended without a report.'
NO_PLAYER = 'NO SOLO PLAYER: %s. Use the ron-player agent.'

# One run's end. text: the player's last words; reason: why the run failed, None when it ended well
Result = namedtuple('Result', 'text reason turns')
# a player its runner ended for playing on past its handover: the next one starts as after the word itself
ENDED = Result('HANDOVER', None, QUICK_TURNS)


class Overdue(Exception):
    """The player was asked to hand over and plays on: its runner ends it, and the next player starts."""


class Stopped(Exception):
    """The players end now: the command's exit code, and the line it prints (None: nothing)."""

    def __init__(self, code, line=None):
        super().__init__(line or 'the caller is gone')
        self.code, self.line = code, line


def _last_object(out):
    """The JSON object a run printed: the whole output, else its last line; None when neither is one."""
    text = out.decode('utf-8', 'replace').strip()
    for part in (text, text.rpartition('\n')[2]):
        try:
            d = json.loads(part)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    return None


def _one_line(text):
    return ' '.join(str(text).split()).rstrip('.')


def result_of(code, out, err):
    """The Result of a run from its exit code and its stdout and stderr (bytes)."""
    d = _last_object(out)
    text = str((d or {}).get('result') or '').strip()
    turns = (d or {}).get('num_turns')
    turns = turns if isinstance(turns, int) else 0
    if d is not None and code == 0 and not d.get('is_error'):
        return Result(text, None, turns)
    why = _one_line(text)[:REASON_MAX] or _one_line(err.decode('utf-8', 'replace').strip()[-REASON_MAX:])
    return Result(text, why or 'Claude Code ended with exit code %s and said nothing' % code, turns)


def is_handover(text):
    """Whether a player's last words are the word HANDOVER, alone or as their first line: one that adds a summary
    of the match below the word has handed over all the same."""
    lines = text.strip().splitlines()
    return bool(lines) and lines[0].strip(' \t\r\n.*`"\'\u201c\u201d\u2018\u2019').lower() == 'handover'


class Watch:
    """What ends a running player from outside: the shells that started the command are gone, so nobody reads its
    report (parents: winproc.watch handles), or the engine stays away (engine_alive() -> bool)."""

    def __init__(self, parents, engine_alive, clock=time.monotonic, exited=winproc.any_exited):
        self.parents, self.engine_alive, self.clock, self.exited = parents, engine_alive, clock, exited
        self.gone_since = None

    def check(self):
        """Stopped when the player has to end now."""
        if self.exited(self.parents):
            raise Stopped(3)
        if self.engine_alive():
            self.gone_since = None
            return
        if self.gone_since is None:
            self.gone_since = self.clock()
        if self.clock() - self.gone_since >= ENGINE_GONE_S:
            raise Stopped(1, 'PLAYER STOPPED: the engine is not running.')


class Runner:
    """Runs one player: runner(brief, n) -> its Result, or Stopped. launch: playerfiles.Launch; slot:
    playerslot.Slot; started(session) tells the engine whose transcript to read; overdue(session) -> whether the engine
    asked that player to hand over in vain; folder: <state>/player."""

    def __init__(self, launch, slot, watch, started, folder, popen=subprocess.Popen, kill=winproc.kill_tree,
                 overdue=lambda session: False):
        self.launch, self.slot, self.watch, self.started = launch, slot, watch, started
        self.folder, self.popen, self.kill, self.overdue = folder, popen, kill, overdue

    def __call__(self, brief, n):
        session = str(uuid.uuid4())
        self.started(session)
        try:
            result = self._run(brief, n, session)
        except Stopped as e:
            self._log(n, session, 'stopped: %s' % e, '-')
            raise
        how = 'failed: ' + result.reason if result.reason else \
            'handover' if is_handover(result.text) else 'report'
        how += ', ended by the runner' if result is ENDED else ''
        self._log(n, session, how, '-' if result is ENDED else result.turns)     # an ended one printed no count
        return result

    def _run(self, brief, n, session):
        errors = self.folder / 'last.err'
        with open(errors, 'wb') as err:
            try:
                proc = self.popen(self.launch.command(session), cwd=str(self.launch.folder), env=self.launch.env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError as e:
                return Result('', 'Claude Code did not start: %s' % _one_line(e), 0)
            try:
                self.slot.update(proc.pid, session, n)
                out = self._wait(proc, brief, session)
            except Overdue:
                return ENDED
            finally:
                self._end(proc)
        return result_of(proc.returncode, out, errors.read_bytes())

    def _wait(self, proc, brief, session):
        """Hand the player its brief and wait for its end, with a look around every TICK_S. -> its stdout."""
        given = brief.encode('utf-8')
        for tick in itertools.count(1):
            try:
                return proc.communicate(given, timeout=TICK_S)[0]
            except subprocess.TimeoutExpired:
                given = None                    # communicate goes on where it was
                self.watch.check()
                if tick % OVERDUE_TICKS == 0 and self.overdue(session):
                    raise Overdue()

    def _end(self, proc):
        """End the player's process tree when it still runs."""
        if proc.poll() is None:
            self.kill(proc.pid)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _log(self, n, session, how, turns):
        try:
            with open(self.folder / 'runs.log', 'a', encoding='utf-8') as f:
                f.write('%s  run %d  %s  %s  turns %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), n, session, how, turns))
        except OSError:
            pass


def play(run, brief, say, sleep=time.sleep):
    """Players until one ends with a report: run(brief, n) -> Result. say(line) prints the command's last line for the
    main agent. -> the command's exit code."""
    n = failed = quick = 0
    while True:
        n += 1
        got = run(brief, n)
        brief = HANDOVER_BRIEF
        if got.reason:
            if n == 1:
                say(NO_PLAYER % got.reason)
                return 2
            failed, quick = failed + 1, 0
            if failed == 2:
                say('PLAYER STOPPED: %s. Start play again, or use the ron-player agent.' % got.reason)
                return 1
            sleep(RETRY_S)
            continue
        failed = 0
        if not is_handover(got.text):
            say(got.text or NO_WORDS)
            return 0
        quick = quick + 1 if got.turns < QUICK_TURNS else 0
        if quick == QUICK_MAX:
            say('PLAYER STOPPED: three players in a row handed over at once.')
            return 1
