"""planclient.py: the caller's side of the op `plan` (planops.py, whose head says what the engine expects of it).

A call to the op sleeps in slices. PlanClient.call takes them until there is an answer, keeps the number of the last
answer that reached the agent (`got`), so no report comes twice or gets lost, and says so when the engine no longer
answers. The MCP server, the CLI and a Code Mode program's `order.plan` all go through it.
"""
import itertools
import re
import time

SLICE_S = 5.0       # the engine sleeps this long a slice
ANSWER_S = 10.0     # and has to have answered it by then
LIMIT_S = 302.0     # the whole call: at planops.SLEEP_S the engine ends it itself, with a line that says more
SLOW = 'no report yet: the match is slow or paused, none was due; call plan({}) again'
SILENT = 'OUT OF SYNC: the engine does not answer; %s; call plan({resync: true})'
_HEAD = re.compile(r'^(?:FULL )?REPORT (\d+)[,:] (?:([\d:]+(?: to [\d:]+)?)(?=,|$))?', re.M)


class NoReply(SystemExit):
    """The daemon took a request and gave no answer in time."""


class Unanswered(dict):
    """An error reply rondbg.request made itself: there is no daemon, or it closed the connection."""


def _answer(line):
    return {'ok': True, 'data': {'lines': [line]}}


class PlanClient:
    def __init__(self, got=None, clock=time.monotonic):
        self.got = got                  # the call whose answer the agent has
        self.newest = 0                 # of this client's own calls: only the latest one says what `got` is
        self._numbers = itertools.count(1)
        self._clock = clock
        self._report = None             # the last report seen here: 'N, its time'

    def call(self, send, args, limit_s=LIMIT_S, stopped=lambda: False, late=SLOW):
        """One `plan` call with the agent's args, over all its slices. send(args, timeout) -> the daemon's reply, or
        NoReply. -> (the reply, the ticket to hand to delivered() once the agent has it), None when stopped() says
        that nobody waits for it any more. late: the line when limit_s is over and the engine sleeps on."""
        mine = self.newest = next(self._numbers)
        end = self._clock() + limit_s
        answered = False
        while True:
            if stopped():
                return None                     # given up while it waited its turn: nothing more goes in
            request = dict(args, slice_s=max(0.0, min(SLICE_S, end - self._clock())))
            if self.got is not None:
                request['got'] = self.got
            try:
                rep = send(request, ANSWER_S)
            except NoReply:
                rep = None
            if stopped():
                return None
            if rep is None or isinstance(rep, Unanswered) and answered:
                seen = 'the last report here is %s' % self._report if self._report else 'no report has come here yet'
                return _answer(SILENT % seen), None
            data = rep.get('data') or {}
            if not rep.get('ok'):
                return rep, None
            if not data.get('pending'):
                for number, when in _HEAD.findall('\n'.join(data.get('lines') or [])):
                    self._report = '%s, %s' % (number, when) if when else number
                return rep, (mine, data.get('call'))
            if self._clock() >= end:
                return _answer(late), None
            answered, args = True, {'cont': True, 'call': data['call']}

    def delivered(self, ticket):
        """The answer of call()'s ticket reached the agent. One without a call number starts `got` over."""
        if ticket is not None and ticket[0] == self.newest:
            self.got = ticket[1]

    def adopt(self, since, got):
        """A program's `plan` calls brought `got` to the agent; since: `newest` as it was when the program started. A
        call of this client's made since then has the say."""
        if since == self.newest:
            self.newest = next(self._numbers)
            self.got = got
