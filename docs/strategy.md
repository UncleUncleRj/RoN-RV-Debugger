# The strategy handbook

`agent/strategy.md` teaches the playing agent how to win: 25 nations, openings, resources, research, governments,
wonders, rare resources, counters, sieges, defence, navy, air, map types and Conquer the World.

## How the agent uses it
- It is never read whole. One Grep (`^## counters[^#]*`, multiline) returns one section, at most 1,800 characters.
- `ron-player.md` "Start": after the handshake, which names the nation, its nation's section and `opening`; the others
  when they are due.
- The person's lessons and `ronplay.md` outrank it.

## Where it comes from
- The Rise of Nations Wiki (players' text, CC BY-SA), shortened and reworded. The file carries the credit and stays under
  that licence.
- Anyone can edit the wiki, so its claims were compared with the game's own data: `rules.xml`, `unitrules.xml`,
  `buildingrules.xml`, `techrules.xml`, `balance.xml`, the help texts, and the damage function for the counters. RON
  Revived's copies give the same counters and nation powers, plus Romania.
- A line that starts with `?` was not checked against the game.
- Where the game disagreed, the game's version is in the file. Examples: Salt makes Barracks units 15% cheaper, not 10%;
  horse archers do not beat heavy infantry; an empty city does not shoot, foot units inside do.

## Changing it
- Keep a `#` out of the sections: it ends the Grep early. Names of sections are what the guides look for.
- `tests/agent/test_strategy.py` checks both, the size of a section, and that every nation is there under the name the
  engine reports.
- `info NAME` gives one unit's, building's or tech's numbers in a match; the handbook holds what to do with them.
