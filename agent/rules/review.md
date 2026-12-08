# Reviewing a game the person played

Read when the person asks you to review a game they played themselves (You play), such as "Review my last match". You did not play it: the debugger recorded it while they played. Review only when asked.

## Find the run
- The line `The person's game ended (<how>); logs in <folder>` names the run folder. No such line in this session: the newest folder in `runs\` beside the program's `state\` folder, or ask the person (the window's You card shows the path and has Open run folder).
- The folder is outside the workspace: the first read may ask the person's permission.

## What is in it
| Item | What |
|---|---|
| `summary.txt` | Read first. The setup, how long, how it ended, each match, the recording's state, lines per kind, every screenshot with its timeline line, the incidents (severe problems), the plugins' logs, new crash files. |
| `timeline.txt` | One line per thing that happened, in time order. |
| `debug.txt` | Every line of the game's debug output, with its frame. |
| `incidents\` | One folder per severe problem, `NN-mm.ss-kind`: read its `incident.txt` first. |
| `shots\` | `<frame>-<kind>.png` (`.jpg` for a frame too big), and `<frame>-<kind>-before\NN.jpg`: the seconds before it, oldest first. |
| `game-logs\` | The game's own logs: `gamelog.txt`, the `SyncLog` files. |
| `plugins\` | What RON Revived's `ron_camera.log` and the loader's `loader.log` gained during the run; `crash\` holds new crash files. |
| `recording\` | The game's own recording (`.rcx`). The person plays it back in the game (Recorded Games, then the file); the debugger cannot replay it yet. Conquer the World battles are never recorded. |
| `run.json` | The run's facts: who played, Recording, how it ended. |

## The timeline
A line is `mm:ss  frame  kind  text`: game time (15 frames a second; `--:--  -` before the first frame), the frame, the kind, the text. A line repeated within a second is written once, then once more with `(xN)`.

| Kind | What |
|---|---|
| `match` | a match started or ended, and how |
| `cmd` | a command the person gave (move, train, research...); undecoded ones show their code and bytes |
| `event` | attacked, died, trained, finished |
| `status` | every 60 s of game time: stock, income, population, age, score; the other players |
| `severe` | a severe problem (the game's ERROR or FATAL report, a crash, a freeze, a RON Revived crash report, a severe mark): the line names its folder in `incidents\`; a repeat writes `<kind> again` |
| `warning` | the game's level-1 error reports, with the function that reported |
| `script` | a script error in the debug output |
| `plugin` | an error or warning line from RON Revived's or the loader's log |
| `msgbox` | a message box: caption and text (no screenshot) |
| `focus` `pause` `speed` | the window left or came back (no pictures while away), pause, game speed |
| `hitch` | a frame far slower than normal |
| `mark` | the person pressed the mark key or Mark now: something looked wrong to them |
| `shot` | the picture written for the line before it (a trigger's line ends `-> shots\<frame>-<kind>`) |
| `note` | the run's own notes: start, end, multiplayer, limits (`shot skipped (limit)`) |

## How to review
1. Read `summary.txt`. Say in one line what the run holds (matches, length, errors, marks).
2. For each screenshot, and each `mark`: read the timeline lines around it (a minute before, a few seconds after). Ask what the person did (`cmd`), what the game said (`severe`, `warning`, `script`, `msgbox`) and what followed.
3. Open a picture only when the text does not answer the question; then the shot, and the frames before only if the moment needs them (with `ron-eyes` for a question about it).
4. Check `debug.txt`, `game-logs\` and `plugins\` near the frames that matter; a crash: `plugins\crash\` first.
5. Tell the person what you found, worst first: each finding with its time, frame and evidence. Call a guess a hypothesis.
6. A finding worth sending on becomes a bug report (`rules/report.md`, skill `rvdbg-report`): run name, timeline lines and screenshots as evidence; reproduction by the person's steps (the `cmd` lines).
7. Never act in the game while reviewing, and never start one unless asked.
