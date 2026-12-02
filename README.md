# RoN-RV-Debugger

RoN-RV-Debugger is a Windows program for playing, testing and debugging Rise of Nations: Extended Edition
with a Claude agent beside you. The game runs hidden inside the program's window: you see its picture and
hear its sound there, and it never takes over your screen, mouse or keyboard. Under the picture, Claude
Code runs in a panel, as a terminal does in VS Code. It can play the game, reproduce a problem you
describe, find out what went wrong, and write a bug report.

It works with the plain game and with RON Revived: the version installed through the RoN Plugin Loader
(`plugins\RON Revived.dll`), and the older version that is a `winmm.dll` in the game folder with its
`ron_camera.ini` beside it. With either, the program presses RON Revived's PLAY button at the start of each
match for you.

## What you need

- **Rise of Nations: Extended Edition** from Steam, started at least once, so that it has made its
  settings. Its program file must be the original one from Steam, or the same file with the 4 GB (large
  address aware) flag set; patched versions are refused.
- **Windows 10 or 11, 64-bit.**
- **Microsoft Edge WebView2.** Windows 11 already has it. If it is missing on Windows 10, the program
  says so and shows where to get it.
- **Claude Code**, with a Claude plan (Pro, Max, Team or Enterprise) or a Claude Console account. You
  sign in to Claude Code itself: RoN-RV-Debugger never sees, asks for or stores your login or an API key.
  If Claude Code is not installed, the program can install it for you. The agent's work counts against
  your plan's limits or your Console credits, like any other Claude Code session.

## First run

1. **Start `RoN-RV-Debugger.exe`.** The program is not signed, so Windows SmartScreen may say it does not
   know it. Choose **More info**, then **Run anyway**. On its first start (and after an update) it
   unpacks its parts into `%LOCALAPPDATA%\RoN-RV-Debugger`, which takes a few seconds at most.
2. **The game.** Setup looks for your game folder and checks it: the game's program file, the symbol
   files that come with the game, and that the game has been started once. If it cannot find the game,
   choose **Browse** and pick the folder. Nothing in the game folder is changed.
3. **Warm-up.** The program reads the game's symbol files to prepare its caches. This takes a moment, and
   only the first time.
4. **Claude Code.** Setup finds Claude Code and shows its version. If it is missing, choose **Install**:
   Anthropic's official installer runs in the panel on the right, and setup looks again when it is done.
5. **The workspace.** Pick the folder the agent works in (`Documents\RoN-RV-Debugger` unless you choose
   another). The program writes the agent's instructions, notes and skills there.
6. **The agent.** The main window opens, with the **Guide** over it: a frame on each part of the window
   that says what it is for (open it again with **Guide** in the toolbar, or `?`). The first time the
   agent starts in the panel, Claude Code asks
   whether you trust the workspace folder. Its highlighted answer is **No, exit**, which closes Claude
   Code: choose **Yes, I trust this folder** instead (arrow keys, then Enter). If Claude Code is not
   signed in yet, sign in there once. That finishes the setup.

## Everyday use

- **Start new game** opens a menu (it closes a game that is running):
  - **New battle:** choose the map, the nations, the teams and the rules, as in the game's own setup
    screen, then start the battle. In a team game (Teams of 2, Custom Teams and the like) pick a team for
    each player, or leave it on Random and the game deals the teams.
  - **New Conquer the World campaign:** the Entire World, as the nation you pick.
- **Online games:** ask the agent, in Talk to Agent or in Claude Code. Steam must be running: the agent
  plays under your Steam name through the game's own lobby, and it joins only the game you name.
- **Restart game** plays the same match again from the beginning, with the same settings, nations and
  map. **End game** stops the game, closes it and puts your game settings back. Both ask for a second
  click to confirm.
- **The play controls** on the picture slow the game down, pause it and speed it up (keys `-`, `Space`
  and `=`) in single-player matches. The speed and pause you set are yours: the agent leaves them alone.
- **Play-by-Wire | Play-by-LMH** sets how the agent may play. In Play-by-Wire it may use every tool,
  including reading the game's state directly. In Play-by-LMH (look, mouse, hotkeys), while a match is
  running, it only looks at the picture and uses the mouse and the hotkeys, like a person at the keyboard.
  Online matches start in Play-by-LMH. Only you can switch; the agent cannot.
