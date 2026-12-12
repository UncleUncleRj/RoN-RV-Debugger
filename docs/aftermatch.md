# The after-battle report (0.7.14)

User, 2026-12-10: "since the match ends so abruptly what I'd like is an after-battle end screen in the debugger
viewer for all automation matches showing basically how the battle went, scores, what happened, how it was won or
lost, etc."

With `-automation` the game runs Quit the moment a match is won or lost (`EndGameWin::exec`, Atlas devtools.html
"automation"), so the picture just stops and the game's own end screen never shows. Run 2026-12-10-004 ended that
way at 2:00: a Random Quick Match had rolled Musical Chairs every 2 minutes, and the agent had the lowest score.

## What the person sees

When an automation match ends, a sheet takes the picture's place in the window:

- the result (Victory, Defeat, Ended, The game crashed, Match over), its colour on the sheet's top edge and on the
  seal by the word, and how long the match ran;
- the reason in one plain sentence ("Eliminated by Musical Chairs at the 2:00 chair: every 2 minutes the player with
  the lowest score is out. Agent Smith's score was 49, the next lowest 60.");
- the setup line the start wrote (the roll of a Random Quick Match);
- **Score over time**: one line per player in their colour, a ring where a player went out, dashed lines at the
  Musical Chairs checks, the names at the line ends for up to four players, and under the pointer a crosshair with
  every score at that moment;
- **Players at the end**: score, best score, age, cities, army and when each player went out;
- **What happened**: the moments in game time (first sight of each rival, ages, cities taken and lost, Wonders
  finished, buildings lost, the first attack, each player out, the game's own end words);
- **The agent's side** (Your side when the person played): units trained, buildings finished, research, kills,
  losses, cities, attacks, captures; and the session's problem count;
- **Setup and rules**, folded;
- **Open session folder** and **Close** (or Esc). A closed report does not come back; the next game puts it away.

Only automation matches show it: a match the person plays shows the game's own end screen, and the You card holds
the picture's place.

## How it works

- `devtools/rondbg/aftermatch.py`: a `Collector` per session (the Recorder's), fed by
  - the Players strip's rows (`PlayerOps.players`), read by the daemon every 3 s while a match plays
    (`RecorderOps._after_read`, `AFTER_READ_S`; the window need not be open): a score sample per player kept at the first
    read 10 s after the last kept one, plus the newest read at the end; best score; the first read with the
    defeated flag (player flags `0x40`) as that player's out time;
  - the timeline's `event` lines (the events ring, `events.format` labels): counts by kind and side, and moments;
  - the game's notices (`gametext`; "Agent Smith defeated."): the end's own words, and our out time when the game
    quit before the next read saw the flag.
- `report()` makes one dict; `verdict()` picks the result and writes the reason from the rules: Musical Chairs (the
  out time within 6 s of a chair, the scores 2 s before it), a city lost in the last 90 s under an elimination rule,
  the time limit, every rival out, End pressed (who led), a crash, else the game's own words. Our seat is "You" when
  the person plays and the seat's name when the agent does. Its rules list leaves out the goals the match's victory
  never checks (`rules_shown`, `GOALS_OF`: a Conquest match shows no score, wonder, territory, income, time limit or
  chairs goal; GameDaemon::process_victory checks each under its own victory only).
- The Recorder (`youplay.py`; this part in `recorderinput.py`) resets the collector at each match start, and writes
  the report 1.5 s after a match ends (`AFTER_DELAY_S`, for the game's last notices) or at once when the game closes
  first: `aftermatch.json` and `aftermatch.txt` in the session folder (`aftermatch-N` for a later match), and a
  timeline line.
- The daemon keeps the last report (`last_after`) and sends it as the `aftermatch` event; `GET /api/aftermatch`
  returns it for a window that connects later (the hub does not replay it).
- The window (`ui/js/viewer-app/after-battle.js`) shows it when `automation` is true and the report is not
  of an earlier game than the one running.

## Testing

- `tests/test_aftermatch.py`: the collector, the verdicts (run 004's Musical Chairs end, every rival out, End
  pressed, a city lost), the wording for the person and the agent, the text file, the Recorder writing the files at
  a game's close and per match, the viewer's event.
- `tests/ui/fake_backend.py` scenario `after-battle` and its checks in `tests/ui/checks/after-battle.mjs` (the
  report's parts, the tooltip, Open session folder, Close).
