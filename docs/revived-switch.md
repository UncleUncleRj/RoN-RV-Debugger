# The RoN: Revived switch: turn RON Revived on or off and restart

Design, 2026-12-08. Status: approach chosen by the user 2026-12-08. Applies to RoN-RV-Debugger only (`engine/`,
`ui/`); the plugin loader and RON Revived are not changed. Version 0.5.1.

## Intent

The person wants to turn RON Revived on or off from the debugger's window and get the game restarted with the
change in one go, instead of editing files and relaunching by hand (user: "enable/disable Revived and restart the
game quickly by the interface").

## Decisions taken with the user (2026-12-08)

1. **The switch is the loader's own list, `<game>\plugins\load-order.txt`** (user: "let's do the txt file"). A
   leading `-` on a plugin's line turns it off (loader `order.h`; the debugger already reads it,
   `installed._load_order`). The change is lasting, not for one run: Steam's Play follows it too, until it is
   switched back. Rejected: a loader signal for one run only (no file change, no scripts, Steam's Play untouched),
   which needs a loader release.
2. **Flipping the switch while a game runs opens a popup:**

   ```
   Enable RoN: Revived            (Disable RoN: Revived when turning it off)
   The game must be restarted for changes to be applied.
   [Apply & Restart]   [Apply & Wait]   [Cancel]
   ```

   - **Apply & Restart:** writes the file and restarts the game.
   - **Apply & Wait:** writes the file now and leaves the game running; the person chooses when to exit. The next
     start of any kind (Restart game, New game, Steam's Play after the debugger ends the game) uses it.
   - **Cancel:** the switch goes back; nothing is written.
3. **Online games restart hard, after a goodbye in the chat** (user: "for online matches we have to force hard
   restarts by closing the app. But we could always send a good bye message through chat first"). Apply & Restart
   in an online match or lobby: the goodbye goes to all players, then the game is closed, then started again.
4. **The goodbye's text** (user):
   `RoN: Revived Debugger - Sorry! I had to force exit the game. This could be to change a setting, to fix a bug,
   or some other reason. A human likely chose to do this. Take care!`

## Our calls (the person may correct them)

- **Where:** a switch `RoN: Revived  Off | On` in the status row, beside the mod pill (`#modBtn`), in the style of
  the Play and Sight switches. Shown whenever RON Revived is installed through the loader (its DLL and ini in
  `plugins\`), with or without a game. Its look is the designer's (frontend-design skill). "RoN: Revived" is the
  name the pill already uses (`mods.LABELS`).
- **What it shows:** the setting in `load-order.txt` (what the next start uses), not what the running game
  loaded; the pill keeps showing the running game's plugins. While the two differ (after Apply & Wait) the switch
  carries a small "applies at next start" note.
- **No game running:** a flip writes the file at once, without the popup.
- **Restart offline** works as Restart game (`op_restart`): a battle replays the same match where it can, a Main
  Menu start opens the main menu again, a Conquer the World start begins a new campaign. A match that used
  Revived-only content (Romania, Revived's maps) restarts with what the game falls back to; Restart's own report
  already lists the options that differ. When there is nothing to restart (no start by this debugger), the game
  starts at its main menu.
- **Restart online:** an online match cannot be replayed (Restart is refused online today), so the game starts
  again the way it was started (the agent's online start, or the person's Main Menu start) and the person rejoins
  or hosts from the lobby.
- **The goodbye online:** the popup shows a text box with the goodbye (point 4), editable; empty sends nothing.
  The chat box takes at most 128 characters a line (`gametext.CHAT_MAX`), so the debugger splits the text at
  sentence ends (then at spaces) into lines of at most 128 characters: the default is two lines, "RoN: Revived
  Debugger - Sorry! I had to force exit the game." and the rest. It is said to all players through the existing
  chat (`op_chat`: by the chat keys in a match, by the room's chat line in the lobby), each line after the game's
  flood check lets it through, then about 2 s for the last line to go out, then the game is closed. A line the
  game refuses does not stop the restart; the debugger's report says so. Offline games have no text box.
- **Only the person flips it**, as the Play and Sight switches: the agent has no tool for it. The agent is told
  when it changes (a viewer message, as for a switch).
- **Locked** (shown greyed with the reason) while RON Revived runs as the older `winmm.dll` build, when no plugin
  loader is installed (`shfolder.dll`), and while a start, end or restart is under way.
- **Editing the file:** only the line whose id is RON Revived's (the plugin whose `.ini` `Name` is `RON Revived`,
  else the stem `RON Revived`) gets or loses its leading `-`; comments, other plugins, their order, the encoding
  (BOM or not) and the line endings stay as they are. A missing line is added at the bottom (`-RON Revived` to
  turn it off; nothing is needed to turn it on, as the loader appends a found plugin turned on). Written to a
  temporary file and swapped in. Offline Apply & Restart writes between the game's end and the new start; Apply &
  Wait writes while the game runs, which is safe: the loader writes the file only at its start and from its own
  in-game Plugins panel.
- **Known, left alone:** after Apply & Wait, pressing Apply in the game's own Plugins panel saves that panel's
  list (read at the game's start), which overwrites ours.

## What happens at the start after a flip (the loader, not us)

Loader 1.2 runs RON Revived's `uninstall.rbat` (turned off) or `install.rbat` (turned on) at that start, before
any plugin loads, in a visible console window for a second or two: they put the game's own launcher back in
`<game>\patriots.exe`, or RON Revived's launcher in its place. The debugger starts `riseofnations.exe` directly,
so the swap matters only for Steam's Play. A failed script turns the switch back (the loader's rule); the
debugger shows the file as the loader left it.

## Checks

- Unit tests for the file edit (comments, BOM, CRLF and LF, a missing line, other plugins, case) and the goodbye
  split.
- Live, on a mirror copy of the game (`devtools/game-mirror`, loader 1.2 + RON Revived), never the live install:
  flip off and on with no game; Apply & Restart and Apply & Wait offline; the scripts' launcher swap; the
  goodbye's two lines in an online lobby and the flood check's gap.
