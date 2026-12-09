rondbg - run and test Rise of Nations without it ever appearing on your screen
==============================================================================

rondbg starts Rise of Nations: Extended Edition hidden ("headless"), lets an AI agent (or you, from
the command line) play it with a virtual mouse and keyboard, and shows the live picture, the agent's
pointer and every action in a browser tab. Your own mouse, keyboard and window focus stay yours the
whole time. It is made for testing mods.

Needs: Windows 10 or 11 (64-bit) and Rise of Nations: Extended Edition from Steam. Nothing else:
Python and everything it uses are inside this folder.


Getting started
---------------
1. Unzip this folder anywhere (a short path without special characters is best).
2. Open a command prompt in it and run:

       rondbg start --autostart "--switch=-automation" --unpause

   This starts a quick single-player match with the game hidden. It takes 20-60 seconds.
3. Watch it:

       rondbg view

   opens the live viewer as a tab in Brave (or your default browser). It shows the game (with a
   full-screen button in the lower-right corner of the picture, shortcut F), streams its
   sound (with a Mute / Unmute button, shortcut M; click once anywhere on the page if the browser waits
   for a click before playing audio), and logs what was done to it. Three things on it act on the match: Restart game (the same match again from the start) and End game
   (stop and close the game), each after a second click, and the Talk to Agent box, which passes what
   you type to the AI agent driving the game ("build a church", "press Esc"). An agent reads it with its
   next command; "rondbg inbox" shows it if you drive the game yourself. The viewer's Save screenshot
   button keeps your own pictures apart, in your Pictures folder under rondbg.
4. Try a few commands:

       rondbg screenshot              saves a PNG of the game (in the run folder)
       rondbg click 640 360           clicks the middle of the picture (coordinates as in a screenshot)
       rondbg key F10                 opens the game menu; "rondbg key esc" closes it
       rondbg state                   game time, ages, resources of each player
       rondbg panel                   what is selected and the command buttons, without a picture
       rondbg keys farm               the hotkeys whose name has "farm", and the menu each works in
       rondbg pause / resume          stop and restart game time
       rondbg status                  is it running, drawing, which exe
5. When you are done:

       rondbg stop

   stops the game and puts your settings back exactly as they were.

"rondbg --help" lists every command; "rondbg <command> --help" explains one.


What it changes, and what it never touches
-------------------------------------------
- It never writes into the game folder.
- For each run it backs up rise2.ini and autostart.ini (in %APPDATA%\Microsoft Games\Rise of Nations),
  writes test settings (windowed 1920x1080, intro videos skipped; the game's direct speaker output is
  silenced so sound plays only through the viewer tab) and restores the originals
  when the run ends - also after a crash: the next rondbg command restores them first.
- It never edits your player profile. If your profile has "Start Game Paused" on, --unpause takes care
  of it for the run only.
- Steam's overlay is kept out of test runs (add --steam to allow it).
- Each run gets a folder in %LOCALAPPDATA%\rondbg\runs\ with run.json (what was started, which exe,
  what changed), actions.jsonl (every action), events.jsonl (the game's debug output) and shots\.


Which game exe
--------------
rondbg checks riseofnations.exe before every start and accepts only the unmodified Steam exe, or the
same exe with the 4 GB (large address aware) patch. "rondbg status" and the viewer show which one it
found: "stock" or "stock+4gb". Other exes (for example a patched balance-mod exe) are refused.


Testing mods
------------
Mods that load through the RoN Plugin Loader (shfolder.dll plus a plugins\ folder) are loaded as
usual: rondbg runs the game from its own folder. To test a mod without installing it into your real
game folder, use a separate copy of the game and point rondbg at it:

    set RON_DIR=D:\RoN-test-copy
    rondbg shutdown
    rondbg start --autostart "--switch=-automation" --unpause

(rondbg also finds the game on its own through your Steam libraries; RON_DIR overrides that, and so
does a file %LOCALAPPDATA%\rondbg\config.json containing {"game": "D:\\path\\to\\Rise of Nations"}.)


For an AI agent (MCP)
---------------------
rondbg-mcp.cmd is an MCP server (stdio). With Claude Code, from this folder:

    claude mcp add rondbg -- "%CD%\rondbg-mcp.cmd"

The agent then has tools such as start, look (see the picture, or zoom into part of it), click, drag,
key, type, state, panel, keys, pause, step, eval, atlas (look up how the engine works), screenshot, view,
inbox and reply (your messages from the viewer, and its answers), restart and stop. Input is refused in
multiplayer games, except in online mode.

Online mode: "rondbg start --online" starts the game with Steam on at the main menu, for an online game
the agent joins through the game's own lobby. The viewer's switch "Play-by-Wire | Play-by-LMH" sets how
the agent may play: Play-by-LMH (Look, Mouse, Hotkeys) lets it, during a match, only look at the picture,
read the command panel and open windows, and use the mouse and the keys, like a person at the keyboard;
Play-by-Wire allows every command. Online mode starts on Play-by-LMH, and switching to Play-by-Wire in an
online game asks for a second click. Every other start uses Play-by-Wire. The agent plays on your Steam
account: let it join only games you choose.

"atlas" (and the checks "eval" makes) read the Rise of Nations Engine Atlas online, at
https://riseofnations-dev.neocities.org, and keep a copy for a day. Without internet they use the copy
that came with this package, which may be older.

ronplay.md holds play tips an agent has learned from its own mistakes ("symptom -> fix", one line
each). Tell your agent to read it before playing, to check it when something it tries fails, and to add
a line whenever it works something out. Share your copy back if it learned something new. ronkeys.md lists every hotkey by what must be
selected; it was made with the game's default keys plus one player's few changes (marked "default").


Good to know
------------
- The first start of a session also starts a small background helper (the "daemon"); it stops by
  itself after an hour without commands, or with "rondbg shutdown".
- Some antivirus programs dislike debuggers that attach to other programs; rondbg uses Frida to do
  that. If a start fails at once, check your antivirus log.
- The game draws about 60 pictures a second while headless; the viewer shows about 15.
- If something goes wrong, the run folder (see "status") holds the details; please send it with
  your report.

Licenses: Python (licenses\python-LICENSE.txt) and Frida (licenses\frida-*) are included unchanged.
