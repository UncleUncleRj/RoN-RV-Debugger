"""SweepOps: seed sweeps, the same battle played over many map seeds as a background job, one match per seed
(docs/code-mode.md; the plan and the rows are sweep.py).

Each run starts the battle with its seed (op_battle), waits until the match plays (load_only: the run ends there),
plays up to its game minutes (until_end: to victory or defeat first), runs the collect program, then stops the game
(op_stop). A crash or a hang ends that run only. The table is written after every row to <runs>\\sweeps\\<id>.json,
beside the run folders.

The sweep's thread is a request of its own, source 'sweep'. Its own starts and stops do not cancel it; a start or a
stop from the viewer, the CLI or an MCP tool cancels it first (daemonutil._ends_sweep) and waits until its run has
stopped, so no game is left running that nobody owns, and the run it ended and the seeds not played end
'cancelled'. While it runs, a Code Mode program may only read (OPEN_CALLS) and use memory.* and sweep.*: its start or
stop is refused with the HOLD line. The collect program is the sweep acting, so its own calls are not held. A run
stops only its own game: when another start took the game, the sweep is cancelled instead (_sweep_stop).
"""
import json
import os
import re
import threading
import time

import battle
import codedeps
import sandbox
import sweep
from common import runs_root
from daemonutil import _log
from routines import _write_atomic
from rpclink import LinkDead
from rules import you_refusal

HOLD = 'a seed sweep holds the game; sweep.cancel({id:"%s"}) to stop it'
OPEN_CALLS = ('game.state', 'game.inbox', 'game.notices', 'atlas.atlas')     # reads that cannot change the game
OPEN_PREFIXES = ('memory.', 'sweep.')
MINUTES_MAX = 120               # game minutes a run may play
PLAYING_S = 180                 # a run's match must play within this long (wall clock), else the run hung
PLAYING_POLL_MS = 1000          # how often the wait for the match looks at the cancel
COLLECT_MS = 60000              # the collect program's limit
PLAYERS_S = 5.0                 # how often a run reads the players (scores, victory or defeat)
FPS = 15                        # the game's frames per second of game time
ID_RE = re.compile(r'sw-\d{8}-\d{6}(-\d+)?')


class _Job:
    """A sweep: its plan, its rows so far, and the events its thread and a canceller share."""

    def __init__(self, sid, setup, plan, text, path, minutes, until_end, load_only, collect):
        self.id, self.setup, self.seeds, self.text, self.path = sid, setup, plan, text, path
        self.minutes, self.until_end, self.load_only, self.collect = minutes, until_end, load_only, collect
        self.started = time.strftime('%Y-%m-%d %H:%M:%S')
        self.rows = []
        self.current = None         # the seed playing now
        self.players = []           # the last players read in the current run
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.thread = None          # set before the job is published (op_sweep_start)
        self.game = None            # the current run's game: the one game the sweep may stop
        self.told = False           # the agent's reply has carried the done line

    def table(self, done=False):
        return {'id': self.id, 'started': self.started, 'setup': self.setup, 'text': self.text, 'seeds': self.seeds,
                'minutes': self.minutes, 'until_end': self.until_end, 'load_only': self.load_only,
                'collect': self.collect, 'done': done, 'rows': [r.as_dict() for r in self.rows]}


