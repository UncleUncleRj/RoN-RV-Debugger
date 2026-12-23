"""planrun.py: the plan's runner: one match's standing orders at work (docs/standing-orders.md, sections 4, 8 and 9).

Runner holds what belongs to one match (the book, the sync desk, the reporter, the wakes) and the thread `plan-run`
that works on it: about once a second a step reads the match, lets the book judge and decide, sends the orders one by
one through the daemon's normal path, and publishes a report when one is due or something should wake the agent. The
op `plan` (planops.py) changes the book, reads the desk and does a step of its own that sends nothing (refresh).
The step also moves the camera (plancamera.py), outside all the locks below.

Threads and locks. Four kinds of thread meet here: the runner, a `plan` call, a direct order, and the window. A
thread that holds one of these takes only what stands below it:
  1. PlanOps._PLAN_LOCK   one handshake at a time; the runner never takes it
  2. Runner._stepping     one step at a time: the runner's, or a refresh
  3. the order turn       orderturns.Turns: the runner from its last check of an order to the answer in the book; a
                          direct order for as long as it runs
  4. Runner.lock          the book, the reporter and the wakes; the runner holds it through a tick, which asks the game
  5. leaves               the desk's, GameAsk's and ViewReader's own locks, the match key's, the game's calls, the
                          Recorder's: none of them calls back into the plan
So nobody may wait for a turn while holding Runner.lock, and the test a sleeping call gives the desk takes no lock.
The runner never takes Daemon.life: a start or a stop does not wait for it, it finds the match gone. A hold waits for
none of these (plan.Book.hold): it counts at once, also while a tick asks a slow game.

The thread ends with its match or with the daemon (`exiting`), and is a daemon thread, so it never holds up the exit.
"""
import threading
import time
from dataclasses import replace

import plan
import planask
import plancamera
import plansync
import planview
import planwakes
import planwatch
import sweep
from boardops import ONLINE_JOB_MS
from daemonutil import _log
from plan import ViewError
from planreport import WHY_CAP, Reporter, quiet_words
from planwords import ids_of
from units import FIRST_BUILDING_ID

STEP_S = 1.0            # wall seconds between steps
STEP_MAX_S = 4.0        # and online at most, while the reads cost the game too much
BUSY_S = 15.0           # a refresh waits this long for the step under way
GONE = 'the rules and orders are gone'
NEW_MATCH = 'HANDSHAKE ENDED: a new match started; ' + GONE
GAME_ENDED = 'HANDSHAKE ENDED: the game ended; ' + GONE
MATCH_OVER = 'HANDSHAKE ENDED: the match is over; ' + GONE


