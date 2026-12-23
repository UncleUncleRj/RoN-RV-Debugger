"""planshared: what the pack's building, technology and unit rules share beyond planrule.py: what a rule remembers
of its sends (refusals, what is just on its way, types the game ignores), the queues it has filled, what finished
buildings offer, and the enemy a worker is kept from.

Pure, as planrule.py. A refusal pauses that try; one that stands becomes the rule's stuck word, and only an `ok` for
the same try takes it back, so sending again does not start the stuck time over.
"""
from plan import Said
from planrule import QUEUED, RETRY_S, dead_word, ignored, stuck
from planwords import ViewError

SENT_S = 5.0            # game seconds the game may take to show what it took
NEAR_ENEMY = 10         # tiles: no worker is sent this near an enemy in sight


# -- sends and their answers ----------------------------------------------------------------------------------------------
def hear(memo, t, want, kind, key, words, name=None, have=False):
    """One answer to a send. key: what was tried; words: 'the game refuses ...' for it; name: the type that is
    left out once the game has done nothing about it twice in a row, RETRY_S apart, unless you have one (have)."""
    if kind == 'held':
        return
    refused = memo.setdefault('standing', {})
    if kind == 'ok':
        refused.pop(key, None)
        memo.setdefault('sent', {})[key] = t
        if name is not None:
            memo.setdefault('nothing', {}).pop(name, None)
        return
    refused[key] = t, words
    if kind == 'nothing' and name is not None:
        count, at = memo.setdefault('nothing', {}).get(name, (0, None))
        if at is None or t - at >= RETRY_S:
            memo['nothing'][name] = count + 1, t
            if count:
                ignored(memo, name, have)


def refused(memo, t, key):
    """True for RETRY_S after `key` was refused."""
    at = memo.get('standing', {}).get(key)
    return bool(at) and t - at[0] < RETRY_S


def waits(memo, t, key):
    """True while `key` was refused lately, or taken so lately that the game may not show it yet."""
    if refused(memo, t, key):
        return True
    return t - memo.get('sent', {}).get(key, -SENT_S) < SENT_S


def paused(memo, t):
    """True for RETRY_S after any refusal: for rules that would else try the next thing the game refuses at once."""
    return any(t - at < RETRY_S for at, _words in memo.get('standing', {}).values())


def said(view, memo, wants, word, why, live, saves=False):
    """A Said. live: the keys still tried for; a refusal of anything else is forgotten. why: what keeps the rule
    from acting when nothing is wanted; a standing refusal counts also while it is tried again."""
    standing = memo.setdefault('standing', {})
    for key in [k for k in standing if k not in live]:
        del standing[key]
    refusal = max(standing.values(), default=(0, ''))[1]
    text = '; '.join(filter(None, (word, dead_word(memo))))
    return Said(wants, text, stuck(memo, view.t, refusal or ('' if wants else why)), saves=saves)


# -- queues ---------------------------------------------------------------------------------------------------------------
def queue_sent(memo, t, building, name):
    """A unit the game took into a queue: the View holds a queue's length, not what is in it."""
    memo.setdefault('queued', {}).setdefault(building, []).append((name, t))


def queued(memo, view):
    """{building id: [name]} of what this rule queued and is still there; the oldest leave first."""
    lengths = {b['id']: b['queued'] for b in view.buildings}
    out = {}
    for building, entries in list(memo.get('queued', {}).items()):
        over = len(entries) - lengths.get(building, 0)
        while over > 0 and entries and view.t - entries[0][1] >= SENT_S:
            entries.pop(0)
            over -= 1
        if building not in lengths or not entries:
            del memo['queued'][building]
        else:
            out[building] = [name for name, _t in entries]
    return out


def load(view, mine, building):
    """How many wait in one of your buildings, what was just sent counted."""
    return max(building['queued'], len(mine.get(building['id'], ())))


def open_queues(view, mine, buildings):
    """Those of the buildings with room in the queue, the shortest first."""
    return sorted((b for b in buildings if load(view, mine, b) < QUEUED), key=lambda b: (load(view, mine, b), b['id']))


# -- what finished buildings offer ----------------------------------------------------------------------------------------
def offers(view, ask, leave_out=()):
    """[(entry, buildings)] of everything the finished buildings offer, each building type asked once (its building
    with the shortest queue that can be read). buildings: all of that type. leave_out: building type names."""
    kinds = {}
    for b in view.buildings:
        if b['built'] is not False and b['type'] not in leave_out:
            kinds.setdefault(b['type'], []).append(b)
    out, unread, asked = [], None, False
    for buildings in kinds.values():
        for b in sorted(buildings, key=lambda b: (b['queued'], b['id'])):
            try:
                entries = ask.queueable(b['id'])
            except ViewError as e:
                unread = e
                continue
            asked = True
            out += [(entry, buildings) for entry in entries]
            break
    if unread and not asked:
        raise unread
    return out


# -- the enemy ------------------------------------------------------------------------------------------------------------
def near_enemy(view, x, y):
    """Whether an enemy the player can see is near the tile."""
    return any(max(abs(e['x'] - x), abs(e['y'] - y)) <= NEAR_ENEMY for e in view.enemies)
