"""planops.py: PlanOps: the op `plan`: standing orders, and the reports the agent sleeps for (docs/standing-orders.md).

The first call of a match is the handshake: it makes the match's planrun.Runner (`_plan`), which works from then on by
itself. Every later call changes its rules and orders and sleeps until there is something to tell. The threads and the
order of the locks: planrun.py.

A long sleep is taken in slices. Every answer names its call: {'pending': True, 'call': n} when the slice is over, and
cont=True with call=n goes on with the same sleep, applying nothing again; {'lines', 'call': n} ends the call. A call can
be cancelled while its answer is on the way, so the caller says with `got` which call's last answer it has (n of the
{'lines'} it passed on; nothing before the first). Reports and the HANDSHAKE ENDED line that went out with another call
are given again with the next one; cont=True for a call that is answered gives that answer again. {'lines'} without a
call: there is no such call any more, and `got` starts over.

What a call brings beside orders (an answer to the person, a lesson, notes for the next player: _plan_bring) goes in once,
before its first slice, and the lines on it come first in its answer.

The person's side is here too: the op `plan_hold`, their Hold and Go on (the viewer's button only), the window's status
of the standing orders, and the wakes, each of which the action feed shows.

What the daemon's other parts ask of the plan is here too: whom a direct `take` leaves alone, and which units were
ordered directly. The runner's own orders go through Daemon._dispatch as source 'plan', which nothing trusts: the You
gate and both switches check each one as they check the agent's.
"""
import collections
import itertools
import threading
import time

import codedeps
import planbrief
import plancustom
import planrules
import planrun
import plansync
import routines
from board import gametime
from daemonutil import _log
from plan import BUDGET, ViewError
from planwords import GoalMean
from rules import PLAY_MODES, SIGHT_MODES, mode_rule
from units import FIRST_BUILDING_ID

SOURCE = 'plan'
SLEEP_S = 300.0         # wall seconds a call sleeps at most
LOADING_S = 180.0       # and waits for a match that loads
READING_S = 15.0        # and for one that plays but cannot be read yet
LOOK_S = 0.25           # how often a handshake that waits looks again
TRY_S = 3.0             # a call tries out rules the agent wrote for this long, and refuses those left; with the last
                        # one's own time that stays under planclient.ANSWER_S
LOCK_S = 5.0            # a call waits this long at a time for what another one, or the runner, is doing;
                        # under planclient.ANSWER_S, so that the engine's own line comes
NO_HANDSHAKE = 'NO HANDSHAKE: call plan({handshake: {every: 60}}) first'
NEWER = 'a newer plan call took over'
SLEEP_ON = 'plan({}) to sleep until the next report'        # ends an answer that came without the sleep
ENGINE_AGAIN = 'HANDSHAKE ENDED: the engine started again; ' + planrun.GONE


def plan_rules():
    """The rules the agent can set: name -> the rule (plan.Book)."""
    return planrules.all_rules()


def _list(value):
    """What a call gave for a list argument; one thing alone counts as a list of it."""
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _text(value):
    """A text argument without the blanks around it, '' for none."""
    return str(value or '').strip()


def _every(value, what, intro=False):
    """The sync times of {every: S}, None when it names none. intro: it may hold {intro: true} too."""
    if value is None or value is True:
        return None
    if not isinstance(value, dict) or set(value) - ({'every', 'intro'} if intro else {'every'}) or \
            not isinstance(value.get('intro') or False, bool):
        raise ValueError('%s is {every: game seconds%s}' % (what, ', intro: true' if intro else ''))
    return None if value.get('every') is None else plansync.check_every(value['every'])


