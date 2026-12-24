# RoN-RV-Debugger

**An AI plays Rise of Nations while you watch, and helps you find what's broken.**

RoN-RV-Debugger (*Rise of Nations: Revived - Debugger*) is a Windows program for playing, testing and
debugging Rise of Nations: Extended Edition and its mods. It comes from the makers of
[RoN: Revived](https://github.com/RoN-Revived-Team/Revived-Mod).

- The game runs in a screen inside the program's window.
- An AI agent plays the game for you. Describe a problem, and it repeats the problem, works out what went
  wrong and writes a bug report.
- Or you play, and the agent watches.

### *This app <ins>requires a subscription to Anthropic Claude</ins> and an installation of Claude Code.*

The agent and the AI player don't work without them.

![The RoN-RV-Debugger window: the game in the middle, the agent's actions on the right](docs/RoN-Debugger-SS.png)

It works with the plain game and with RoN: Revived. It should work with any other mod too. If it doesn't,
use the debugger to find out why!

## What you need

- **Rise of Nations: Extended Edition** on Steam, started at least once. The 4 GB patch is a good idea: the
  program shows whether your game has 2 GB or 4 GB.
- **Windows 10 or 11**, 64-bit.
- **A Claude plan** (Pro, Max, Team or Enterprise) or a Claude Console account.
- **Claude Code.** Don't have it? The program can install it for you.

The agent's work counts against your Claude plan's limits. The program never sees your Claude login.

## Get started

1. **Download `RoN-Debugger.exe`** from the
   [latest release](https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/latest) and open it. Windows
   may warn you: choose **More info**, then **Run anyway**.
2. **Follow the setup.** It finds your game and Claude Code. If it can't find the game, choose **Browse**.
3. **Pick a model.** This is the AI that plays:
   - **Haiku** (the default) is fast and uses the fewest tokens. Use this one.
   - **Sonnet** plays better and uses a lot more.
   - **Opus** plays best and uses the most.
4. **Say yes to the folder.** The first time, Claude Code asks if you trust the agent's folder. The
   highlighted answer is **No, exit**. Use the arrow keys to pick **Yes, I trust this folder**, then press
   Enter. Sign in to Claude Code if it asks.

When setup is done, the **Guide** opens and explains each part of the window. Press `?` to see it again.

## Play a game

Click **Start new game**. Choose who plays:

- **Agent:** the agent plays and you watch.
- **You:** you play in the game's own window, and the agent watches.

Then choose a game:

| Choice | What you get |
|---|---|
| **New battle** | You set up the map, nations, teams and rules |
| **New Conquer the World campaign** | The whole world, as the nation you pick |
| **Start the Game (Main Menu)** | The game's main menu |
| **Random Quick Match** | A random match, right away |

While the agent plays, you only watch: your mouse and keys don't reach the game. `Space` pauses, `-` slows
the game down and `=` speeds it up.

**Restart game** plays the same match again. **End game** closes the game.

## Talk to the agent

Type in **Talk to Agent** in plain words, like you'd talk to a friend playing beside you. It answers in
**Agent actions**.

| To... | Try saying |
|---|---|
| **Move the view** | "Show me the enemy's capital" |
| **Build up** | "Train 5 more Citizens" |
| **Fight** | "Attack the blue player's nearest city" |
| **Make deals** | "Offer an alliance to green" |
| **Ask questions** | "Why did that attack fail?" |
| **Play online** | "Join Alex's game online" (Steam must be running) |
| **Teach it** | "Remember: build Towers before attacking" |

Start a message with **remember** or **from now on** and the agent keeps it as a lesson for every match
after this one.

## Find a bug

Every game is recorded, whoever plays.

1. **Saw something wrong?** Press `Ctrl+Shift+F10`. That saves the moment, with a screenshot.
2. **Tell the agent:** "Write a bug report about what just happened."
3. **Click Open reports** and send the report to whoever gave you the program.

Crashes and freezes are saved by themselves.

## Good to know

- **Updates are easy.** When **New Update Available** shows in the upper right, click **Apply & Restart**.
- **One agent at a time.** Don't open the agent's folder in another Claude Code window while the program
  runs.
- **Your game is safe.** The program never changes your game folder. It changes a few game settings while a
  game runs and puts them back when the game ends.
- **Your antivirus may warn you.** The program has to hook into the game to show and control it, and some
  antivirus programs flag that. Ask whoever gave you the program before you allow it.

## Want more?

- **[The full manual](docs/manual.md):** every button, how the agent plays, playing yourself, fixing
  problems, what the program stores on your PC, and how to uninstall it.
- **[For developers](docs/developers.md):** how to build it and how it works inside.

## Licence

RoN-RV-Debugger is licensed under the Mozilla Public License 2.0 ([LICENSE](LICENSE)). The third-party
parts it carries, and their licences, are listed in [NOTICE.md](NOTICE.md).
