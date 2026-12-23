# A severe problem: your guess

Read when a reply carries `SEVERE PROBLEM #n: <kind>: <text> at mm:ss; folder <path>; write your guess to guess.md there`. The debugger saved an incident folder for a severe problem: a crash, a freeze, the game's ERROR or FATAL report, a new RON Revived crash report, or a severe mark (the person's key or button, or your `mark(severe=true)` when they asked). Each problem is told once per session; a repeat only raises its count in `incident.txt`. The line asks no `reply`. (rule from RoN-RV-Debugger)

## Read, in this order
With no Read tool (ron-player): `debug.incident({n: 3})` in a `run_code` program gives `incident.txt`, `file: "dump.txt"` or `"match-log.txt"` the others, `find` only the lines with a word.

1. `incident.txt`: the kind, the text, the calling function, the game time and frame, the mode, who played, how often it was seen, and the state of every file (a skipped file says why; past the session's limit the folder holds `incident.txt` only: guess from it and the timeline).
2. `dump.txt`: the threads and their stacks with function names, the objects they point at, the status line, the timeline's last lines. A crash has the exception first; an ERROR or FATAL report has the reporting thread's own stack first.
3. `match-log.txt`: the match up to the problem, in sections: the timeline, the debug output, the game's log, the plugins' log lines.
4. `timeline.txt` in the run folder (two folders up) around the game time, when the parts above leave a gap.
5. `shot.png` and `before\` only when the text does not answer (a picture costs many tokens).

The symbols and the engine documentation may help: `sym` (a function's name and address), `atlas` (how the engine works). `game.dmp` is for the person's developers: never open it.

## Write the guess
Write **guess.md** in the incident folder with the Write tool (a shell write asks permission and stops the match), or with `debug.incident({n: 3, guess: "..."})`, at most about 30 lines:

```
# Incident <n>: <kind>
## What happened
## Most likely cause
## How sure
## What to check next
```

- **What happened**: in plain words, with the game time.
- **Most likely cause**: one of the game itself, RON Revived, another plugin, a mod, or your own orders; name the function, plugin or order and the lines that point to it.
- **How sure**: sure, likely or a guess, and why.
- **What to check next**: the one probe or step that would settle it (a `restart` to count how often, a log category, a watch).

Root cause first: a guess is a hypothesis; say what is not known. (rule from rondbg's developers)

## Who writes it
- **You play** (the person plays the game): writing guess.md is allowed, it is a file and not an act in the game. Do nothing in the game; tell the person in the Talk pane in one line with `reply` (what you think it was and where guess.md is). (rule from RoN-RV-Debugger)
- **ron-player** (you play the match): write a short guess (a few lines per section) and play on; the person or the main session goes deeper later. (rule from RoN-RV-Debugger)
- **The main session, no match being played**: write the full guess, then `reply` one line.
- After a crash the game is gone but the folder is complete: write the guess all the same.
- A severe mark is the person saying "this looked wrong": the shot and the timeline around it matter most. Ask in one `reply` what they saw when nothing in the files shows it.
