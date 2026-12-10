"""The board: what is where on the battlefield, for the agent (docs/board.md).

Pure functions, no game reads (boardops.py reads the game and keeps the snapshot): the make-up names of groups,
the player's memory of what it saw, the forces, the map in text, the digest rules and the way warning.
"""

# The unit category (TypeData::cat, type +0x14; CAT in unitrules.xml) -> the word of a group's make-up name. The
# game names its own control groups the same way (HotKeyGroupOut::update_name 0x007152F0; Atlas hotkeys.html,
# "Group names and upkeep"): 0 Infantry, 1 Cavalry, 2 Armor, 3 Artillery, 4 and 5 Support, 6 and 7 Fleet, 8 Air
# Force; "Army" and "Expeditionary Force" for mixed groups. The words are the person's (2026-12-09).
CAT_WORDS = {0: 'infantry', 1: 'cavalry', 2: 'armor', 3: 'artillery', 4: 'support', 5: 'support',
             6: 'mixed-navy', 7: 'mixed-navy', 8: 'air'}
SHIPS = (6, 7)
MIXED, EXPEDITION = 'mixed-army', 'mixed-expedition'


def makeup_word(cats):
    """The make-up word for a group of units with these categories, by the game's rule: the category most members
    share (ties: the lower category); "Army" when it is Infantry or Cavalry and the second most common has at least
    half as many members, "Expeditionary Force" instead when any member is a ship; Armor or Artillery with a ship is
    an Expeditionary Force too."""
    counts = {}
    for c in cats:
        counts[c] = counts.get(c, 0) + 1
    if not counts:
        return MIXED
    order = sorted(counts, key=lambda c: (-counts[c], c))
    lead = order[0]
    ship = any(c in SHIPS for c in counts)
    if lead in (0, 1) and len(order) > 1 and counts[order[1]] * 2 >= counts[lead] and \
            not (lead in SHIPS and order[1] in SHIPS):
        return EXPEDITION if ship else MIXED
    if lead in (2, 3) and ship:
        return EXPEDITION
    return CAT_WORDS.get(lead, MIXED)


def next_name(word, taken):
    """word-N with the lowest N from 1 that is not taken."""
    n = 1
    while '%s-%d' % (word, n) in taken:
        n += 1
    return '%s-%d' % (word, n)