- **Talk to Agent** (on the right) sends the agent a message about the match: `Enter` sends,
  `Shift+Enter` starts a new line. The agent reads it with its next command, even in the middle of a
  move. Messages are numbered, and **Agent actions** below shows when the agent has read and answered
  each one, with everything it did in the game.
- **The panel** under the picture has two tabs. **Claude Code** is the agent itself: watch it work,
  answer its questions, or type to it directly; its buttons start, resume, restart or stop it. **Game
  output** is what the game reports: its debug messages and pop-ups. ``Ctrl+` `` opens the panel on Claude
  Code, or collapses it from there; drag its top edge to resize it, and the button beside the arrow
  makes it fill the left side. The panel starts collapsed: when Claude Code asks you something, its tab
  turns yellow until you open it (click the tab, or ``Ctrl+` ``). By default the agent also starts with
  every game (Settings can turn that off, choose the agent's model, and more).
- **The status row** under the toolbar says what kind of game runs: single player or online
  multiplayer, and which match (a Quick Battle with its game style, rules and map, a Conquer the World
  campaign, a scenario). Beside it, **Vanilla Rise of Nations**, **RoN: Revived** or **Modded Game** says
  which game it is, from the plugins the game loaded; click RoN: Revived or Modded Game to see the plugins.
- While **End game**, **Restart game** or a new game is under way, *Please wait* covers the picture.
- **Theater** (`T`) makes the picture as large as the window allows, **Full screen** (`F`) fills the
  screen, and **Mute** (`M`) turns the game's sound off and on.
- **Save screenshot** saves the current picture in `Pictures\RoN-RV-Debugger`.

The picture is for watching: the agent plays with its own virtual mouse and keyboard, and yours never
reach the game. You steer with the buttons, the play controls and your messages.

## One agent at a time

Use one Claude agent with the program at a time. Do not open the workspace folder in another Claude Code
window, or in an editor such as VS Code with Claude Code, while the program runs: that second session
connects to the same game and takes the messages meant for the agent in the panel.

## Bug reports

When something goes wrong in the game, ask the agent to write a bug report. Reports are saved in the
`reports` folder of the workspace, and the **Open reports** button opens that folder. Send the report to
whoever gave you the program.

## What it changes on your PC

- `%LOCALAPPDATA%\RoN-RV-Debugger\`: the program's settings, the parts it unpacks on its first start
  (Python and the engine that runs the game, about 200 MB), the agent's session settings, its logs and
  caches, the window's browser data, and a record of each game.
- `%TEMP%\.net\RoN-RV-Debugger\`: a few small libraries (under 1 MB) that .NET unpacks from the exe when
  it starts, such as the loader for the window's WebView2.
- The workspace, `Documents\RoN-RV-Debugger\` unless you chose another folder: the agent's instructions,
  notes and skills, and the `reports` folder. At each start the program brings its own files there up to
  date, without overwriting what you or the agent added.
- `Pictures\RoN-RV-Debugger\`: the screenshots you save.
- The game's settings files in `%APPDATA%\Microsoft Games\Rise of Nations\` (`rise2.ini`, `autostart.ini`
  and `rise.ini`). While a game runs, the program changes them, after saving copies. It puts the originals
  back exactly when the game ends, or at its next start if it was closed abruptly. Your player profile is
  never edited.
- It never writes into the game folder. (The game and its mods still write their own files there, as
  they always do.)
- It never changes your own Claude Code settings. The agent runs with the workspace's settings and the
  program's tools, and your Claude Code login stays where Claude Code keeps it.

## If Windows or your antivirus objects

To show and drive the game, the program attaches to it with a tool called Frida and loads a small
picture-capture library into it. Some antivirus programs flag tools that work this way, and Windows'
Smart App Control may block parts of it, because none of it is signed. If that happens, ask whoever gave
you the program before you allow it.

## Uninstall

1. Close the program, so that your game settings are put back.
2. Delete `RoN-RV-Debugger.exe` and these folders: `%LOCALAPPDATA%\RoN-RV-Debugger`,
   `Documents\RoN-RV-Debugger` (keep the reports you still need), `Pictures\RoN-RV-Debugger` and
   `%TEMP%\.net\RoN-RV-Debugger`.

Claude Code stays installed; remove it separately if you installed it only for this program.

## Licence

RoN-RV-Debugger is licensed under the Mozilla Public License 2.0 (`LICENSE`). The third-party parts it
carries, and their licences, are listed in `NOTICE.md`. Building it yourself: `docs/developers.md`.
