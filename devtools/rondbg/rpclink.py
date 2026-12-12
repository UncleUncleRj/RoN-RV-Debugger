"""The engine's calls to the game's agent script (Frida RPC), watched: is the link to the game still answering?

Every reply from the game arrives on Frida's message thread. When that thread blocks (a lock cycle), every call
to the game waits forever while the game itself runs on: without this watch the agent's calls, the window's status
and End all hang, and nothing tells what the engine is waiting on.

Calls() wraps script.exports_sync and times every call. A call still unanswered GRACE_S after it was due (its
deadline: a job's third argument in ms; any other call is due at once), while no call at all was answered in the
last GRACE_S, means the link is dead. Watch.check (the game's watchdog thread, every CHECK_S) then:
  - writes every thread's stack once (dump_lines), which shows where each thread waits;
  - makes new calls fail at once (LinkDead, a RuntimeError: the daemon reports it as the op's error), so status,
    the agent and End answer instead of hanging;
  - probes the link every PROBE_S on a thread of its own (status, with no wait for it): an answer, or any late
    reply, brings the link back.
Standard library only; the clock is passed in, so the tests run without a game.
"""
import itertools
import sys
import threading
import time
import traceback

GRACE_S = 15.0      # a call this long past due, and no reply from any call this long: the link is dead
CHECK_S = 2.0       # the watchdog's look
PROBE_S = 10.0      # while dead: one status probe this often (one at a time)


class LinkDead(RuntimeError):
    """A call refused at once: the game has not answered the engine for a while (Watch.dead)."""


def dead_text(seconds):
    """The error of a call refused while the link is dead: what is wrong and what End and Restart engine do."""
    return ('the game does not answer the engine (no reply for %d s; the game itself may still run). End stops '
            'the game; the window\'s Restart engine starts the engine again' % int(seconds))


def _due_s(name, args):
    """How long a call may take by its own terms: a job's deadline (its third argument, ms), else nothing."""
    if name == 'job' and len(args) >= 3 and isinstance(args[2], (int, float)) and args[2] > 0:
        return args[2] / 1000.0
    return 0.0


class Watch:
    """The link's state: the calls still waiting for a reply, the time of the last reply, and whether the link
    is dead (with its probe schedule). Thread-safe; the clock is passed in."""

    def __init__(self, clock=time.monotonic, on_dead=None, on_alive=None):
        self.clock = clock
        self.on_dead = on_dead          # called once per dead spell with the report (dict); its errors are dropped
        self.on_alive = on_alive        # called when a dead link answers again
        self._lock = threading.Lock()
        self._pending = {}              # n -> (name, thread name, started, due)
        self._n = itertools.count(1)
        self.started = clock()
        self.last_reply = None          # clock time of the last call that came back (answer or error)
        self.dead_since = None          # clock time the link was found dead; None while it answers
        self._probe_t = None
        self._probing = False

    # -- the calls --------------------------------------------------------------------------------------------
    def begin(self, name, args=()):
        """A call goes out: records it with its thread, start time and due time -> its number for end()."""
        now = self.clock()
        with self._lock:
            n = next(self._n)
            self._pending[n] = (name, threading.current_thread().name, now, now + _due_s(name, args))
        return n

    def end(self, n):
        """A call came back (its answer or its error): the link answers."""
        alive = False
        with self._lock:
            self._pending.pop(n, None)
            self.last_reply = self.clock()
            if self.dead_since is not None:
                self.dead_since = None
                alive = True
        if alive and self.on_alive:
            try:
                self.on_alive()
            except Exception:
                pass

    def pending(self):
        """The calls still waiting: [(name, thread name, started, due)]."""
        with self._lock:
            return list(self._pending.values())

    # -- the state ----------------------------------------------------------------------------------------------
    def dead(self):
        """True while the link is found dead (until any call answers again)."""
        return self.dead_since is not None

    def silent_s(self, now=None):
        """Seconds since the last reply (since the watch began, before any)."""
        now = self.clock() if now is None else now
        return now - (self.last_reply if self.last_reply is not None else self.started)

    def state(self, now=None):
        """None while the link answers, else {'dead': True, 'silent_s': seconds without a reply}."""
        if self.dead_since is None:
            return None
        return {'dead': True, 'silent_s': round(self.silent_s(now), 1)}

    def check(self, now=None):
        """The watchdog's look: the report when the link was found dead just now (on_dead got it too), else None."""
        now = self.clock() if now is None else now
        if self.dead_since is not None or self.silent_s(now) < GRACE_S:
            return None
        late = [p for p in self.pending() if now - p[3] >= GRACE_S]
        if not late:
            return None
        with self._lock:
            if self.dead_since is not None:
                return None
            self.dead_since = now
            self._probe_t = now
        late.sort(key=lambda p: p[2])
        rep = {'silent_s': round(self.silent_s(now), 1),
               'late': [{'call': p[0], 'thread': p[1], 'waiting_s': round(now - p[2], 1)} for p in late],
               'pending': len(self.pending())}
        if self.on_dead:
            try:
                self.on_dead(rep)
            except Exception:
                pass
        return rep

    def probe_due(self, now=None):
        """True when a dead link should get its next probe now (one at a time); marks it as taken."""
        now = self.clock() if now is None else now
        with self._lock:
            if self.dead_since is None or self._probing or now - (self._probe_t or 0) < PROBE_S:
                return False
            self._probing = True
            self._probe_t = now
            return True

    def probe_done(self):
        """The probe came back or failed: the next one may go when it is due."""
        with self._lock:
            self._probing = False


class Calls:
    """script.exports_sync, watched: rpc.status(), rpc.job(kind, args, ms) ... call the exports unchanged, each
    timed by watch; while the link is dead every call fails at once with LinkDead."""

    def __init__(self, exports, watch):
        self._exports = exports
        self._watch = watch

    def __getattr__(self, name):
        fn = getattr(self._exports, name)
        watch = self._watch

        def call(*args, **kw):
            if watch.dead():
                raise LinkDead(dead_text(watch.silent_s()))
            n = watch.begin(name, args)
            try:
                return fn(*args, **kw)
            finally:
                watch.end(n)
        call.__name__ = name
        return call

    def probe(self):
        """One status call that bypasses the dead check (the watchdog's, on a thread of its own)."""
        n = self._watch.begin('status (probe)')
        try:
            self._exports.status()
        finally:
            self._watch.end(n)
            self._watch.probe_done()


def dump_lines(rep=None, title='the game does not answer the engine'):
    """A thread dump of this process (every Python thread's stack, Frida's own threads included once they ran
    Python code), headed by the watch's report."""
    names = {t.ident: t.name for t in threading.enumerate()}
    lines = ['%s: %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), title)]
    if rep:
        lines.append('no reply for %s s; calls waiting: %d' % (rep.get('silent_s'), rep.get('pending', 0)))
        for c in rep.get('late') or ():
            lines.append('  %s on thread %s, waiting %s s' % (c['call'], c['thread'], c['waiting_s']))
    for ident, frame in sorted(sys._current_frames().items(), key=lambda kv: str(names.get(kv[0], ''))):
        lines.append('')
        lines.append('--- thread %s (%d)' % (names.get(ident, 'not started by Python'), ident))
        lines.extend(x.rstrip('\n') for x in traceback.format_stack(frame))
    return lines