class _Call:
    """One call of the agent's, over all its slices."""

    def __init__(self, number, shake, every, changes, now, resync):
        self.number, self.answer = number, None     # the answer that ended it
        self.began = time.monotonic()
        self.shake, self.every = shake, every       # shake: a handshake not answered yet
        self.changes = changes                      # Book.change's arguments
        self.now, self.resync = now, resync
        self.applied = self.hold_in = False         # hold_in: its hold counts already
        self.refused = []                           # lines on rules the agent wrote that did not pass their check
        self.tried = {}                             # and for those that did: name -> the line on their first run
        self.reading = None                         # since when the match plays but cannot be read
        self.told = []                              # the lines on what it brought beside orders, which is in already
        self.notes = None                           # the notes among that
        self.intro = None                           # a handshake's: (guides folder, the notes before this call)

    def asks(self):
        """Whether it changes anything beside a hold that counts already."""
        changes = self.changes
        return self.every is not None or changes['hold'] is not None or bool(self.refused) or any(
            changes[k] for k in ('rules', 'orders', 'drop', 'first'))

    def not_in(self):
        return 'nothing %sof this call went in%s' % ('else ' if self.told else '',
                                                     ' but the hold' if self.hold_in else '')

    def gave_way(self):
        """The line for a call that a newer one overtook."""
        return NEWER if self.applied or not self.asks() else '%s; %s; send it again' % (NEWER, self.not_in())


class _Wait(Exception):
    """The handshake cannot be answered yet; the text says why."""