class SweepOps:
    """Daemon mixin: sweep_start, sweep_status, sweep_result and sweep_cancel, the hold on Code Mode programs, and
    the done line on the agent's replies."""

    _SWEEP_LOCK = threading.Lock()      # one sweep start at a time; the told flag

    # -- the ops ------------------------------------------------------------------------------------------
    def op_sweep_start(self, setup, seeds=None, count=None, start=None, minutes=5, until_end=False, load_only=False,
                       collect=None):
        """Start a seed sweep in the background and return at once: setup is a New Battle setup (op_battle's,
        without its seed); seeds a list, or count from start or drawn at random (sweep.seeds); each run plays up to
        minutes game minutes; collect: a program body run before each match stops, its value the row's data."""
        if self.you_playing() and os.environ.get('RVDBG_YOU_DEV', '').strip() != '1':
            raise RuntimeError(you_refusal('sweep_start'))
        if not isinstance(setup, dict):
            raise ValueError('sweep.start needs setup: the battle setup, as battle takes it')
        if 'seed' in setup:
            raise ValueError('the sweep gives each run its seed: take seed out of the setup, give seeds or count')
        if not isinstance(minutes, (int, float)) or isinstance(minutes, bool) or not 0 < minutes <= MINUTES_MAX:
            raise ValueError('minutes must be a number of game minutes above 0, at most %d' % MINUTES_MAX)
        for name, v in (('until_end', until_end), ('load_only', load_only)):
            if not isinstance(v, bool):
                raise ValueError('%s must be true or false' % name)
        if collect is not None:
            self._sweep_check_collect(collect)
        plan = sweep.seeds(seeds, count, start)
        _sets, summary = battle.overrides(dict(setup, seed=plan[0]), battle.catalog())     # a wrong setup fails here
        text = re.sub(r', map seed \d+', '', summary['text'])
        with self._SWEEP_LOCK:
            job = self._sweep
            if job is not None and not job.done.is_set():
                raise RuntimeError('a seed sweep is running (%s): one at a time; sweep.cancel({id:"%s"}) stops it'
                                   % (job.id, job.id))
            sid = self._sweep_new_id()
            job = _Job(sid, setup, plan, text, runs_root() / 'sweeps' / (sid + '.json'), minutes, until_end,
                       load_only, collect)
            # the thread exists before the job is published: a canceller that finds the job always has a thread to
            # wait for (_sweep_join)
            job.thread = threading.Thread(target=self._sweep_loop, args=(job,), name='seed-sweep', daemon=True)
            self._sweep_write(job)
            self._sweep_feed('%d runs of %s' % (len(plan), text), 'seed sweep: %d runs of %s' % (len(plan), text))
            self._sweep, self._sweeps[sid] = job, job
            try:
                job.thread.start()
            except BaseException:
                job.done.set()      # no thread runs it: nobody may wait for it
                raise
        return {'id': sid, 'lines': ['seed sweep %s: %d runs of %s' % (sid, len(plan), text),
                                     'sweep.status({id:"%s"}) shows how far it is; the table: %s' % (sid, job.path)]}

    def op_sweep_status(self, id):
        """How far a sweep is: runs done of the total, the seed playing now."""
        job = self._sweeps.get(id) if isinstance(id, str) else None
        if job is None:
            t = self._sweep_table(id)
            n = len(t.get('rows') or [])
            return {'id': id, 'done': n, 'total': len(t.get('seeds') or []), 'current': None,
                    'lines': ['sweep %s: %d of %d runs done (from its table)' % (id, n, len(t.get('seeds') or []))]}
        n, cur = len(job.rows), job.current
        if job.done.is_set():
            line = sweep.end_text(job.id, job.rows)
        else:
            line = 'sweep %s: %d of %d runs done%s' % (job.id, n, len(job.seeds),
                                                      ', seed %d playing' % cur if cur is not None else '')
        return {'id': job.id, 'done': n, 'total': len(job.seeds), 'current': cur, 'lines': [line]}

    def op_sweep_result(self, id):
        """A sweep's rows so far (sweep.Row fields), from this engine run or from its table."""
        job = self._sweeps.get(id) if isinstance(id, str) else None
        rows = [r.as_dict() for r in job.rows] if job is not None else list(self._sweep_table(id).get('rows') or [])
        head = 'sweep %s: %d runs (%s)' % (id, len(rows), sweep.counts_text([sweep.Row(**r) for r in rows]) or 'none')
        return {'rows': rows, 'lines': [head] + ['seed %s: %s' % (r['seed'], r['ended']) for r in rows]}

    def op_sweep_cancel(self, id):
        """Cancel a sweep: the current run stops (op_stop), the seeds not played yet end 'cancelled'. Waits until
        its run has stopped, except when the sweep's own collect program asks (it would wait for itself)."""
        job = self._sweeps.get(id) if isinstance(id, str) else None
        if job is None:
            raise ValueError('no seed sweep %s runs in this engine' % id)
        if job.done.is_set():
            return {'id': job.id, 'lines': ['sweep %s had already ended' % job.id]}
        job.cancel.set()
        if self.source == 'sweep' or threading.current_thread() is job.thread:
            return {'id': job.id, 'lines': ['sweep %s: cancelled; it stops after this run' % job.id]}
        self._sweep_join(job)
        return {'id': job.id, 'lines': ['cancelled: ' + sweep.end_text(job.id, job.rows)]}

    # -- what the rest of the daemon asks ---------------------------------------------------------------------
    def _sweep_holds(self, path):
        """The refusal of a Code Mode call while a sweep runs (not a read, memory.* or sweep.*), else None."""
        job = self._sweep
        if job is None or job.done.is_set() or path in OPEN_CALLS or path.startswith(OPEN_PREFIXES):
            return None
        return HOLD % job.id

    def _sweep_yield(self, op):
        """A start or stop (op) from anyone but the sweep: a running sweep is cancelled, and its run stopped, first."""
        job = self._sweep
        if job is None or job.done.is_set() or self.source == 'sweep' or threading.current_thread() is job.thread:
            return
        _log('sweep %s: cancelled by %s from %s' % (job.id, op, self.source))
        job.cancel.set()
        self._sweep_join(job)

    @staticmethod
    def _sweep_join(job):
        """Wait until the sweep's thread has ended. It is published just before it starts, so a canceller in between
        waits for done first (a thread not started yet cannot be joined)."""
        job.done.wait()
        if job.thread.ident is not None:
            job.thread.join()

    def _sweep_lines(self):
        """The done line, once, on the agent's first reply after a sweep ended."""
        job = self._sweep
        if job is None or not job.done.is_set():
            return []
        with self._SWEEP_LOCK:
            if job.told:
                return []
            job.told = True
        return [sweep.done_line(job.id, job.rows)]

    # -- the job ------------------------------------------------------------------------------------------
    def _sweep_loop(self, job):
        """The sweep's thread: each seed in turn, a row and the table after each."""
        self._sweep_thread_state()
        try:
            for s in job.seeds:
                if self._sweep_stopping(job):
                    break
                job.current = s
                try:
                    row = self._sweep_run(job, s)
                except Exception as e:      # the run's own failure is its row; the sweep goes on
                    _log('sweep %s: seed %d: %s: %s' % (job.id, s, type(e).__name__, e))
                    row = sweep.Row(s, ended=self._sweep_failed_how(job.game),
                                    data={'error': '%s: %s' % (type(e).__name__, e)})
                    if job.game is not None:
                        self._sweep_stop(job, job.game)
                job.rows.append(row)
                job.current = None
                self._sweep_write(job)
                self._sweep_feed('seed %d: %s' % (s, row.ended))
            job.rows += [sweep.Row(s) for s in job.seeds[len(job.rows):]]
        finally:
            job.current = None
            self._sweep_write(job, done=True)       # before done: a reader of the table waits for done
            job.done.set()
            text = sweep.end_text(job.id, job.rows)
            self._sweep_feed(text, text)

    def _sweep_stopping(self, job):
        """True once the sweep is cancelled or the daemon is on its way out (no new battle then)."""
        return job.cancel.is_set() or self.exiting

    def _sweep_thread_state(self):
        """The sweep thread's request state, as Daemon._dispatch sets it for a request."""
        self.source = 'sweep'
        self._tl.recheck = self._tl.by_hand = None
        self._tl.playing = self._tl.on_map = self._tl.quiet = False
        self._tl.mode = 'run'

    def _sweep_run(self, job, seed):
        """One run: the battle with this seed, the wait, the play, collect, then the stop. -> its sweep.Row."""
        row = sweep.Row(seed)
        self._sweep_thread_state()
        job.players = []
        job.game = None
        with self.life:             # a start or stop from elsewhere waits for the sweep (_sweep_yield) before this
            if self._sweep_stopping(job):
                return row
            try:
                self.op_battle(dict(job.setup, seed=seed))
            except Exception as e:
                row.ended, row.data = 'refused', {'error': str(e)}
                self._sweep_stop(job, self.game)      # whatever the refused battle left; nobody else ran meanwhile
                return row
            g = job.game = self.game
        row.run = os.path.basename(str(getattr(g, 'run', None) or '')) or None
        try:
            row.ended = self._sweep_wait_playing(g, job) or ('loaded' if job.load_only else
                                                             self._sweep_play_for(g, job))
            frame = self._frame_now()
            row.game_time_s = round(frame / FPS, 1) if frame is not None else None
            row.scores = sweep.scores(self._sweep_players(g, job))
            if job.collect and row.ended not in ('crash', 'hang', 'cancelled'):
                row.data = self._sweep_collect(job, row)
            book = self._sweep_book()
            row.incidents = len(book.incidents) if book is not None else 0
        finally:
            if not self._sweep_stop(job, g):
                row.ended = 'cancelled'
        return row

    def _sweep_wait_playing(self, g, job):
        """Until the run's match plays: None, or how the run ended first ('crash', 'hang', 'cancelled')."""
        end = time.time() + PLAYING_S
        while not self._sweep_stopping(job):
            gone = self._sweep_gone(g)
            if gone:
                return gone
            try:
                g.job('wait', {'playing': True}, PLAYING_POLL_MS)
                return None
            except LinkDead:
                return 'hang'
            except RuntimeError as e:
                if 'not reached' not in str(e):
                    raise
            if time.time() >= end:
                return 'hang'
        return 'cancelled'

    def _sweep_play_for(self, g, job):
        """Play the run's game minutes, as wait --seconds does in slices. -> 'time', or 'victory' / 'defeat' (the
        match ended, or until_end saw it decided), 'crash' (the game is gone), 'hang' (it does not answer, or the
        frame stood still WAIT_STALL_S unpaused), 'cancelled'."""
        cur = None
        target = None
        moved = time.time()
        look = 0.0
        while True:
            if self._sweep_stopping(job):
                return 'cancelled'
            gone = self._sweep_gone(g)
            if gone:
                return gone
            try:
                st = g.rpc.status()
                if cur is None:
                    cur = st.get('frame', 0)
                    target = cur + int(job.minutes * 60 * FPS)
                if cur >= target:
                    return 'time'
                if not st.get('playing'):
                    return sweep.outcome(job.players) or 'time'
                if time.time() >= look:
                    look = time.time() + PLAYERS_S
                    self._sweep_players(g, job)
                    if job.until_end and sweep.outcome(job.players):
                        return sweep.outcome(job.players)
                if st.get('paused'):        # the person's pause holds the run; it is not a hang
                    moved = time.time()
                    job.cancel.wait(1)
                    continue
                try:
                    now = g.job('wait', {'frame': min(target, cur + self.WAIT_SLICE)}, self.WAIT_SLICE_MS)['frame']
                except RuntimeError as e:
                    if isinstance(e, LinkDead) or 'not reached' not in str(e):
                        raise
                    now = g.rpc.status().get('frame', cur)
            except LinkDead:
                return 'hang'
            if now > cur:
                moved = time.time()
            elif time.time() - moved >= self.WAIT_STALL_S:
                return 'hang'
            cur = now

    def _sweep_players(self, g, job):
        """The players now (kept on the job: the last read stands when the match has gone)."""
        try:
            rows = self.players(g)
            if rows:
                job.players = rows
        except Exception:
            pass
        return job.players

    def _sweep_gone(self, g):
        """'crash' when the game process is gone or its session recorded a crash, 'hang' when the game does not
        answer the engine (rpclink), else None."""
        if g is None:
            return 'crash'
        book = self._sweep_book()
        if not g.alive() or (book is not None and any(i.kind == 'crash' for i in list(book.incidents))):
            return 'crash'
        link = getattr(g, 'link', None)
        if link is not None and link.dead():
            return 'hang'
        return None

    def _sweep_failed_how(self, g):
        """How a run that failed in the engine ended: 'crash' when its game g is gone, else 'hang'."""
        try:
            return self._sweep_gone(g) or 'hang'
        except Exception:
            return 'hang'

    def _sweep_book(self):
        """The session's incident book (the Recorder's, or the early one), else None."""
        rec = self.recorder
        return getattr(rec, 'book', None) or self._book

    def _sweep_collect(self, job, row):
        """The collect program's value for this run, or {'error': ...}; its calls are the sweep's (not held)."""
        saved = dict(vars(self._tl))
        try:
            res = sandbox.run(job.collect, self._sweep_bridge, timeout_ms=COLLECT_MS,
                              args={'seed': row.seed, 'run': row.run, 'ended': row.ended})
        finally:
            vars(self._tl).clear()
            vars(self._tl).update(saved)
        if res.error:
            return {'error': res.error}
        if res.timed_out:
            return {'error': 'collect stopped at the %d ms limit' % COLLECT_MS}
        return res.value

    def _sweep_bridge(self, path, args):
        return self.api_call(path, args, source='sweep')

    def _sweep_stop(self, job, g):
        """Stop the run's own game g -> True. When another start took the game after the run's battle
        (self.game is not g), that game is not the sweep's: nothing is stopped and the sweep is cancelled -> False."""
        with self.life:
            if self.game is not g:
                if not job.cancel.is_set():
                    _log('sweep %s: cancelled, another start took the game' % job.id)
                job.cancel.set()
                return False
            try:
                self.op_stop()
            except Exception as e:
                _log('sweep: stop failed: %s: %s' % (type(e).__name__, e))
            return True

    # -- the table and the feed -------------------------------------------------------------------------------
    @staticmethod
    def _sweep_check_collect(collect):
        if not isinstance(collect, str) or not collect.strip():
            raise ValueError('collect must be a program body (text)')
        ok, why = codedeps.status()
        if not ok:
            raise RuntimeError(why)
        _js, diags = sandbox.transpile(collect)
        if diags:
            raise ValueError('collect: %s' % '; '.join(diags))

    def _sweep_new_id(self):
        base = 'sw-' + time.strftime('%Y%m%d-%H%M%S')
        sid, n = base, 1
        while sid in self._sweeps or (runs_root() / 'sweeps' / (sid + '.json')).exists():
            n += 1
            sid = '%s-%d' % (base, n)
        return sid

    def _sweep_write(self, job, done=False):
        try:
            _write_atomic(job.path, json.dumps(job.table(done), indent=1, default=str))
        except OSError as e:
            _log('sweep %s: table not written: %s' % (job.id, e))

    @staticmethod
    def _sweep_table(sid):
        """A sweep's table from its file; ValueError when there is none."""
        if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
            raise ValueError('no seed sweep %s: an id looks like sw-20261221-153000' % sid)
        path = runs_root() / 'sweeps' / (sid + '.json')
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('no seed sweep %s (no table at %s)' % (sid, path)) from None

    def _sweep_feed(self, text, line=None):
        """A line in the viewer's feed from the engine, as the play check posts its block (playcheckops.py)."""
        try:
            self.actions.record('engine', 'seed_sweep', {'text': text}, {'lines': [line or text]}, 0,
                               self._frame_now())
        except Exception:
            pass
