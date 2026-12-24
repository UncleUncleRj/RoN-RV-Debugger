# RoN-RV-Debugger

RoN-RV-Debugger (*Rise of Nations: Revived - Debugger*) is a Windows program for playing, testing and debugging Rise of Nations: Extended Edition and
[Plugin Loader mods](https://github.com/UncleUncleRj/RoN-Plugin-Loader) using a Claude agent, created by the makers of [RoN: Revived](https://github.com/RoN-Revived-Team/Revived-Mod).

### *This app <ins>requires a subscription to Anthropic Claude</ins> and an installation of Claude Code.*
- Required to use the agent debugger and AI player.

The game runs inside the a viewscreen in the app's window. An AI agent will play the game for you, repeat a
problem you describe, work out what went wrong and write a bug report. Optionally, it will watch you play, instead.

It works with the vanilla base game and with RON:Revived mod (both the Plugin Loader version and the older
`winmm.dll` version) as it was designed to help with that mod, but it should be compatible with any installed
mods. If not, use it's debugging features to fix it or the mod!

## What you need

- **Rise of Nations: Extended Edition** from Steam, started at least once. Preferably, use the 4GB patch to update it - the debugger will display if it's 2GB or 4GB.
- **Windows 10 or 11, 64-bit**, with **Microsoft Edge WebView2** (Windows 11 has it already; on Windows 10
  the program tells you where to get it).
- **Claude Code** and a Claude plan (Pro, Max, Team or Enterprise) or a Claude Console account. You sign in
  to Claude Code yourself; this program never sees your login. The agent's work counts against your
  plan's limits, like any other Claude Code session. No Claude Code yet? The program can install it.

## Getting started

1. **Open `RoN-Debugger.exe`.** The program isn't signed, so Windows may warn you: choose **More info**,
   then **Run anyway**. The first start takes a few seconds to unpack.
2. **Follow the setup.** It takes five short steps:
   - **The game:** it finds your game folder and checks it. Can't find it? Choose **Browse**.
   - **Warm-up:** it reads the game's files once, to start faster later.
   - **Claude Code:** it finds Claude Code, or offers **Install**.
   - **The workspace:** the agent's own folder (`Documents\RoN-RV-Debugger` unless you pick another).
   - **Done:** the main window opens with the **Guide**, which explains each part. Press `?` to see it again.
3. **Pick a model.** Each time you open the program, it asks which model the agent uses. More tokens buy a
   smarter model:

   | Model | Token use | Good for |
   |---|---|---|
   | **Haiku** (default) | Medium | Fast, simpler play |
   | **Sonnet** | Heavy | Good play and reasoning |
   | **Opus** | Extreme | The best play and reasoning |

   I highly suggest using Haiku due strictly to token usage.

   You can change it later in **Settings**. Starts by tools and scripts are never asked.
4. **Trust the folder.** The first time the agent starts, Claude Code asks if you trust the workspace.
   Its highlighted answer is **No, exit**: pick **Yes, I trust this folder** instead (arrow keys, then
   Enter). Sign in to Claude Code if it asks.

## Updating

When the program starts, it looks for a newer version on GitHub. If there is one, **New Update Available**
shows in the upper right with the download's progress. Click **Apply & Restart** whenever you like: during
the download it waits for it to finish, and with a game running it asks first. The program then replaces
`RoN-Debugger.exe` where it is, closes, and opens again. Your settings, logs and workspace stay.

- **The new version doesn't start?** Until it has, the version before is beside it as
  `RoN-Debugger.exe.old`: delete `RoN-Debugger.exe` and rename that file to `RoN-Debugger.exe`.
- **The download failed?** **Open release page** takes you to GitHub. Download `RoN-Debugger.exe` there and
  put it in place of yours.
- **It can't be replaced?** Keep the program in a folder you can write to (not `Program Files`).
- **Update available** instead of the button means this copy can't update itself: click it and download the
  new version by hand.

## Starting a game

Click **Start new game**. At the top, **Who plays** picks:

- **Agent:** the agent plays and you watch.
- **You:** you play in the game's own window, and the program records everything
  (see [Playing yourself](#playing-yourself)).

Then choose a game:

| Choice | What it does |
|---|---|
| **New battle** | Set up the map, nations, teams and rules, like the game's own setup screen |
| **New Conquer the World campaign** | The whole world, as the nation you pick |
| **Start the Game (Main Menu)** | Opens the game at its main menu |
| **Random Quick Match** | Starts at once: random map, 2 to 8 players on fixed teams, random rules, Conquest victory |

**Restart game** plays the same match again. **End game** closes the game and puts your settings back.
Both ask you to click twice, to be sure.

When an agent's match ends, the **after-battle report** appears: who won and why, the score over time and
the agent's results.

## The main window

| Part | What it's for |
|---|---|
| **The picture** | The game. It's for watching: your mouse and keys never reach it |
| **Play controls** (`-`, `Space`, `=`) | Slow down, pause, speed up. The agent never changes the speed you set |
| **Talk to Agent** | Send the agent a message. `Enter` sends, `Shift+Enter` makes a new line |
| **Agent actions** | Everything the agent did, and when it read and answered your messages |
| **Standing orders** (above Agent actions) | How many rules and orders the game carries out for the agent right now. **Hold** stops them at once; **Go on** lets them run again. Only you can end your Hold |
| **The panel** (``Ctrl+` ``) | **Claude Code** (the agent itself) and **Game output** (the game's messages). Its tab turns yellow when Claude Code asks you something |
| **Status row** | What kind of game runs, and whether it's plain Rise of Nations, RoN: Revived or a modded game |
| **RoN: Revived switch** | Turns RON Revived on or off. During a game it asks: restart now, wait, or cancel |
| **Theater** (`T`), **Full screen** (`F`), **Mute** (`M`) | A bigger picture, the whole screen, the sound off |
| **Save screenshot** | Saves the picture to `Pictures\RoN-RV-Debugger` |
| **New Update Available** | A newer version is out on GitHub and is already downloading. **Apply & Restart** installs it (see [Updating](#updating)) |
| **Settings** | The agent's model, starting the agent with each game, the mark keys, setup again and more |

**Online games:** ask the agent in Talk to Agent. Steam must be running. The agent plays under your Steam
name and joins only the game you name.

**Running setup again** (in Settings) with a different game folder while a game runs? Done asks first:
**End the game and finish**, or **Keep playing** (nothing changes).

## What you can tell the agent

Type in **Talk to Agent** in plain words, like you'd talk to a friend playing beside you. The agent reads
your message with its next move and answers in **Agent actions**. Some ideas:

| To... | Try saying |
|---|---|
| **Move the view** | "Move the camera to your army", "Follow your army", "Show me the enemy's capital" |
| **Pause or go on** | "Pause the game", "Resume" |
| **Build up** | "Train 5 more Citizens", "Put your idle Citizens to work", "Build a Granary by your farms" |
| **Research** | "Research the next Military upgrade", "Go to the next age" |
| **Fight** | "Attack the blue player's nearest city", "Pull your army back to defend the capital" |
| **Make deals** | "Offer an alliance to green", "Send your ally 200 food", "Declare war on red" |
| **Ask questions** | "What's my food income?", "What does the Colosseum do?", "Why did that attack fail?" |
| **Play online** | "Join Alex's game online" (Steam must be running) |
| **Find bugs** | "Write a bug report about what just happened", "Review my last match" |
| **Teach it** | "Remember: build Towers before attacking", "From now on, scout with cavalry first" |

A message that starts with **learn**, **remember**, **correction** or **from now on** is a lesson: the
agent writes it down and keeps it for every match after this one.

What the agent may do depends on the two switches below: it can't look through the fog with Matrix Vision
off, and online it can't move your camera.

## How the agent plays: standing orders

The agent doesn't press every button itself. At the start of a match it sets **rules** ("keep Citizens working",
"train an army") and a **list of orders** ("build a Market, then train a Merchant"). The program carries them
out every second. Some rules matter most when things go wrong: an attack on a city calls the nearest soldiers at once
and trains more until the attackers are gone, then the city gets its Citizens back and its buildings repaired. Two
Citizens in each city are its builders, so the others keep gathering. When an order is short of resources, it collects them (trading at the Market, moving Citizens,
buying the gathering technologies) and then sends the order by itself. The agent gets a report about once a game minute, and right away
when something needs it: an attack, a lost city, an order that failed, a message from you. It works on
Play-by-Wire and Hybrid, and stops when you press **Hold**.

## How the agent plays: two switches

Only you can flip these switches; the agent can't.

**Play** decides how the agent acts:

- **Play-by-Wire:** it gives the game orders directly, like clicks without a mouse. No mouse or keys at all.
- **Hybrid** (where every game starts): orders first, and the mouse or keys only when no order can do it.
  Agent actions marks those steps "by hand", with the reason.
- **Play-by-LMH** (look, mouse, hotkeys): it plays only by mouse and keyboard, like a person.

**Matrix Vision** decides what the agent may know:

- **Off:** only what your player could see in the game.
- **On:** everything the game engine knows, even what's hidden in the fog.

| | **Matrix Vision off** | **Matrix Vision on** |
|---|---|---|
| **Play-by-Wire** | Orders only; knows what you can see | Orders only; sees everything |
| **Hybrid** | Orders, mouse when it must; knows what you can see | Orders, mouse when it must; sees everything |
| **Play-by-LMH** | Mouse and keys; knows only the screen | Mouse and keys; may read the whole engine |

Single-player games start with Matrix Vision **on**, online games with it **off**. Online, turning it on
asks you to click twice.

**What the agent knows.** It reads the game's own data, so it knows each unit's cost, health, attack and
range, and in a match what the next one costs you. It hears what the game tells the player (warnings,
messages, other players' chat) and answers chat. It keeps a map of the battlefield in memory and is warned
when an army is about to walk into a tower. Every 2 game minutes a **play check** tells it which good-play
rules it's breaking (idle Citizens, buildings in the wrong place and so on), and it answers in Agent
actions.

## Playing yourself

Choose **You** under Who plays. The game opens in its own window with your own settings, and you play it
as usual. The program's picture shows a card instead, with **Bring game to front**.

- **The agent only watches.** It can read the match and answer questions ("what's my food income?"), but
  it can't touch your game.
- **Everything is recorded** in the session folder: each command you give, what happens, the game's errors,
  the screenshots and the game's own replay.
- **Screenshots** are taken by themselves when something goes wrong, and when you press the **mark key**
  (`Ctrl+Shift+F9`).
- **When the game ends,** the card offers **Open run folder** and **Review with the agent**.

## When something goes wrong

Every game is a **debug session**, whoever plays. The program saves it in
`%LOCALAPPDATA%\RoN-RV-Debugger\state\runs\`. **Open session folder** (in the status row) opens it.

- **Problems** (the game's errors and warnings) are counted in the status row. Click the count to see the
  latest ones. During a match they also show in the game's chat area as grey `[Debugger]` lines (Settings
  can turn these off).
- **Severe problems** (a crash, the game freezing, a serious game error) get their own folder with a
  screenshot, a small memory dump and the details. The agent then writes its guess about the cause in
  `guess.md` there.
- **Seen something only you noticed?** Press the **severe mark key** (`Ctrl+Shift+F10`) to save it as a
  severe problem.
- **Bug reports:** ask the agent to write one. **Open reports** opens the folder; send the report to whoever
  gave you the program.
- **No pop-ups during a match:** the game's message boxes are answered for you, and their text goes to the
  log.
- **Online matches** switch to a read-only mode by themselves: the program records but changes nothing.

## Good to know

- **Use one agent at a time.** Don't open the workspace folder in another Claude Code window (or VS Code
  with Claude Code) while the program runs: that second session would take the agent's messages.
- **Steam is on by default** for every start, because without Steam the game loads no mods.
- **Your game settings are safe.** While a game runs, the program changes the game's settings files
  (`rise2.ini`, `autostart.ini`, `rise.ini`) after saving copies, and puts them back when the game ends.
  If the program was closed suddenly, it puts them back at its next start. If you log off or shut down
  Windows during a game, it ends the game and puts them back first.
- **Antivirus warnings.** To show and drive the game, the program attaches to it with a tool called Frida
  and loads a small picture-capture library into it. Some antivirus programs flag tools like that. Ask
  whoever gave you the program before you allow it.

## What it puts on your PC

| Where | What |
|---|---|
| `%LOCALAPPDATA%\RoN-RV-Debugger\` | The program's settings, its parts (about 200 MB), logs and the record of each game |
| `%TEMP%\.net\RoN-Debugger\` | A few small libraries (under 1 MB) |
| `Documents\RoN-RV-Debugger\` | The agent's workspace and the `reports` folder (or the folder you picked) |
| `Pictures\RoN-RV-Debugger\` | Your screenshots |

It never writes into the game folder, and never changes your own Claude Code settings.

## Uninstall

1. Close the program, so your game settings are put back.
2. Delete `RoN-Debugger.exe` and the four folders above (keep any reports you still need).

Claude Code stays installed; remove it separately if you only installed it for this program.

## Licence

RoN-RV-Debugger is licensed under the Mozilla Public License 2.0 (`LICENSE`). The third-party parts it
carries, and their licences, are listed in `NOTICE.md`. Building it yourself: `docs/developers.md`.