class PlanOps:
    """Daemon mixin: the op `plan` and the hooks of the other ops."""
    _PLAN_LOCK = threading.Lock()       # one handshake at a time (planrun.py, "Threads and locks")

    def _plan_init(self):
        self._plan = None               # the match's planrun.Runner, from its handshake on
        self._plan_call = None          # the last _Call: an older one that still sleeps gives way to it
        self._plan_before = None        # and the one before it, which may come back for its next slice
        self._plan_numbers = itertools.count(1)
        self._plan_told = collections.deque(maxlen=plansync.KEEP + 1)       # what the timeline has already
        self._plan_notes = None         # (match key, text): what a player left for the one after it
        self._plan_guides = None        # the guides folder the MCP server named last: a program's order.plan has none

    # -- the op ---------------------------------------------------------------------------------------------------
    def op_plan(self, rules=None, orders=None, drop=None, undo=False, first=None, hold=None, handshake=None, sync=None,
                now=False, resync=False, reply=None, to=None, check=False, lesson=None, notes=None, guides=None,
                cont=False, call=None, got=None, slice_s=None):
        """Standing orders. handshake {every}: the first call of a player in a match. rules, orders: to add; drop:
        rules by name and orders by number, 'orders' for all, undo: and take them back; first: order numbers to the
        front; hold: send nothing until false; sync {every}: other sync times. Then it sleeps until the next report;
        now: the report as it stands; resync: read everything anew and give the full report. reply, to, check: an
        answer to the person, as op_reply's text, to and check; a bad one refuses the whole call. lesson: a line for
        the guide's lessons; notes: for the next player of this match, alone they are answered at once when it was asked to hand over; handshake
        {intro: true}: planbrief.blocks with its answer; guides: the folder of the agent's guides, from the MCP server.
        slice_s, cont, call, got: above."""
        if cont:
            number, call = call, self._plan_call
            if call is None:
                return self._plan_say(ENGINE_AGAIN)
            why = self._plan_no_cont(call, number, got)
            if why:
                return dict(self._plan_say(why), call=number)
            if call.answer is not None:
                return dict(call.answer)
        else:
            shake = handshake is not None and handshake is not False
            changes = {'rules': _list(rules), 'orders': _list(orders), 'drop': _list(drop), 'undo': bool(undo),
                       'first': [int(n) if str(n).isdigit() else n for n in _list(first)], 'hold': hold}
            every = _every(handshake, 'handshake', intro=True) if shake else None
            given = _every(sync, 'sync')
            held = self._sweep_holds('order.plan')
            if held and not shake:
                raise RuntimeError(held)
            before = self._plan_notes
            guides = self._plan_guides = guides or self._plan_guides
            told = self._plan_bring(reply, to, check, lesson, notes, guides)
            call = _Call(next(self._plan_numbers), shake, every if given is None else given, changes, bool(now),
                         bool(resync))
            call.told, call.notes = told, notes
            if isinstance(handshake, dict) and handshake.get('intro'):
                call.intro = guides, before
            self._plan_before = self._plan_call
            self._plan_call = call              # before settle: an older call takes nothing from here on
            quiet = not (shake or call.asks() or sync is not None or now or resync)
            self._plan_settle(got, call, quiet)
            if _text(notes) and quiet and not _text(reply) and self._plan_handing_over():
                call.answer = dict(self._plan_say(*told), call=call.number)
                return dict(call.answer)
        answer = dict(self._plan_work(call, slice_s), call=call.number)
        if 'lines' in answer:
            answer['lines'] = call.told + answer['lines']
            call.answer = answer
        return answer

    def _plan_bring(self, reply, to, check, lesson, notes, guides):
        """Puts in what a call brings beside orders: the lines for its answer. ValueError, and nothing is in, when the
        answer to the person cannot be given as asked."""
        lines = []
        if _text(reply):
            lines.append(self._plan_reply(reply, to, check))
        elif check or to not in (None, '', []):
            raise ValueError('to and check go with reply, the text for the person')
        if _text(lesson):
            lines += planbrief.keep_lesson(guides, lesson).split('\n')
        if _text(notes):
            g = self.game
            if g is None or not g.alive():
                return lines + ['notes not kept: there is no game']
            self._plan_keep_notes(self._match_key(g), notes)
            lines.append('notes kept')
        return lines

    def _plan_reply(self, reply, to, check):
        """Shows the answer to the person: its line. A `to` that names no message refuses no turn: the text is shown
        without a number, and the line says so."""
        try:
            self.op_reply(reply, to, bool(check))
            return 'reply shown'
        except ValueError as e:
            why = str(e)
            if not why.startswith('no message #'):
                raise
        self.op_reply(reply, None, bool(check))
        return 'reply shown without a number: %s' % why

    def _plan_handing_over(self):
        """Whether the playing agent was asked to hand over: only then notes alone are answered at once, so it can
        end; at any other time a call with nothing but notes is a turn and sleeps until the report."""
        meter = getattr(self, 'agent_use', None)
        try:
            return bool(meter is not None and meter.handover_asked())
        except Exception:
            return False

    def _plan_keep_notes(self, key, notes):
        self._plan_notes = key, _text(notes)[:planbrief.NOTES_MAX]

    def _plan_no_cont(self, call, number, got):
        """Why cont=True with this number goes on with nothing, '' when it does with `call`, the last one."""
        if number != call.number:
            before = self._plan_before
            if before is not None and number == before.number:
                return '\n'.join(before.told + [before.gave_way()])
            return NEWER if isinstance(number, int) and number < call.number else \
                'cont goes with the call number of the pending answer; call plan({}) to sleep on'
        if call.answer is not None and got == number:
            return 'call %d is answered; call plan({}) to sleep on' % number
        return ''

    def _plan_settle(self, got, call, quiet):
        """A new call came: what the last answer told is given again unless `got` says that it arrived. quiet: the call
        brings nothing for the plan, so the next report may come later (plansync.py)."""
        runner = self._plan
        if runner is not None:
            runner.desk.settle(got, call.number, quiet)
            if runner.ended is not None and runner.end_told is not None and runner.end_told == got:
                self._plan = None

    def _plan_work(self, call, slice_s):
        if call.shake:
            return self._plan_shake(call, slice_s)
        runner = self._plan
        if runner is None:
            return self._plan_say(NO_HANDSHAKE)
        try:
            runner.glance()                     # a new match is noticed before anything is applied to it
        except ViewError:
            pass                                # the runner sees it too, and the desk says so
        if runner.ended is None and not call.applied:
            end = time.monotonic() + LOCK_S
            tried = self._plan_own_rules(runner, call)
            if tried and slice_s is not None and time.monotonic() >= end and not self._plan_passed(runner, call):
                return {'pending': True}        # trying them out took this slice
            while True:
                refused = self._plan_apply(runner, call, LOOK_S)
                if refused is not None:
                    break
                if runner.ended is not None:
                    return self._plan_over(runner, call)
                if self._plan_call is not call:
                    return self._plan_say(call.gave_way())
                busy = 'the runner is busy with the game: ' + call.not_in()
                if self.inbox.waiting():
                    return self._plan_say('a message for you; %s; answer, then send it again' % busy)
                if self.exiting or time.monotonic() - call.began >= SLEEP_S:
                    return self._plan_say(busy)
                if slice_s is not None and time.monotonic() >= end:
                    return {'pending': True}
            call.applied = True
            runner.ensure()
            runner.kick.set()
            if call.resync:
                return self._plan_resync(runner, call, refused)
            if call.now:
                return self._plan_early(runner, call, '', refused)
            if refused:                         # at once: the agent mends it, or sees what its own rule would do
                return self._plan_say(*refused, SLEEP_ON)
        return self._plan_sleep(runner, call, slice_s)

    def _plan_say(self, *lines):
        return {'lines': [line for text in lines for line in text.split('\n')]}

    def _plan_tell(self, texts, head=()):
        """The answer with reports or the desk's own lines, which the run's timeline keeps too."""
        for text in texts:
            if text in self._plan_told:         # given again
                continue
            self._plan_told.append(text)
            try:
                if self.recorder is not None:
                    self.recorder.handed_over(text)
            except Exception:
                pass                            # the timeline is a record: the agent gets its report without it
        return self._plan_say(*head, *texts)

    @staticmethod
    def _plan_hold_now(runner, call):
        """The call's hold counts at once; it needs no lock."""
        if call.changes['hold']:
            runner.book.hold()
            call.changes['hold'], call.hold_in = None, True

    def _plan_passed(self, runner, call):
        """Whether nothing of this call may go in any more: a newer one has the say, or the match is over. For
        certain only with the runner's lock held."""
        return self._plan_call is not call or runner.ended is not None

    def _plan_own_rules(self, runner, call):
        """The call's rules that the agent wrote, each checked and run once with nothing sent: a plancustom.CustomRule
        takes the place of its entry, or a line says why it is refused. On the call's own thread and with none of the
        runner's locks held, for a run may take seconds: what went on meanwhile is for _plan_apply to see. Returns
        whether there were any."""
        def own(entry):
            return isinstance(entry, dict) and entry.get('rule') == plancustom.KIND
        if not any(own(entry) for entry in call.changes['rules']):
            return False
        self._plan_hold_now(runner, call)
        end, rules = time.monotonic() + TRY_S, []
        for entry in call.changes['rules']:
            if not own(entry):
                rules.append(entry)
                continue
            try:
                rules.append(self._plan_own_rule(runner, call, entry, end))
            except Exception as e:              # whatever goes wrong with one rule refuses that one
                call.refused.append('rule %s: %s' % (entry.get('name') or plancustom.KIND,
                                                     e.args[0] if e.args else type(e).__name__))
        call.changes['rules'] = rules
        try:
            runner.glance()                     # a match that began meanwhile
        except ViewError:
            pass
        return True

    def _plan_own_rule(self, runner, call, entry, end):
        def saved(name):
            return self.memory.get(routines.check_name(name))['code']

        def bridge(path, args):
            return self.api_call(path, args, source=SOURCE)
        rule = plancustom.read(entry, plan_rules(), saved, bridge)
        ok, why = codedeps.status()
        if not ok:
            raise RuntimeError(why)
        left = end - time.monotonic()
        if left <= 0:
            raise RuntimeError('not tried: the rules before it took too long; send it again')
        still = plancustom.still_running()
        if still:                               # each one more could keep another processor core
            raise RuntimeError('not tried: the code of rule %s did not stop and still runs; no rule of yours goes in '
                               'while it does, which may last until the engine starts again; the ready-made rules and '
                               'orders still work' % still)
        if not runner.lock.acquire(timeout=left):
            raise RuntimeError('not tried: the runner is busy with the game; send it again')
        try:
            view = runner.book.as_seen(runner.view)
        finally:
            runner.lock.release()
        orders = rule.dry_run(view, runner.ask)
        call.tried[rule.name] = 'rule %s would now %s' % (rule.name, 'order: ' + ' | '.join(orders) if orders else
                                                          'order nothing')
        return rule

    def _plan_apply(self, runner, call, wait_s=LOCK_S):
        """Puts the call's changes in: the lines on what was refused and what went in, with what rules the agent wrote
        would order now; [] when nothing was refused and there is no such rule.
        None when they are not in, for the runner's lock was not free for wait_s or the call has been passed
        (_plan_passed): only a hold is in then, for it needs no lock."""
        book, changes = runner.book, call.changes
        self._plan_hold_now(runner, call)
        if not call.asks():
            return []
        if not runner.lock.acquire(timeout=wait_s):
            return None
        try:
            if self._plan_passed(runner, call):
                return None
            if call.every is not None:
                runner.desk.set_every(call.every, runner.view.t)
            known = {o.number for o in book.orders}
            refused = call.refused + book.change(**changes)
            if not refused and not call.tried:
                return []
            names = {e['rule'] for e in changes['rules'] if isinstance(e, dict) and e.get('rule') in book.rules_on}
            own = [e for e in changes['rules'] if isinstance(e, plancustom.CustomRule) and book.is_on(e)]
            names |= {rule.name for rule in own}
            went = ['order %d: %s' % (o.number, o.text) for o in book.orders if o.number not in known]
            went += ['rule %s' % n for n in sorted(names)]
        finally:
            runner.lock.release()
        for rule in own:                # why the pack did not do: the log shows which rule it lacks
            self._record('plan', {'rule': rule.name, 'every': rule.every, 'why': rule.why, 'code': rule.code},
                         {'lines': [call.tried[rule.name]]}, time.time())
        return ['refused: ' + line for line in refused] + (['went in: ' + ' | '.join(went)] if went else []) + [
            call.tried[rule.name] for rule in own]

    # -- the sleep ------------------------------------------------------------------------------------------------
    def _plan_sleep(self, runner, call, slice_s):
        if runner.ended is not None:            # before the inbox: news of the person's does not hide the end
            return self._plan_over(runner, call)
        left = SLEEP_S - (time.monotonic() - call.began)
        wait_s = left if slice_s is None else min(left, float(slice_s))

        def stop():                             # the desk's lock is held: no lock may be taken here
            return self.exiting or self._plan_call is not call or self.inbox.waiting()

        got = runner.desk.collect(max(0.0, wait_s), stop, call.number)
        if got['kind'] == 'report':
            return self._plan_tell(got['texts'])
        if got['kind'] == 'reset':
            return self._plan_over(runner, call)
        if got['kind'] == 'late':
            line = got['line']
            if runner.thread is not None and runner.thread.is_alive():
                line = line.replace(plansync.STOPPED, 'the runner waits for the game')
            return self._plan_tell([line])
        if self.exiting:
            return self._plan_say('the engine is closing')
        if self._plan_call is not call:
            return self._plan_say(NEWER)
        if self.inbox.waiting():
            return self._plan_early(runner, call, 'a message for you')
        if time.monotonic() - call.began >= SLEEP_S:
            return self._plan_say('no report yet: the next is due at %s, the match is at %s%s; call plan({}) again' % (
                gametime(runner.desk.next_due), gametime(runner.view.t), ' and paused' if runner.view.paused else ''))
        return {'pending': True}

    def _plan_early(self, runner, call, why, head=()):
        """The report as it stands, at once, after the lines of head."""
        got = runner.early(why, call.number)
        if got is not None:
            return self._plan_took(got, head)
        if runner.ended is not None:
            return self._plan_over(runner, call)
        return self._plan_say(*head, '%sthe report has to wait: the runner is busy with the game' % (
            why + '; ' if why else ''))

    def _plan_took(self, got, head=(), brief=()):
        """The answer with what the desk gave a call that made its own report; brief: texts between head and reports.
        When a newer call came meanwhile, that one gets the reports, and this one tells what became of its own
        changes."""
        return self._plan_tell(got['texts'], [*head, *brief]) if got['kind'] == 'report' else \
            self._plan_say(*head, NEWER)

    def _plan_over(self, runner, call):
        """The plan has ended with its match: the line that says why, after reports that were lost on their way. The
        ended runner stays until a later call shows that the line arrived."""
        runner.end_told = max(runner.end_told or 0, call.number)        # an older call may be at work still
        return self._plan_tell(runner.desk.drain(call.number) + [runner.ended])

    def _plan_resync(self, runner, call, refused):
        try:
            changed = runner.refresh(LOCK_S)
            got = runner.full(changed, call.number) if changed is not None else None
        except ViewError as e:
            return self._plan_tell(['RESYNC: the match cannot be read: %s' % e], refused)
        if got is None:
            return self._plan_over(runner, call)
        return self._plan_took(got, refused)

    # -- the handshake --------------------------------------------------------------------------------------------
    def _plan_shake(self, call, slice_s):
        end = time.monotonic() + (LOADING_S if slice_s is None else float(slice_s))
        while True:
            try:
                return self._plan_try(call)
            except _Wait as e:
                now = time.monotonic()
                over = now - call.began >= LOADING_S or call.reading is not None and now - call.reading >= READING_S
                if self._plan_call is not call:
                    call.shake = False
                    return self._plan_say('HANDSHAKE: ' + call.gave_way())
                if over or self.exiting:
                    call.shake = False
                    return self._plan_say('HANDSHAKE: %s' % e)
                if self.inbox.waiting():
                    call.shake = False
                    return self._plan_say('HANDSHAKE: a message for you; %s. %s: answer, then send this same '
                                          'handshake again' % (e, call.not_in().capitalize()))
                if now >= end:
                    return {'pending': True}
                time.sleep(min(LOOK_S, end - now))

    def _plan_try(self, call):
        """The handshake's answer; _Wait when it is too early for one."""
        if not self._PLAN_LOCK.acquire(timeout=LOCK_S):
            raise _Wait('another handshake waits for the game')
        try:
            why = self._plan_not_ready()
            if why:
                call.shake = False
                return self._plan_say('HANDSHAKE: %s' % why)
            return self._plan_meet(call)
        finally:
            self._PLAN_LOCK.release()

    def _plan_not_ready(self):
        """Why no plan can work now, '' when one can; _Wait while a match loads."""
        held = self._sweep_holds('order.plan')
        if held:
            return held
        if self.you_playing():
            return 'the person plays this game (You play): standing orders are for a match you play'
        g = self.game
        if g is None or not g.alive() or not g.rpc:
            return 'no match: there is no game; start one'
        try:
            status = g.rpc.status()
        except Exception as e:
            raise _Wait('the game does not answer (%s)' % e)
        if status.get('saving'):
            raise _Wait('the game writes a save')
        if not status.get('playing'):
            starting = self._starting_line(status)
            if starting:
                raise _Wait('no match yet: %s' % starting)
            return 'no match: %s' % ('the Conquer the World map is open and no battle plays' if self._on_ctw_map()
                                     else 'the game is at its menus')
        if mode_rule('order', {}, self.play_mode, self.sight) == 'refused':
            return '%s: the engine may give no orders, so play by the screen; only the person switches' % \
                PLAY_MODES[self.play_mode]
        return ''

    def _plan_meet(self, call):
        """The match plays: its runner, new or the one at work, reads everything and introduces the match."""
        g = self.game
        key, runner = self._match_key(g), self._plan
        if runner is not None and runner.ended is None and runner.key != key:
            runner.end(planrun.NEW_MATCH)
        new = runner is None or runner.ended is not None
        was = runner.ended.split('\n')[-1:] if new and runner is not None else []      # why the last plan ended
        if new:
            runner = planrun.Runner(self, key, plan_rules())
        try:
            changed = runner.refresh(LOCK_S)
        except ViewError as e:
            if new:
                runner.end('')
            call.reading = call.reading or time.monotonic()
            raise _Wait('the match cannot be read: %s' % e)
        if changed is None:
            raise _Wait('no match yet: it has just ended')
        if new:
            self._plan_told.clear()
            runner.desk.set_every(plansync.EVERY, runner.view.t)
            if call.hold_in:                    # it counted for a match that ended before the call was through
                runner.book.hold()
        self._plan = runner
        self._plan_own_rules(runner, call)
        refused = self._plan_apply(runner, call)
        if refused is None:
            raise _Wait('a new match started' if runner.ended is not None else 'the runner is busy with the game')
        call.shake, call.applied = False, True
        if _text(call.notes):                   # they came while this match still loaded, perhaps
            self._plan_keep_notes(key, call.notes)
        head = self._plan_intro(runner, new) + was
        got = runner.full(changed, call.number, discard=True)
        runner.ensure()
        runner.kick.set()
        if got is None:
            return self._plan_over(runner, call)
        return self._plan_took(got, head + refused, self._plan_brief(runner, call))

    def _plan_brief(self, runner, call):
        """The blocks a handshake with `intro` asks for; the run's timeline does not get them."""
        if call.intro is None:
            return []
        folder, before = call.intro
        return planbrief.blocks(folder, before[1] if before and before[0] == runner.key else '',
                                self._plan_row(runner).get('nation'), runner.view.t)

    @staticmethod
    def _plan_row(runner):
        """Your own row of the match's players."""
        return next(r for r in runner.reader.rows if r.get('player') == runner.view.me)

    def _plan_intro(self, runner, new):
        """The handshake's lines: who you are, when the first report comes, which rules there are."""
        row = self._plan_row(runner)
        team = row.get('team')
        who = 'You are player %d, %s (%s), %s' % (runner.view.me, row.get('name') or '?', row.get('nation') or '?',
                                                 'no team' if not isinstance(team, int) or not 0 <= team <= 3
                                                 else 'team %d' % (team + 1))
        with runner.lock:
            why, due = runner.holding(), runner.desk.next_due
        return ['HANDSHAKE: %s. %s. %s, %s' % (why or 'ready', who, PLAY_MODES[self.play_mode].removeprefix('Play-by-'),
                                             SIGHT_MODES[self.sight]),
                'sync every %g s: the %s report at %s' % (runner.desk.every, 'first' if new else 'next', gametime(due)),
                'rules you can set: %s (settings: api_reference({name: "plan"}))' % ' '.join(
                    [*plan_rules(), BUDGET, plancustom.KIND])]

    # -- the person's side ----------------------------------------------------------------------------------------
    def op_plan_hold(self, hold=None):
        """The person's Hold (hold true) and Go on (false), from the window's button. Hold counts at once, whatever the
        runner is doing; only Go on releases it. The agent is told of each press that changes something."""
        if self.source != 'viewer':
            raise RuntimeError('refused: plan_hold is the person\'s button; the agent holds with plan({hold: true})')
        if not isinstance(hold, bool):
            raise ValueError('hold is true or false')
        runner = self._plan_live()
        if runner is None:
            raise RuntimeError('there are no standing orders')
        book = runner.book
        if hold and not book.held_by_person:
            book.hold(by_person=True)           # a flag of its own: no lock, so a slow game does not delay it
            self._plan_press(runner, 'hold', 'Pressed Hold: the user stopped the standing orders. Nothing of them is '
                                             'sent until they press Go on; only they can release it.')
        elif not hold and book.held:
            if not runner.lock.acquire(timeout=LOCK_S):
                raise RuntimeError('the engine is busy with the game: press Go on again')
            try:
                own = book.held_by_agent
                book.change(hold=False, by_person=True)
            finally:
                runner.lock.release()
            self._plan_press(runner, 'go_on', 'Pressed Go on: the user released the standing orders%s; they go out '
                                              'again.' % (' (your own hold too)' if own else ''))
        return {'plan': self.plan_status()}

    def _plan_press(self, runner, kind, text):
        view = runner.view                      # its frame: asking the game could wait for it
        self.inbox.post(text, kind=kind, frame=view.frame if view else None)
        runner.kick.set()

    def plan_status(self):
        """The standing orders as the window's line shows them, None without a plan: rules set, orders not finished,
        whether they are held and by the person, and barred: 'you' or 'lmh' while the engine may send none. Read
        every second, so it takes no lock and asks the game nothing."""
        runner = self._plan_live()
        if runner is None:
            return None
        book = runner.book
        return {'rules': len(book.rules_on),
                'orders': sum(o.state in ('waiting', 'under way') for o in tuple(book.orders)),
                'held': book.held, 'by_person': book.held_by_person, 'barred': self._plan_bar()}

    # -- the runner's side ----------------------------------------------------------------------------------------
    def _plan_thread_state(self):
        """The runner thread's request state, as Daemon._dispatch sets it for a request."""
        self.source = SOURCE
        self._tl.recheck = self._tl.by_hand = None
        self._tl.playing = self._tl.on_map = self._tl.quiet = False
        self._tl.mode = 'run'

    def _plan_woke(self, why, frame):
        """Something wakes the agent before the sync time: the action feed shows it with its reason."""
        try:
            self.actions.record(SOURCE, 'plan_wake', {'why': why}, {}, 0, frame)
        except Exception as e:                  # the feed is a record: the wake goes out without it
            _log('plan: a wake could not be recorded: %s' % e)

    def _plan_bar(self):
        """What keeps the engine from sending orders: 'you' (You play), 'lmh' (the Play switch), '' nothing."""
        if self.you_playing():
            return 'you'
        return 'lmh' if mode_rule('order', {}, self.play_mode, self.sight) == 'refused' else ''

    def _plan_barred(self):
        """Why the engine may send no orders now, '' when it may; the dispatch of each order checks it again."""
        bar = self._plan_bar()
        if bar == 'you':
            return 'the person plays this game (You play)'
        return '%s allows no orders' % PLAY_MODES[self.play_mode] if bar else ''

    def _plan_blind(self):
        """Whether the switches keep the match from being read as well."""
        return mode_rule('units', {}, self.play_mode, self.sight) == 'refused'

    def _plan_dispatch(self, send, key):
        """A plan.Send through the daemon's normal path: its reply, with 'held' when the order did not run. key: the
        match of the runner that sends it, whose plan a new handshake may be replacing."""
        args = dict(send.want.args)
        op = args.pop('op', None) or ('army' if args.pop('army', None) else 'order')      # a rule's op: 'group'
        self._tl.plan_owner = send.want.text if send.undo else \
            'goal, %s' % send.owner if isinstance(send.owner, GoalMean) else \
            'rule %s' % send.owner if isinstance(send.owner, str) else 'order %d' % send.owner
        self._tl.plan_match, self._tl.plan_recorded = str(key), False     # for the action log's row
        try:
            rep, source = self._dispatch({'op': op, 'args': dict(args, _source=SOURCE)})
        finally:
            self._tl.plan_owner = None
        return rep if source is not None else dict(rep, held=str(rep.get('error')))

    # -- what the direct orders ask and tell ----------------------------------------------------------------------
    def _plan_live(self):
        runner = self._plan
        return runner if runner is not None and runner.ended is None else None

    def _plan_holds(self):
        """(unit ids, resources) a direct take leaves alone for the plan."""
        runner = self._plan_live()
        if runner is None or runner.view is None:
            return set(), set()
        with runner.lock:
            return runner.book.holds(runner.view.t)

    def _plan_ordered(self, ids, frame, site=None, build=None):
        """A direct order went out to these: the plan's orders lose the units, and its rules leave them alone. Not
        for the runner's own orders, whose answers the book gets. site: your building they are to build or repair;
        build: (type index, its name, x, y) of a new one."""
        runner = self._plan_live()
        if runner is None or self.source == SOURCE:
            return
        runner.desk.acted()                 # the reports come at `every` again: the agent is busy with the match
        units = {i for i in ids if i < FIRST_BUILDING_ID}
        if not units:
            return
        with runner.lock:
            runner.book.direct(units, (frame or 0) / 15.0 or runner.view.t, site=site, build=build)
