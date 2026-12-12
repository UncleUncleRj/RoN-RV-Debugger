"""Shared by the diplomacy tests (test_diplomacy_plans.py, test_diplomacy_agent.py, test_diplomacy.py): a diplomacy
snapshot as diplomacy.snapshot reads it, offers in it, and the text D.plan refuses a verb with."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import _test_state  # noqa: F401,E402  app mode: the tests' own RVDBG_STATE, set before any engine import
import diplomacy as D  # noqa: E402


def snap(me=0, n=4, stances=None, met=None, flags=0, player_flags=1, stock=(500, 500, 500, 500, 500, 500),
         scenario=False, war_blocked=None, frame=10000, delay=2700):
    """A snapshot as diplomacy.snapshot reads it: n valid, active leaders; stances {(a, b): 0|1|2} both ways (default
    war between everyone, as a match starts); met: the leaders you have met (default all)."""
    leaders = []
    for i in range(8):
        leaders.append({'flags': 3 if i < n else 0, 'chat': [0] * 8, 'diplos': [0] * 8, 'treaties': [0] * 8,
                        'broke': [0] * 8, 'demanded': [0] * 8, 'defeat': 0,
                        'dip': [{'agree': 0, 'treaty': -1, 'offers': [0] * 6, 'attacks': [0] * 8} for _ in range(8)]})
    for (a, b), v in (stances or {}).items():
        leaders[a]['diplos'][b] = v
        leaders[b]['diplos'][a] = v
    for x in (range(n) if met is None else met):
        leaders[me]['treaties'][x] = 1
    return {'me': me, 'slot': me, 'leaders': leaders, 'stock': list(stock) if stock else None, 'flags': flags,
            'scenario': scenario, 'frame': frame, 'player_flags': player_flags, 'delay': delay,
            'war_blocked': list(war_blocked or [0] * 8)}


def offer(s, a, b, good, n):
    """action_offer's mirrored add: + in a's record, - in b's."""
    s['leaders'][a]['dip'][b]['offers'][good] += n
    s['leaders'][b]['dip'][a]['offers'][good] -= n


def refused(test, verb, s, **args):
    """The one-line refusal D.plan raises for this verb on snapshot s (the test fails if it does not refuse)."""
    with test.assertRaises(ValueError) as cm:
        D.plan(verb, s, args)
    return str(cm.exception)
