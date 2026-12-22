"""A seed sweep's plan and its rows (docs/code-mode.md): which map seeds to play, what each run left, and the lines
that sum the rows up. No daemon state: sweepops.py runs the sweep.
"""
import dataclasses
import random

from battle import SEED_MAX

MAX_SEEDS = 500
# how a run ended: its time ran out, the match was won or lost, the game crashed or stopped answering, the battle
# was refused at its start, it only loaded (load_only), or the sweep was cancelled first
ENDED = ('time', 'victory', 'defeat', 'crash', 'hang', 'refused', 'loaded', 'cancelled')


def _seed(v, what='a seed'):
    if not isinstance(v, int) or isinstance(v, bool):
        raise ValueError('%s must be a whole number, not %r' % (what, v))
    if not 0 <= v <= SEED_MAX:
        raise ValueError('%s must be 0 to %d, not %d' % (what, SEED_MAX, v))
    return v


def seeds(seeds=None, count=None, start=None, rng=None):
    """The map seeds to play, in order: the given list (each 0..SEED_MAX), or count seeds counted up from start, or
    count seeds drawn at random (rng: a random.Random; different seeds, 1..SEED_MAX as a new map draws them). One to
    MAX_SEEDS seeds; ValueError naming what is wrong otherwise."""
    if seeds is not None:
        if count is not None or start is not None:
            raise ValueError('give seeds, or count (and start), not both')
        if not isinstance(seeds, (list, tuple)):
            raise ValueError('seeds must be a list of map seeds')
        if not seeds:
            raise ValueError('seeds is empty: a sweep plays at least one seed')
        if len(seeds) > MAX_SEEDS:
            raise ValueError('a sweep plays at most %d seeds, not %d' % (MAX_SEEDS, len(seeds)))
        return [_seed(s) for s in seeds]
    if count is None:
        raise ValueError('a sweep needs seeds (a list) or count' + (' with start' if start is not None else ''))
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_SEEDS:
        raise ValueError('count must be a whole number from 1 to %d, not %r' % (MAX_SEEDS, count))
    if start is not None:
        _seed(start, 'start')
        _seed(start + count - 1, 'the last seed (start + count - 1)')
        return list(range(start, start + count))
    return (rng or random.Random()).sample(range(1, SEED_MAX + 1), count)


@dataclasses.dataclass
class Row:
    """One run of a sweep. run: its run folder's name; game_time_s: the game time it reached; scores: player name ->
    score at its end; incidents: the severe problems its session recorded; data: the collect program's value (or
    {'error': ...} when the start or collect failed)."""
    seed: int
    run: str | None = None
    ended: str = 'cancelled'
    game_time_s: float | None = None
    scores: dict = dataclasses.field(default_factory=dict)
    incidents: int = 0
    data: object = None

    def as_dict(self):
        return dataclasses.asdict(self)


def outcome(players):
    """'victory' when every player outside your team is defeated, 'defeat' when you are, else None (players: the
    rows of PlayerOps.players)."""
    me = next((p for p in players if p.get('you')), None)
    if me is None:
        return None
    if me.get('defeated'):
        return 'defeat'
    team = me.get('team')
    foes = [p for p in players if not p.get('you') and (not team or p.get('team') != team)]
    if foes and all(p.get('defeated') for p in foes):
        return 'victory'
    return None


def scores(players):
    """Player name -> score (a player with no name, or a name twice, as 'player N')."""
    names = [p.get('name') for p in players]
    out = {}
    for p, name in zip(players, names):
        if not name or names.count(name) > 1:
            name = 'player %s' % p.get('player')
        out[name] = p.get('score')
    return out


def counts_text(rows):
    """How the rows ended, counted in ENDED's order: 'time 2, crash 1'."""
    return ', '.join('%s %d' % (e, n) for e in ENDED for n in [sum(r.ended == e for r in rows)] if n)


def end_text(sid, rows):
    """'sweep <id> done: <n> runs (<counts>)'."""
    return 'sweep %s done: %d runs (%s)' % (sid, len(rows), counts_text(rows) or 'none')


def done_line(sid, rows):
    """The line the agent's next reply carries once a sweep has ended."""
    return '%s; sweep.result({id:"%s"}) for the rows' % (end_text(sid, rows), sid)
