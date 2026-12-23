"""CodeOps: Code Mode's ops (docs/code-mode.md). run_code runs the agent's TypeScript program in the sandbox; each
API call the program makes comes back through api_call as an ordinary request (Daemon.dispatch; order.plan, which
sleeps, as planclient.py takes it), so the You gate and the switches check it on its own, and the person's messages go
once, with run_code's own reply. api_reference gives the API and the play guides (guides.py) in pieces. While a
seed sweep runs, api_call holds every call but the reads, memory.* and sweep.* (sweepops.py)."""
import json
import time

import codeapi
import codedeps
import guides as guidebook
import mcp_tools
import memoryapi
import planclient
import plantool
import resultcap
import sandbox
import sweepapi
import toon
from toolargs import check_args, clean

FRAMES_PER_S = 15       # the game's simulation frames per second of game time
MAX_TIMEOUT_MS = 600000 # a program's longest limit, 10 minutes
PLAN_MARGIN_S = 6.0     # order.plan returns this long before the program's limit, with no report if need be
GUIDE_GROUPS = ('nation ', 'normal play, with ')      # the words many headings of the guides begin with
TOOL_TEXT = 'plan'      # the name that api_reference answers with a tool's own text
PLAN_LATE = ('no report yet: this program\'s time is nearly up; call order.plan({}) again, or give run_code a longer '
             'timeout_ms')


def _game_time_line(f0, f1):
    """The game time a program took, from the frame counter before and after it."""
    if f0 is None and f1 is None:
        return 'game time: no game running'
    if f0 is None:
        return 'game time: the game started during the program (frame %d now)' % f1
    if f1 is None:
        return 'game time: the game stopped during the program'
    n = f1 - f0
    if n < 0:       # the frame counter starts again with each game
        return 'game time: the game restarted during the program (frame %d now)' % f1
    return 'game time: +%g s (%d frames)' % (round(n / FRAMES_PER_S, 1), n)


def _unseen(said, shown, limit=resultcap.LIMIT):
    """(the lines to add for order.plan's answers that `shown`, the program's value and log as they go out, lacks, the
    `got` of each answer the agent then has, the newest first). said: (lines, got) of each. A line counts as there as
    it is or as quoted text holds it. An answer is added whole and under its own head, the newest first in line for
    the `limit` characters; those left out are counted."""
    added, has, left_out = [], [], 0
    for answer, number in reversed(said):
        if not all(line in shown or json.dumps(line, ensure_ascii=False)[1:-1] in shown for line in answer):
            block = ['order.plan answered:'] + answer
            size = sum(len(line) + 1 for line in block)
            if size > limit:
                left_out += 1
                continue
            limit -= size
            added = block + added
        has.append(number)
    if left_out:
        added.append('order.plan: %d of its answers left out, too long to add here; return or log what you need of them'
                     % left_out)
    return added, has


def _function_lines(name):
    """api_reference's answer to `name`. 'plan' is the tool's full text, which a player's listing shortens;
    'order.plan' is its declaration."""
    if name == TOOL_TEXT:
        return [plantool.description()]
    text = codeapi.declaration(name)
    if text:
        return [text]
    if name in codeapi.VISIBLE:
        return ['%s is a tool of its own, not a function of a program' % name]
    near = codeapi.nearest(name)
    return ['no function %r%s. Namespaces: %s' % (name, '; nearest: ' + ', '.join(near) if near else '',
                                                  ', '.join(list(codeapi.NAMESPACES) + list(codeapi.EXTRA)))]


def _section_names(heads):
    """A file's headings in one line; the words a group of them begins with (GUIDE_GROUPS) stand only at its first."""
    out, last = [], None
    for head in heads:
        group = next((g for g in GUIDE_GROUPS if head.startswith(g)), None)
        out.append(head[len(group):] if group and group == last else head)
        last = group
    return ' | '.join(out)


def _guide_list(folder):
    """The guide files with their sections, then how to get more."""
    found = guidebook.sections(folder)
    lines = ['', 'Guides: file: its sections'] if found else []
    lines += ['%s: %s' % (file, _section_names(heads)) for file, heads in found.items()]
    return lines + ['', 'More: api_reference({name: "units.roster"}) one function in full%s.' % (
        '; ({guide: "nation Romans"}) one section, "strategy.md > defend" when two files have it, "ronplay.md" the lines '
        'above its sections; ({find: "oil"}) the lines with a word' if found else '')]


def _guide_lines(folder, name):
    """api_reference's answer to `guide`: the section under its place, and where else the name fits as well."""
    places = guidebook.places(folder, name)
    if not places:
        found = guidebook.sections(folder)
        if not found:
            return ['no guide files found (no ronplay.md)']
        return ['no section %r. The sections:' % name] + ['%s: %s' % (file, _section_names(heads))
                                                          for file, heads in found.items()]
    same = [p for p in places[1:] if p.partition(' > ')[2] == places[0].partition(' > ')[2]]
    return [places[0] + ':', guidebook.section(folder, name)] + ['also: ' + p for p in same]