class Runner:
    """One match's plan. book, reporter, wakes and view are used under `lock`; the desk has its own."""

    def __init__(self, daemon, key, rules):
        self.d, self.key = daemon, key          # key: GroupOps._match_key
        self.book, self.desk, self.reporter = plan.Book(rules), plansync.Desk(), Reporter()
        self.wakes, self.watch = planwakes.Wakes(), planwatch.Watch()
        self.reader, self.ask = planview.ViewReader(daemon), planask.GameAsk(daemon)
        self.camera = plancamera.Camera(daemon)
        self._status = None                     # the step's, when the match was read
        self.lock = threading.RLock()
        self.view = None                        # the last one read
        self.ended = None                       # the HANDSHAKE ENDED line, once the match is not this one any more
        self.end_told = None                    # the last call that was answered with it
        self.thread = None
        self.kick = threading.Event()           # there is something to do now
        self.interval = STEP_S
        self._stepping = threading.Lock()
        self._t, self._paused = 0.0, False      # the match's clock as the step sees it; for the holder of _stepping
        self._trouble = None                    # why the last step failed
        self._check = False                     # something was missed: hold every order against the next view
        self._filtered = None                   # whether the last view was read with Matrix Vision off
        self._hold_told = ''
        self._modal = False
        self._outcome = None

    # -- the thread -----------------------------------------------------------------------------------------------
    def ensure(self):
        """The thread runs; started again when it had stopped."""
        if self.thread and self.thread.is_alive():      # without the lock, which it may hold for long
            return
        with self.lock:
            if self.stopping() or (self.thread and self.thread.is_alive()):
                return
            self.thread = threading.Thread(target=self._loop, name='plan-run', daemon=True)
            self.thread.start()

    def stopping(self):
        return self.ended is not None or self.d.exiting

    @property
    def failing(self):
        """Whether the last step failed: nothing of the runner's gets done then."""
        return self._trouble is not None

    def _loop(self):
        self.d._plan_thread_state()
        while not self.stopping():
            began = time.monotonic()
            self.step()
            self.kick.wait(max(0.05, self.interval - (time.monotonic() - began)))
            self.kick.clear()
        self.reader.close()

    def end(self, line):
        """This match is over for the plan: a sleeping call gets the line."""
        with self.lock:
            if self.ended is None:
                self.ended = line
                self.desk.reset(line)
        self.kick.set()
        if self.thread is None:                 # no loop to close it
            self.reader.close()

    # -- one step -------------------------------------------------------------------------------------------------
    def step(self):
        """One pass of the runner. Nothing that goes wrong in it stops the runner; what it was is told."""
        with self._stepping:
            self._status = None
            try:
                self._step()
            except ViewError as e:
                self._failed(str(e))
            except Exception as e:
                _log('plan: a step failed: %s: %s' % (type(e).__name__, e))
                self._failed('%s: %s' % (type(e).__name__, e))
            status, view, worn = self._status, self.view, dict(self.watch.worn)
        if status is not None and view is not None and not self.stopping():
            self.camera.step(view, status, worn)

    def _step(self):
        self._beat()
        status = self.glance()
        if status is None:
            return
        self._clock(status)
        self._tell_hold()
        self._tell_modal(status)
        broke = ''
        if self.d._plan_blind():
            self.book.forget_runs()             # what the agent's rules work out is on a view from before the switch
            self._check = True                  # no events come meanwhile
            self._due_unread()
        elif self.view is None or self._t != self.view.t or self._trouble or self._check or \
                self._filtered != planview.filtered_now(self.d):    # in a pause too: what is seen is another now
            view = self._read(status)
            for send in self._tick(view):
                broke = self._send(send, view, broke)
                self._beat()
            self._take_in(view)
        if broke:
            raise ViewError(broke)
        self._trouble = None
        if not self.d._plan_blind():
            self._status = status
            self._check_play()
        self._publish()
        self.desk.stamp(self._t, self._paused)

    def _beat(self):
        """The runner is alive, at the time it last reported on: the time of a step under way is stamped at its end,
        after the report that may be due in it."""
        self.desk.stamp(self.view.t if self.view else self._t, self._paused, self._trouble)

    def _failed(self, why):
        self._trouble, self._check = why, True
        with self.lock:
            self.reporter.remark('the match could not be read for a while (%s); every order is checked again' % why)
        self.desk.stamp(self._t, self._paused, why)

    def glance(self):
        """The game's status when this match still plays; None when it does not: the plan has ended then. Any thread
        may look: nothing of the runner's own is changed."""
        d = self.d
        if self.stopping():
            return None
        g = d.game
        if g is None or not g.alive() or not g.rpc:
            return self.end(GAME_ENDED)
        with planview.one_error():
            if getattr(g, 'link_dead', lambda: False)():
                raise ViewError('the game does not answer')
            status = g.rpc.status()
            key = d._match_key(g)
        if key != self.key:
            return self.end(NEW_MATCH)
        if not status.get('playing'):
            if status.get('saving'):
                raise ViewError('the game writes a save')
            return self._over()
        return status

    def _clock(self, status):
        """The step's time; only whoever holds _stepping sets it."""
        self._t, self._paused = int(status.get('frame') or 0) / 15.0, bool(status.get('paused'))

    def _over(self):
        """The match has ended: what was not handed over yet and a last report go out with the line."""
        with self.lock:
            if self.ended is None:
                texts = self.desk.drain()
                if self.view is not None:
                    self._flush()
                    texts.append(self.reporter.text(self.desk.number + 1, self.view, self.book, 'the match is over'))
                    self.d._plan_woke('the match is over', self.view.frame)
                self.end('\n'.join(texts + [MATCH_OVER]))

    def _read(self, status=None):
        with self.lock:
            sites = self.book.sites()
        self._filtered = planview.filtered_now(self.d)
        view = self.reader.read(sites=sites)
        slow = status is not None and status.get('mp') and self.reader.job_ms > ONLINE_JOB_MS
        self.interval = min(self.interval * 2, STEP_MAX_S) if slow else STEP_S
        return view

    def _tick(self, view):
        with self.lock, self.ask.tick(view, self.key):
            lost = self.reader.lost_events
            if lost:
                self.reporter.remark('some events were lost, so what was built, trained or lost may be missing; every '
                                     'order was checked again')
            if lost or self._check:
                self.book.tick(view, self.ask, barred=True, gap=True)       # the events there are, before the check
                self.book.resync(view, self.ask)
                view = replace(view, events=[])
                self._check = False
            return self.book.tick(view, self.ask, barred=view.paused or bool(self.d._plan_barred()))

    def _send(self, send, view, broke=''):
        """One order out through the daemon's normal path, and its answer into the book, which hears of every send
        whatever goes wrong here. broke: why the checks failed for a send before it; it is held then without asking
        the game again. Returns that, or why they failed now, or ''."""
        if broke:
            self._answer(send, {'ok': False, 'held': broke}, view)
            return broke
        answered = False
        try:
            with self.d._order_turns.runner(self.stopping) as turn:
                with self.lock:
                    now, why = self.book.ready(send)
                if not turn or self.stopping():
                    why = 'the plan ended'
                elif not why:
                    why = self.d._plan_barred() or self._moved_on()
                reply = {'ok': False, 'held': why} if why else self._dispatch(now)
                answered = True
                self._answer(now or send, reply, view)
        except Exception as e:
            broke = '%s: %s' % (type(e).__name__, e)
            _log('plan: the checks before a send failed: %s' % broke)
            if not answered:
                self._answer(send, {'ok': False, 'held': broke}, view)
            return broke
        houses = [i for i in ids_of(send.want.args) or () if i >= FIRST_BUILDING_ID]
        if houses and not why:
            self.ask.forget(houses)
        return ''

    def _dispatch(self, send):
        try:
            return self.d._plan_dispatch(send, self.key)
        except Exception as e:
            _log('plan: a dispatch failed: %s: %s' % (type(e).__name__, e))
            return {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}

    def _answer(self, send, reply, view):
        with self.lock:
            try:
                self.book.answered(send, reply, view)
            except Exception as e:
                why = '%s: %s' % (type(e).__name__, e)
                _log('plan: an answer could not be worked in: %s' % why)
                self.book.unanswered(send, reply, why)

    def _moved_on(self):
        g = self.d.game
        return '' if g is not None and self.d._match_key(g) == self.key else 'a new match started'

    def _take_in(self, view):
        """What the view brings into the report and the wakes; after the answers of the step's sends."""
        with self.lock, self.ask.tick(view, self.key):
            self.view = view
            self.reporter.note(view, self.book)
            found = self.watch.see(view, self.book)
            if not self.d._plan_barred():       # it presses nothing, but goes through the person's selection
                try:
                    found += self.watch.offers(view, self.ask)
                except ViewError:
                    pass                        # it is asked again
            found += [planwakes.Wake('soon', text) for text in self.reporter.race.overtaken()]
            outcome = sweep.outcome(self.reader.rows)
            if outcome and outcome != self._outcome:
                found.append(planwakes.Wake('now', 'the match is decided: %s' % outcome))
            self._outcome = outcome
            for w in found:
                self.wakes.add(w.kind, w.text, view.t, w.key, w.told, w.size)
            for line in self.watch.remarks():
                self.reporter.remark(line)

    def _check_play(self):
        """The play check that is due: what it finds broken wakes the agent (playcheckops.py)."""
        if self.view is None or self.d._plan_barred():
            return
        line = self.d._play_check_wake()
        if line:
            with self.lock:
                self.wakes.add('soon', line, self._t, key='playcheck')

    def _tell_modal(self, status):
        modal = bool(status.get('modal'))
        if modal and not self._modal:
            with self.lock:
                self.wakes.add('now', 'a window waits for an answer (modal reads it)', self._t)
        self._modal = modal

    # -- hold -----------------------------------------------------------------------------------------------------
    def holding(self):
        """Why nothing is sent now; '' when orders go out."""
        if self.book.held:
            return 'the person holds the orders' if self.book.held_by_person else 'on hold until {hold: false}'
        return self.d._plan_barred()

    def _tell_hold(self):
        with self.lock:
            why = self.holding()
            if why != self._hold_told:
                self.reporter.remark('HOLD: %s; nothing is sent' % why if why else 'the hold is over: orders go out')
            self._hold_told = why

    # -- reports --------------------------------------------------------------------------------------------------
    def _publish(self):
        """The report that is due; or an early one, when something wakes the agent and no report waits for it."""
        with self.lock:
            view = self.view
            if self.stopping() or view is None or self.d._plan_blind():
                return
            if self.desk.due(view.t):
                self._flush()
                self.desk.publish(self._text(quiet=self.desk.quiet), view.t, False)
            elif not self.desk.unhanded:
                why = self.wakes.ready(view.t)
                if why:
                    if len(why) > WHY_CAP:      # the first line cuts it
                        self.reporter.remark(why)
                    self.desk.publish(self._text(why), view.t, True)
                    self.d._plan_woke(why, view.frame)

    def _flush(self):
        """What waited to wake the agent goes into the report being made: it does not wake for it again."""
        for text in self.wakes.flush(self.view.t):
            self.reporter.remark(text)

    def _text(self, why='', quiet=0):
        return self.reporter.text(self.desk.number + 1, self.view, self.book, why, quiet)

    def _due_unread(self):
        """The report when the switches keep the match from being read: only that."""
        with self.lock:
            if self.desk.due(self._t):
                self.desk.publish('REPORT %d: HOLD: %s; the match is not read and nothing is sent%s' % (
                    self.desk.number + 1, self.holding(), quiet_words(self.desk.quiet)), self._t, False)

    # -- for the op -----------------------------------------------------------------------------------------------
    def early(self, why='', call=None, wait_s=2.0):
        """The report as it stands, published and handed over with any that wait to `call`: the desk's answer. None
        when there is nothing to make it from or the runner is in the middle of something for longer than wait_s. The
        desk cannot have a reset waiting here: only end() resets it, under this lock."""
        if not self.lock.acquire(timeout=wait_s):
            return None
        try:
            if self.ended is not None or self.view is None:
                return None
            self._flush()
            return self.desk.now(self._text(why), self.view.t, call)
        finally:
            self.lock.release()

    def refresh(self, wait_s=BUSY_S):
        """Drops what was worked out, reads the match and holds every order against it, sending nothing: the lines on
        what that changed, or None when the plan has ended. ViewError when the game cannot be read."""
        if not self._stepping.acquire(timeout=wait_s):
            raise ViewError('the runner still waits for the game')
        try:
            status = self.glance()
            if status is None:
                return None
            self._clock(status)
            if self.d._plan_blind():
                raise ViewError(self.d._plan_barred())
            self.reader.forget()
            self.ask = planask.GameAsk(self.d)
            view = self._read()
            with self.lock:
                with self.ask.tick(view, self.key):
                    self.book.tick(view, self.ask, barred=True, gap=True)
                    changed = self.book.resync(view, self.ask)
                self._trouble, self._check = None, False
                self._take_in(view)
            self.desk.stamp(view.t, view.paused)
            self.desk.put_off(view.t)           # a full report follows, and the handshake says before it when the next is
            return changed
        except ViewError as e:
            self._failed(str(e))
            raise
        except Exception as e:
            self._failed('%s: %s' % (type(e).__name__, e))
            raise ViewError('%s: %s' % (type(e).__name__, e)) from e
        finally:
            self._stepping.release()

    def full(self, changed, call=None, discard=False):
        """The full report, published and handed over with the reports that wait, or instead of them (discard). None
        when the plan has ended. Like early(): 'pending' when `call` is not the last one any more."""
        with self.lock:
            if self.ended is not None:
                return None
            why = self._hold_told = self.holding()
            if why:
                self.reporter.remark('HOLD: %s; nothing is sent' % why)
            self._flush()
            text = self.reporter.full(self.desk.number + 1, self.view, self.book, changed)
            return self.desk.now(text, self.view.t, call, discard)
