# RoN-RV-Debugger

RoN-RV-Debugger (*Rise of Nations: Revived - Debugger*) is a Windows program for playing, testing and debugging Rise of Nations: Extended Edition and
[Plugin Loader mods](https://github.com/UncleUncleRj/RoN-Plugin-Loader) using a Claude agent, created by the makers of [RoN: Revived](https://github.com/RoN-Revived-Team/Revived-Mod).

### This app requires a subscription to Anthropic Claude and an installation of Claude Code.

The game runs hidden inside the program's window: you see its picture and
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

Each time you open the program yourself, it first asks which model the agent uses: **Opus 5.5** (the
default; it plays and reasons best) or **Haiku 5.5** (it saves tokens). Your pick is saved as Settings'
Agent model; `Escape` keeps the one you had. A start with command-line options (tools and tests) is not
asked.

## Everyday use

- **Start new game** opens a menu (it closes a game that is running). **Who plays** at its top picks
  **Agent** (the agent plays and you watch here) or **You** (you play in the game's own window; see
  [Playing yourself](#playing-yourself)). Settings sets which one the menu starts on.
  - **New battle:** choose the map, the nations, the teams and the rules, as in the game's own setup
    screen, then start the battle. In a team game (Teams of 2, Custom Teams and the like) pick a team for
    each player, or leave it on Random and the game deals the teams. The **Agent** group sets how the
    agent plays this battle: **Play** (Wire, Hybrid or LMH) and **Matrix Vision** (On or Off), the
    two switches below, with a line saying what the pair means. It starts on Hybrid and On each time the
    window opens, and Restart game keeps what you chose.
  - **New Conquer the World campaign:** the Entire World, as the nation you pick. With You, the game
    opens for the campaign and every choice there is yours.
  - **Start the Game (Main Menu):** the game opens at its main menu. The agent plays the menus by mouse
    and hotkeys, so Play stays on LMH until a battle starts; then you can switch it. With You, everything
    after the main menu is yours.
  - **Random Quick Match:** starts at once, with no window. A random map and size; 2 to 8 players (the
    agent and 1 to 7 computer players, each on a random nation) on fixed teams, so the agent sometimes
    has allies and never is every player on their own; and every rule random, except the ones that would
    make the match pointless (an ending age at or below the starting age, the shortest time limits, rules
    that forbid fighting for the whole match). The game speed is always Normal, and the victory always
    Conquest: the match ends only when one alliance is left, never by score, wonders, territory, income,
    a time limit or Musical Chairs (a roll had ended one at 2:59 on territory). The status row names what
    was rolled (map, size, players, teams), and Restart game plays the same roll again.
- **When an agent's match ends,** the game closes at once (the agent's games run with the game's
  automation switch, which quits at the end), so the picture just stops. The after-battle report takes its
  place: who won or lost and why, every player's score over time, the players at the end, what happened
  and when, and the agent's side in numbers. **Open session folder** shows `aftermatch.txt`, the same
  report as text; **Close** puts it away.
- **The play check:** at 1:00 game time and every 2 game minutes after (3:00, 5:00 ...) the agent is told which play rules it is breaking, by name:
  a Barracks or other unit-production building inside a city's circle, a camp, mine or farm outside
  every circle (it gets no Lumber Mill, Smelter or Granary bonus there), a rare resource in its territory
  with no Merchant, idle Citizens, fewer or more Caravans than the HUD's maximum. Two short reminders of
  the rules the game cannot check come with it. Each check shows in the feed as "Play check", and when it
  names broken rules the agent answers it there in one line before it fixes them.
- **Online games:** ask the agent, in Talk to Agent or in Claude Code. Steam must be running: the agent
  plays under your Steam name through the game's own lobby, and it joins only the game you name.
- **Restart game** plays the same match again from the beginning, with the same settings, nations and
  map. **End game** stops the game, closes it and puts your game settings back. Both ask for a second
  click to confirm.
- **The play controls** on the picture slow the game down, pause it and speed it up (keys `-`, `Space`
  and `=`) in single-player matches. The speed and pause you set are yours: the agent leaves them alone.
- **Play** (`Wire | Hybrid | LMH`) and **Matrix Vision** (on or off), the two switches in the
  toolbar, set how the agent acts and what it may know during a match (next section). Only you can
  switch them; the agent cannot.
- **Revived**, the switch at the end of the RoN: Revived pill (below the toolbar's buttons; on its own,
  named RoN: Revived with the installed version, when no game runs), turns RON Revived on or off for the
  next start. It is shown when
  RON Revived is installed through the plugin loader. With no game running, a click saves the change at
  once. With a game running, a window asks first: **Apply & Restart** saves it and starts the game again
  (a battle replays the same match where it can), **Apply & Wait** saves it and leaves the game running
  until you end or restart it (the switch then wears a yellow ring), **Cancel** changes nothing. In an
  online game Apply & Restart first says a goodbye to the other players in the chat (you can edit it or
  clear it), then closes the game and opens it again; you rejoin or host from the lobby. The change is
  the plugin loader's own setting (`plugins\load-order.txt`), so Steam's Play follows it too, and the
  loader runs RON Revived's install or uninstall script at that start (a console window for a moment).
- **Talk to Agent** (on the right) sends the agent a message about the match: `Enter` sends,
  `Shift+Enter` starts a new line. The agent reads it with its next command, even in the middle of a
  move. Messages are numbered, and **Agent actions** below shows when the agent has read and answered
  each one, with everything it did in the game.
- **The panel** under the picture has two tabs. **Claude Code** is the agent itself: watch it work,
  answer its questions, or type to it directly; its buttons start, resume, restart or stop it. **Game
  output** is what the game reports: its debug messages and pop-ups. ``Ctrl+` `` opens the panel on Claude
  Code, or collapses it from there; drag its top edge to resize it, and the button beside the arrow
  makes it fill the left side. The window fills itself whatever its shape: the picture stays 16:9 and
  the side beside it widens or narrows to match (drag the line between them to keep the side wider;
  double-click it to go back), and in a wide window the Players strip moves under Agent actions so the
  picture can be taller. The panel starts collapsed: when Claude Code asks you something, its tab
  turns yellow until you open it (click the tab, or ``Ctrl+` ``). By default the agent also starts with
  every game (Settings can turn that off, choose the agent's model, and more).
- **The status row** under the toolbar says what kind of game runs: single player or online
  multiplayer, and which match (a Quick Battle with its game style, rules and map, a Conquer the World
  campaign, a scenario). Beside it, **Vanilla Rise of Nations**, **RoN: Revived** or **Modded Game** says
  which game it is, from the plugins the game loaded; click RoN: Revived or Modded Game to see the plugins.
- While **End game**, **Restart game** or a new game is under way, *Please wait* covers the picture.
- **Theater** (`T`) makes the picture as large as the window allows, **Full screen** (`F`) fills the
  screen, and **Mute** (`M`) turns the game's sound off and on. In both, the agent's actions lie on the
  picture's top right corner: the two newest clearly, older ones fading. Point at them to read the
  whole list. In theater, Talk to Agent is a slim bar above the picture; full screen has no input.
- **Save screenshot** saves the current picture in `Pictures\RoN-RV-Debugger`.
- **Update available: 1.0.1** (for example) appears in the toolbar when GitHub has a newer release than
  the one you run; the program looks once each time it opens. Click it to open the release's page in your
  browser and download the new exe there.
- **Run setup again** (in Settings) checks the folders again. When you pick another game folder while a
  game runs, Done asks first: **End the game and finish** ends it, puts its settings back and starts the
  engine on the new folder; **Keep playing** leaves the game running and saves nothing.

The picture is for watching: the agent plays with its own virtual mouse and keyboard, or by orders to
the game, and yours never reach the game. You steer with the buttons, the play controls and your
messages.

## Playing yourself

Choose **You** under Who plays, then start a game. The game opens in front, in its own window, with your
own display and sound settings, and you play it with your own mouse and keyboard. The program's picture
shows a card instead: whether the match is recorded, how many lines, errors and screenshots so far, the
last thing that took a screenshot, and **Bring game to front**.

- **The agent keeps its hands off.** It can read the match and answer you in Talk to Agent ("what's my
  food income?"), but it cannot click, give orders, pause, restart or end your game.
- **Everything goes into the run folder:** `timeline.txt` with each command you give, by name ("train 2
  Citizen at Small City #2000"), what happens to your units and buildings, the errors and warnings the
  game reports, script errors, errors in RON Revived's and the plugin loader's logs, pauses, speed,
  focus, and a status line every minute of game time; `summary.txt` when the game ends; the game's own
  logs; the screenshots; and the game's replay in `recording\`.
- **Screenshots** are taken when the game reports an error, a script fails, a plugin logs an error, or
  the game crashes or stops moving, and when you press the **mark key** (`Ctrl+Shift+F9`; Settings can
  change it). Each is a full-size picture plus the last few seconds before it. Warnings and message boxes
  are written down, not photographed.
- **Recording** (on unless you turn it off in Settings or in the start window) keeps the game's own replay
  of the match, even if your profile's "Record games" is off; your profile is not changed. Multiplayer
  games and Conquer the World battles are not recorded by the program.
- **When the game ends** (you quit, End game, or it crashes), the card says how it ended, with **Open run
  folder** and **Review with the agent**, which puts "Review my last match" in Talk to Agent for you to
  send.

## Debug sessions

Every game the program starts is a debug session, whoever plays (you or the agent), online games
included. The program records it from the first moment the game starts until it closes.

- **What is recorded for every game:** the timeline (`timeline.txt`: each command, what happens to the
  units and buildings, the errors and warnings, script errors, errors in the plugins' logs, pauses,
  speed), the game's debug output, the game's own logs, RON Revived's and the plugin loader's logs, the
  screenshots, the game's replay in `recording\` (Recording on, the default), `installed.txt` (the
  plugins and mods installed and which ones loaded) and, when the game ends, `summary.txt`.
- **The session folder** is `%LOCALAPPDATA%\RoN-RV-Debugger\state\runs\<date>-<number>\`. **Open session
  folder** in the debug status (below) opens it.
- **Severe problems** get their own folder inside it, `incidents\<number>-<game time>-<kind>\`: a crash,
  the game stopping (no new picture for 5 seconds while a match plays), the game's own ERROR and FATAL
  reports, a new RON Revived crash report, and the **severe mark**. Each folder holds `incident.txt` (read
  it first: what happened, when, and which files were made), a screenshot and the seconds before it, a
  small memory dump (`dump.txt` to read, `game.dmp` for a developer's debugger), the match's details
  (`match.txt`: map, settings, players), the plugins and mods (`installed.txt`), the match's log
  (`match-log.txt`) and the agent's guess. The same problem is saved once per game; repeats only raise its
  count. At most 20 incident folders keep a memory dump per game.
- **The severe mark** is for something only you can see. Press the severe mark key (`Ctrl+Shift+F10`;
  Settings can change it) or the **Severe mark** button on the You card, or, while the agent plays, in the
  debug status. The ordinary mark key (`Ctrl+Shift+F9`) still only marks the timeline with a screenshot.
- **The agent's guess:** when a severe problem is saved, the agent is told. It reads the folder and writes
  what it thinks happened, the likely cause, how sure it is and what to check next into `guess.md` in
  that incident folder. It does not act in your game while you play.
- **The debug status** in the status row shows how many problems and severe problems this game has had.
  Problems are the errors and warnings in the game's timeline, severe ones included. Click it to see the latest
  five with their game time (the rest are in `timeline.txt`), the last severe problem with **Open folder**,
  and **Open session folder**.
- **The stock game's own messages are left out.** A few warnings and script lines come from the unmodded
  game itself every time (a missing art file it names, a script it declares and never defines, a default
  return the script compiler adds). They are no problem: they stay out of the count, the timeline and the
  game's screen, `debug.txt` keeps them as `known vanilla`, and `summary.txt` counts them. Ending a game
  with **End** is no crash either, and neither is the game closing after a match when Steam is not
  running: the unmodded game crashes on that way out, and the program now steps around it.
- **Errors show in the game.** During a match, errors and warnings that are not severe appear as grey lines in the
  game's message log, where the chat appears, starting with `[Debugger]`. A severe problem gets a line
  too ("[Debugger] severe problem saved"). The same line shows at most once every 30 seconds, and repeats
  are counted ("+N more, see the timeline"). Settings, **Show errors in the game**, turns them off.
- **No pop-ups during a match.** Every message box the game raises during a match is answered with the
  choice that lets the game go on, and its text goes to the message log and the timeline instead. At the
  menus, boxes show as always.
- **Steam is on by default** for every start, because without Steam the game loads no mods at all (not
  even local ones). Settings, **Start with Steam**, turns it off except for online games, which always need
  it. With Steam on, the agent's games show on your Steam profile as playing.
- **Multiplayer debug mode** switches on by itself when an online match starts, and off when it ends; the
  debug status shows it. In it the program only reads: it changes nothing in the match, records every
  player's commands, and does not call it a freeze while the game waits for another player. The
  `[Debugger]` lines show only on your own screen. To debug your own online game, choose **You** and
  **Start the Game (Main Menu)**, then go to the lobby as usual.

## How the agent plays: the two switches

- **Play: how the agent acts.** It has three positions:
  - **Play-by-Wire** (Wire): only through the engine. The agent gives the game orders directly, by unit
    and building number (the same player commands a click ends in), presses buttons in the game's
    windows by the engine, moves the camera, pauses and chats. During a match and on the Conquer the
    World map it may not use the mouse or the keys at all.
  - **Hybrid:** orders first, as on Wire, and the mouse and keys only when no order or engine press can
    do the step, or an order's reply says the game did nothing. Each such step carries the agent's
    reason, and **Agent actions** marks it by hand with that reason.
  - **Play-by-LMH** (look, mouse, hotkeys): only its virtual mouse and keyboard, as a person does; no
    orders.
- **Matrix Vision: what the agent may know.** It works with every Play position. **Off:** the
  agent knows only what your player could see in the game: its own side whole; the other players only
  as the game shows them to everyone (name, nation, age, score); their units and buildings only while
  your side sees them; the map only where it has been explored. **On:** it may know everything the
  engine knows: the whole map and every player, in the fog too. Whatever the shroud would hide comes
  marked as engine knowledge.

Together (the window shows the same line in the switches' tooltips, after each change and in New
battle):

| | **Matrix Vision off** | **Matrix Vision on** |
|---|---|---|
| **Play-by-Wire** | Gives orders only; knows only what you can see | Gives orders only; sees everything |
| **Hybrid** | Gives orders, uses the mouse when it must; knows only what you can see | Gives orders, uses the mouse when it must; sees everything |
| **Play-by-LMH** | Plays by mouse and keys; knows only the screen | Plays by mouse and keys; may read the whole engine |

- **Where they start:** every game starts on **Hybrid**. Single-player games (New battle, Conquer the
  World, Random Quick Match) start with Matrix Vision **on**, unless New battle's Agent group says
  otherwise; online games with it **off**. A match that turns out to be multiplayer moves it to off,
  and the agent is told. Start the Game (Main Menu) keeps Play on LMH until a battle starts.
- **A change takes effect at once,** and the agent is told what it may now use. A tool a switch does
  not allow is refused with the switch's name; the agent then asks you rather than working around it.
- **Online,** turning Matrix Vision on needs a second click within 4 seconds after a warning, and
  the switch shows honey while it is on. Play changes at once in every game: no position gives the
  agent more than Hybrid, where online games start.
- **Outside a match** (the menus, setup, the lobby) neither switch limits anything.

**What Play-by-Wire and Hybrid look like.** The agent plays mostly from text and seldom looks at the picture. It
lists its units and its buildings with their numbers (`units`), asks any of them for the buttons the game
would show you (`options`: training, research, unit upgrades under your nation's own names, a General's
abilities, Market buy and sell, the City Center's "send idle Citizens" buttons) and presses one by name
(`order use`), sees what each of its cities still lacks (`cities`) and where a building can stand (`sites`),
gives orders (`order`: move, attack, patrol, guard, halt, stance, gather, build, repair, train,
research, cancel a queue item, rally point, garrison, eject, and the rest of the unit and building
buttons: formations, follow, explore, attack ground, disband, the alarm, trade, ships and aircraft; a
map signal; renaming a city), handles diplomacy (`diplomacy`: war, peace and alliance offers, gifts and
tribute, answering the others' offers and RON Revived's ally requests), and reads what happens as short lines (`events`):
under attack, unit trained, building finished, research done, age reached, citizen idle, unit or
building lost, enemy spotted, resources low, an offer or a demand from another player, a change of
stance. On the Conquer the World map it plays the same way (`campaign`): moving armies, building and
buying in territories, bonus cards, diplomacy and ending the turn, with no mouse. For each territory it sees what the
game's territory box shows (strength, rare resource, bonus card, wonder, tribute, supply depot, nuclear missiles, a
capital whose capture eliminates its nation) and which armies would join a battle there, and picks its attacks by
them. Other players' units and buildings come from a separate
list of what is seen (`seen`). It keeps each force as a named group (`group`), named first for what is in it
(`@infantry-1`, `@mixed-army-1`) and then for its task (`@attack-blue`, `@defend-city`), and remembers the
battlefield on a board (`board`: a text map of its forces, the defences and enemies it knows, and what changed).
Short `BOARD:` lines on its replies say when a force is in reach of a tower or an enemy is closing in, and an
order whose way passes a known defence comes back with a `WARNING:` line. With Matrix Vision off the board holds
only what the player has seen. Every order is a real player command: online it reaches the other players like a
click, it is in the replay, it can do nothing a player could not, and it never moves your selection or
the camera. Each order's reply says what the game did with it, and **Agent actions** shows them all.

### What the game tells the agent

Whatever the game shows the player in words reaches the agent as text, in every mode: the red warnings
(POPULATION LIMIT REACHED, not enough resources), the message log, instructions and the big centre notices. It
reads them before its next move, so it stops repeating an order the game is refusing. Other players' chat, in the
setup room and in a match, reaches it too, and it answers in the game's chat (by the game's chat command on
Play-by-Wire and Hybrid, by the keyboard on Play-by-LMH). The browser's Global Chat room is left out.

### What the agent knows about units, buildings and wonders

The agent reads the game's own data files, so it does not guess what a unit, building, wonder or technology
does. Its `info` tool gives cost and upkeep, hit points, attack, armor, range and speed, the upgrade line, which
nations have it, the game's own help text with its numbers filled in (the Colosseum: borders +3, enemy attrition
+50%, Forts and Towers 20% cheaper), and, in a running game, what it deals more or less damage to and what hurts it
most. In a match it puts your price now first, asked from the game itself: what you pay for the next one (prices
grow with how many you own and with the age), what you have and what you lack. With RON Revived loaded it reads RON Revived's files first. It needs no game, and every Play and Matrix
Vision position allows it.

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
  caches, the window's browser data, and a record of each game (the debug sessions, in `state\runs\`).
- `%TEMP%\.net\RoN-RV-Debugger\`: a few small libraries (under 1 MB) that .NET unpacks from the exe when
  it starts, such as the loader for the window's WebView2.
- The workspace, `Documents\RoN-RV-Debugger\` unless you chose another folder: the agent's instructions,
  notes and skills, and the `reports` folder. At each start the program brings its own files there up to
  date, without overwriting what you or the agent added.
- `Pictures\RoN-RV-Debugger\`: the screenshots you save.
- The game's settings files in `%APPDATA%\Microsoft Games\Rise of Nations\` (`rise2.ini`, `autostart.ini`
  and `rise.ini`). While a game runs, the program changes them, after saving copies. It puts the originals
  back exactly when the game ends, or at its next start if it was closed abruptly. When you log off or shut
  down Windows with a game running, the program ends the game and puts the settings back first (Windows
  shows "Ending the game and putting its settings back" while it does). When you play yourself,
  your own display and sound settings are used, and only two lines of `rise.ini` change (the game's logs
  on, and its replays going to the run folder); afterwards only those two go back, so options you change
  in the game yourself stay. Your player profile is never edited: for Recording, its "Record games" option
  is turned on in the running game's memory only, and never saved.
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