class CodeOps:
    # API paths that are not tools ('memory.*', 'sweep.*') -> their handler: (ops, args) -> the value the program gets
    EXTRA_CALLS = {**memoryapi.CALLS, **sweepapi.CALLS}

    def op_api_reference(self, name=None, guide=None, find=None, guides=None):
        """The API and the play guides in pieces. name: one function, a namespace or 'all' as TypeScript, or 'plan',
        that tool's full text; guide: one section of the agent's knowledge files; find: their lines that match; none of
        them: the API's index and the guides' sections. guides: the folder of those files, from the caller (hidden from
        the agent)."""
        folder = guides or guidebook.folder()
        lines = []
        if name or not (guide or find):         # the guides are plain files: they need nothing of Code Mode
            ok, why = codedeps.status()
            if not ok and name and name != TOOL_TEXT:
                raise RuntimeError(why)
            lines += _function_lines(name) if name else ([codeapi.index()] if ok else []) + _guide_list(folder)
        if guide:
            lines += _guide_lines(folder, guide)
        if find:
            lines += guidebook.find(folder, find) or ['no line of the guides matches %r' % find]
        return {'lines': lines}

    def op_run_code(self, code, timeout_ms=60000, args=None, got=None):
        """Run one program; one at a time, and not while a call of the last one still runs (a plan rule's run counts for
        neither). -> lines (the value as TOON or the error, the program's log, the game time it took, the limit when it
        stopped there), value and error. got: as for the op plan, from the caller. What an order.plan was answered and
        the program neither returned nor logged is added to the lines (_unseen); plan_got: what `got` is after them."""
        ok, why = codedeps.status()
        if not ok:
            raise RuntimeError(why)
        if not isinstance(code, str) or not code.strip():
            raise ValueError('run_code needs the program text (code)')
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms < 1:
            raise ValueError('timeout_ms must be a whole number of milliseconds, at least 1')
        if timeout_ms > MAX_TIMEOUT_MS:
            raise ValueError('timeout_ms must be at most %d (10 minutes)' % MAX_TIMEOUT_MS)
        if not self._code_lock.acquire(blocking=False):
            raise RuntimeError('a program is still running (%s); wait for it' % (self._code_call or 'between calls'))
        try:
            left = sandbox.pending()
            if left:
                raise RuntimeError("the last program's %s is still finishing; try again in a moment" % left)
            # the program's calls run on the sandbox's threads; this request's own state (source, mode, flags) is
            # kept whatever they do, for run_code's own after_op
            saved = dict(vars(self._tl))
            f0 = self._frame_now()
            client = planclient.PlanClient(got, clock=time.monotonic)
            said = []                   # (lines, got) of each answered order.plan
            self._code_plan = (client, time.monotonic() + timeout_ms / 1000, said)
            try:
                res = sandbox.run(code, self.api_call, timeout_ms=timeout_ms, args=args)
            finally:
                self._code_plan = None
                vars(self._tl).clear()
                vars(self._tl).update(saved)
            f1 = self._frame_now()
        finally:
            self._code_lock.release()
        text = 'error: ' + res.error if res.error else toon.encode(res.value)
        shown = resultcap.cap(text, res.logs)
        said = list(said)               # a call the program's limit left running adds nothing from here on
        added, has = _unseen(said, shown)
        lines = shown.splitlines() + added + [_game_time_line(f0, f1)]
        if res.timed_out:
            lines.append('stopped at the %d ms limit' % timeout_ms)
        out = {'lines': lines, 'value': res.value, 'error': res.error}
        if has and has[0] != got:
            out['plan_got'] = has[0]
        return out

    def api_call(self, path, args, source='mcp'):
        """The sandbox's bridge: one API call -> {'v': the tool's data} or {'e': the line that refused it}. source:
        who makes it, 'mcp' for the agent's programs, 'plan' for a rule the agent wrote (plancustom.py), 'sweep' for a
        seed sweep's own collect program, which a running sweep does not hold (SweepOps._sweep_holds)."""
        if source != 'sweep':
            held = self._sweep_holds(path)
            if held:
                return {'e': held}
        handler = self.EXTRA_CALLS.get(path)
        if handler is not None:
            self.source = source        # this call's own thread: the handler can tell who asks
            try:
                return {'v': handler(self, args)}
            except (KeyError, RuntimeError, ValueError, TypeError) as e:
                return {'e': str(e.args[0] if isinstance(e, KeyError) and e.args else e)}
        name = codeapi.tool_of(path)
        if name is None:
            return {'e': 'no such function: %s' % path}
        if not isinstance(args, dict):
            return {'e': '%s takes one object of arguments' % path}
        tool = mcp_tools.BY_NAME[name]
        err = check_args(tool, args)
        if err:
            return {'e': err}
        rules = source == 'plan'            # a rule's run goes on beside the agent's program, whose call this is not
        if not rules:
            self._code_call = path
        try:
            if name == 'plan':
                rep = self._code_slices(clean(tool, args), source)
            else:
                rep = self.dispatch({'op': tool['op'], 'args': dict(clean(tool, args), _source=source)})
        finally:
            if not rules:
                self._code_call = None
        if rep.get('ok'):
            return {'v': rep.get('data')}
        return {'e': rep.get('error') or '%s failed' % path}

    def _code_slices(self, args, source):
        """order.plan: the op's slices until its answer, or until the program's limit is near. A call of a program
        that run_code does not run (a sweep's collect) keeps no `got`."""
        client, limit, said = planclient.PlanClient(), planclient.LIMIT_S, None
        if source == 'mcp' and self._code_plan:
            client, end, said = self._code_plan
            limit = max(0.0, end - time.monotonic() - PLAN_MARGIN_S)

        def send(request, _timeout):
            return self.dispatch({'op': 'plan', 'args': dict(request, _source=source)})
        rep, ticket = client.call(send, args, limit_s=limit, late=PLAN_LATE)
        client.delivered(ticket)
        if ticket is not None and said is not None:
            said.append((rep['data'].get('lines') or [], client.got))
        return rep
