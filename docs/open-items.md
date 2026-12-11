# Open items

Wire play and Sight (0.2.0, 2026-12-02, `docs/wire-play.md`) left the items in the first section. The final review of 0.1.0 (2026-12-01) found no Critical issues; its eight Important findings were fixed before the merge. The Minor findings it left are in the sections after that, most likely to matter first.

## A fresh player every few minutes (0.7.26, 2026-12-11)

- Done: once the playing `ron-player`'s context passes 50k tokens the engine asks it to hand over (a
  `HANDOVER:` line, again each 10k more); it ends with a `HANDOVER` report and the main agent starts a fresh
  player with it (`docs/design.md`, "What the player costs"). Owner: yes to the fresh player.
- Seen live (run 2026-12-11-005, Opus at medium, ended by End at 6:01 game time, 6.5 min): three handovers,
  each at 50k; 4 to 5 s with no player each time; the main agent took 2 replies a handover (14 replies, 0.71M in
  all). The reports carried the plan (cities, groups, what is under way) but ran ~200 words (the rule says 150).
  Message #7 (a lesson) came to the third player, was answered and saved.
- Measured: the four players took 114 replies and 4.71M (41k a reply; 0.7.25: 58k); with the main agent 5.42M,
  about 0.85M a minute, no lower than 0.7.25's 0.75M because the players replied more often (18 a minute, was
  13): they seldom waited (`events` with a wait 1 to 6 times per player), 40% of their turns had a single call,
  median 2.7 s between replies. Each reply added ~0.9k: ~40% the player's own output (thinking and calls,
  ~245 tokens a reply), the rest tool results. Two minimap looks were 80k and 97k characters of picture
  (~90 tokens each: harmless).
- Open: the reply rate is now the lever: pace the turns in the engine (at most one turn every ~8 s), or make
  each turn's orders go out with `events(wait=8)` in the same turn. Owner, 2026-12-11: "keep that in open items
  for now" (not built).

## The player's tokens: compressed, fewer replies (0.7.25, 2026-12-11)

- Done: the player's agent file is its rule sheet (was: it read `ronplay.md`, the `rvdbg-play` skill and
  `rules/play.md` whole, ~17k tokens kept in every reply); it reads only the lessons and its mode's section of
  `ronplay.md`; it gets 42 of the 66 tools (`tools:` in its frontmatter); it decides about every 8 game
  seconds (was 3 to 5) and sends independent calls together in one turn. Owner: compress (about -25%), then a
  third fewer replies.
- Done: the program's default model is Opus again (`--model opus`), every launch at `--effort medium`, the
  player at `effort: medium` (was low); owner: "switch opus 5.5 back on. Make sure it's set for normal / medium
  thinking".
- Measured live (run 2026-12-11-004, Opus at medium effort, against run 2026-12-11-003's Sonnet player): the
  first 85 s took 25 replies and 0.91M tokens (was 33 and 2.36M: -61%); the first reply re-read 25k (was 37k).
  The whole 7.7 min took 100 replies and 5.8M (about 0.75M per minute).
- Open: the history is now the largest part late in a match (the context grew from 25k to 87k over 100
  replies, about 620 tokens a reply); a fresh player every few minutes with a short handover (done in 0.7.26),
  or shorter tool replies, would cut it. Whether the player keeps the economy busy at 8 s is not yet judged.

## The player follows the program's model (0.7.24, 2026-12-11)

- Done: `ron-player` was pinned to `model: sonnet`, so on 0.7.23 the Haiku main agent handed every match to
  Sonnet: its first 85 s spent 2.36M of the session's 2.64M tokens (33 replies, 37k-81k context each, 96% cache
  reads; owner: "it spent 2 and a half million tokens in under 2 minutes"). Now `model: inherit`: the player runs
  on the model Settings picks.
- Open: a player reply comes every 2.5 s or so and re-reads the whole context, so a match's count grows with its
  length times its context; fewer, larger steps per reply or a smaller context would lower it.

## Haiku is the agent's default model (0.7.23, 2026-12-11)

- Done: the agent setting "Default" now launches the agent with `--model haiku` (Claude Code's alias for its
  latest Haiku: 5.5) instead of no `--model` (the person's own Claude Code default, Opus here); owner: "let's
  try Haiku 5.5 for this next build", "instead of changing my default, can't you just set the program to
  Haiku?". No settings file changes; Settings names it "Default (Haiku)"; Sonnet and Opus stay choices.
- Open: whether Haiku plays well enough (the play check's rules, the ally requests' weighing, CtW turns) is
  not yet seen; Sonnet is the step up if it does not.

## The agent's tokens counted from the program's start (0.7.22, 2026-12-11)

- Done: the readout counts only replies written after the program started (`RVDBG_PROGRAM_STARTED`, the reply's
  transcript `timestamp`); before, a session connected from outside showed its whole life (394.5M tokens over 8
  hours, 99% cache reads). The tooltip names the start time.
- Open: the panel says "Claude Code Not started" while it shows the use of a session outside the program (one that
  drives the engine through `rvdbg`); the readout could say whose session it counts.
- Open: the readout counts tokens, not their price; cache reads (about 99% of a long session's count) cost far less
  than fresh input, so a cheaper model lowers the price and the time per reply, not the count.

## The ally panel answered; weighing help; the session's model and tokens (0.7.21, 2026-12-11)

- **RON Revived's ally panel** (the person: "try to figure out how to detect the Revived dialog popping up"):
  found in the game's memory, a 460 x 178 IFaceButton under the Console (`allypanel.py`), watched once a second
  (its showing and hiding in the action feed and the timeline), and answered on it: `diplomacy help|refuse` press
  Accept or Decline and count the press only when the mod's answer line reaches its log. Run 2026-12-10-011 sent
  the tribute by order, which the mod never counts, so the panel stayed up and both requests "ran out
  unanswered" (`docs/ally-requests.md`).
- **Weighing** ("make sure the agent weighs if it should send help or not"): the ALLY REQUEST message carries the
  facts (what the ally saves for, your stock, income and what you keep, your army, both scores), help and refuse
  need `why`, and rule 13 in `agent/rules/play.md` says when to help and when to refuse.
- **The session's model and tokens** ("which model is being used and how many tokens have been spent in real
  time ... that session"): in the agent panel's head, from the session's transcript (`agentuse.py`, a new
  `SessionStart` hook). The hook now exits 0 with the engine down (the open item below is fixed).
- **Not run live yet:** the panel found and pressed in a running game with RON Revived, the mod's answer line after
  the press, and the readout during a real session in the app (unit tests, the UI check and a read of a real
  transcript only).

## The engine hang of run 2026-12-10-010; a game that stops answering (0.7.20, 2026-12-10)

- **What happened:** at 7:02 (frame ~6342) every call to the game stopped getting its reply while the game ran on:
  the agent's `units --idle`, its play-check answer, `status`, then End and the app's shutdown; the window said
  "Disconnected, last update N s ago"; the app killed the engine after 30 s and the person ended the game in Task
  Manager. Cause (code and timing): a lock cycle. The Recorder's tick held its lock while its once-a-minute status
  line called the game (`_you_status_line`: `rpc.status()`, `players`); the reply comes through Frida's message
  thread, which at that moment handled the notice "Arquebusiers created." and waited for the same lock
  (`Recorder.after_notice`, since 0.7.14). The 7th status line was due at frame 6330 and was never written.
- **Fixed:** (1) the person's idea, a queue: Frida's thread only queues the game's messages and one worker handles
  them (`Game._on_message`); (2) the status line is read outside the Recorder's lock; (3) a game that stops
  answering is found within about 17 s (`rpclink.py`): every thread's stack goes to `hang-<time>.txt` in the run
  folder, calls fail at once with a clear error instead of hanging, the window says "Game not answering for N s:
  press End game"; (4) End then end-tasks the game at once and puts the settings back (the person: "if it has no
  working connection to it, it detects that and just end-tasks the game"). Tested by unit tests (the new
  recorder test fails on 0.7.19's code); not yet seen in a live hang.
- **Open:** a hang whose cause is in the game's script (not the engine's Python) shows in the dump only as calls
  waiting; the app's own 30 s shutdown grace is unchanged (the engine now answers End and shutdown while the
  game is silent, so it is not reached).

## Random Quick Matches by Conquest only (0.7.19, 2026-12-10)

- **The victory is always Conquest** (user: "set the random rules to victory by elimination only, the rest of the
  rules (except speed) can be random (within logical reason to not have a 2 minute game)"): `battle.QUICK_VICTORY`,
  by its place in the list. `GameDaemon::process_victory` and `Leader::gain_tech` check every other goal only under
  its own victory, so Musical Chairs (the 2:00 end of run 2026-12-10-004), an instant territory win (the 2:59 end of
  run -008), score, income, a time limit and the tech race no longer end a Quick Match. The guards against a match
  nobody may fight stay; under Conquest such a match would never end. The after-battle report leaves out the goals
  its victory never checks. Tested by unit tests (1,000 rolls); not yet seen in a live Quick Match. Still possible:
  an early loss to a rush where the elimination rule is Sudden Death (any city lost) and no peace was rolled.

## The play check from 1:00; tech prices by the Technology setting (0.7.18, 2026-12-10)

- **The play check comes at 1:00, 3:00, 5:00 ...** (user: "start the cycle at 1, then 3 etc."), on fixed times:
  a block that comes late no longer pushes the later ones back (app run 2026-12-10-006 drifted to 8:11, 10:24 and
  12:42). Tested by unit tests only; the first block at 1:00 in a live match is not yet seen.
- **Tech prices outside a match**: `info` gives a technology's cost at Normal technology costs (the data in tens,
  Written Word 120 timber 50 wealth) and the Technology setting's factors, read from `TypeData::get_cost` (Cheap
  x2/3, Expensive x5/4, Very Expensive x3/2; x3/2 and x2 for an age or a knowledge price). It was "12t/5g", and the
  180t/75g once charged had been put down to a Gunpowder start: it was the Very Expensive setting (runs 2026-12-10-003,
  -005 and -006 charged 180t/75g, 120t/50g and 80t/33g under Very Expensive, Normal and Cheap and Fast).
- **A Random Quick Match can end in minutes on territory** (app run 2026-12-10-008): it rolled the Territory
  victory at 30% of the world and a team of three (Dutch, Spanish, Bantu) of seven players; Territory wins at once
  with no countdown, so at 2:59 everyone else was defeated and the autostarted game quit. The agent saw only
  "defeated" and no attack. Fixed in 0.7.19: the victory is always Conquest.

## Your price now from the engine; the armed Caravans and Merchants (0.7.17, 2026-12-10)

- **`info` gives your price now** (user: "make sure it knows what the real costs of something is from the engine"):
  in a match the first cost line is the price the game charges you, `TypeData::get_cost` through one `costs` job,
  with your stock and what you lack; the data's cost follows as its base. Before, `info` gave only the data's cost
  ("Cost in the data 12t/5g") and pointed elsewhere, and the agent learned real prices only from refused orders.
  Checked live (rondbg run 2026-12-10-005, Inca): Citizen 25 food (data 20, +1 for each of 5), Written Word 120
  timber 50 wealth (data 12t/5g), Barracks 120 timber, Caravan 10 food 30 timber; the Small City's and Library's
  buttons (`options`) gave the same.
- **C3 and C5 count the armed kinds** (app run 2026-12-10-007, Dutch: "Caravans 0 of a maximum 4" with four Armed
  Caravans out, and rare resources named again with Merchants on them): Armed Caravan (0x3C), Armed Merchant (0x3E)
  and Fur Trapper (0x190) now count. The Caravan maximum read itself was checked live in run 2026-12-10-005: 0 with
  one city (no city pairs), as the formula gives.

## The play check in the viewer, answered; the Caravan maximum (0.7.16, 2026-12-10)

- **The feed entry and the answer** (`docs/play-check.md`, "In the viewer"): tested by unit tests only (the
  Tracker, the ops, `reply --check` through `Daemon.handle`). Not checked live: the entry in the app's feed, its
  "Answered" state, and whether the agent now answers each block and sends Merchants.
- **C5 against the HUD's maximum**: `LeaderData::get_caravan_limit(leader, 1)` by a `call` job; the arguments are
  pinned by a test, the read itself not yet checked in a live match. Caravans queued at a Market are not counted.

## The play check (0.7.15, 2026-12-10)

- **The play check** (`docs/play-check.md`): five checked rules (C1-C5) every 2 game minutes and nine reminders.
  C5 catches only no Caravan at all (the HUD's n/max is not read); missing buildings per city, research and
  spending are reminders only. Checked live once (rondbg run 2026-12-10-003, Inca, Matrix Vision on): a Barracks
  laid 5 tiles from Cuzco's centre and a Woodcutter's Camp outside the circle; at 2:03 the block named both (C1,
  C2) and the rare resources with no Merchant (C3). That run also listed an oil patch as a rare resource: fixed
  (goods types 0..5 are the base resources) and checked again in run 2026-12-10-004. Not checked live: Matrix
  Vision off (rare resources on explored ground only), C4, C5, and the block in the app itself.

## The after-battle report, the quit guard, the endless queue (0.7.14, 2026-12-10, run 2026-12-10-004)

- **The after-battle report** (`docs/aftermatch.md`): its reasons are worded for the rules seen so far (Musical
  Chairs, an elimination after a lost city, the time limit, every rival out, End). Other victories (Wonder,
  Territory, Economic, Score) fall back to the game's own words or "Won (rule)". The Wonder moment needs the
  building's name to match `gamedata`'s Wonder list. The rondbg viewer (`devtools/rondbg/viewer`) has no end
  screen; `aftermatch.txt` is there for it.
- **The quit guard**: stops the stock exit crash when Steam did not start (`docs/debug-sessions.md` "The quit
  crash"). Checked live once (rondbg, 2026-12-10: Steam kept out, 2 players, Musical Chairs every 2 minutes,
  `-automation`): "Agent Smith defeated." at 2:00, the game quit with no crash, the skip line in `debug.txt`, and the
  report written. Not yet run in the app itself (its window's end screen was checked against the fake backend).
- **Random Quick Matches** always start at Normal speed (user, 2026-12-10). Musical Chairs can no longer end one
  (0.7.19: the victory is always Conquest).
- **The endless queue**: `order use ... endless` now says how many units bought before still wait behind the one
  in production and how to cancel them (`order unqueue --slot 1`); `ronplay.md` and the play skill say to queue one
  unit, then turn endless on.

## The game's data, stock-game messages, End (0.7.13, 2026-12-10, run 2026-12-10-003)

- **`info`** (the agent guessed the Colosseum's effect in that run): read from the data files and checked against
  live prices (Citizen, Scholar, Woodcutter); the damage table read live (Phalanx: archers and gunpowder hurt it,
  it beats cavalry). Open: a tech's cost was the data figure only (since 0.7.18 the Normal price and the Technology
  setting's factors; in a match the engine's price, 0.7.17); the numbers in the Library's
  category texts show as `?` (`Scene::set_help_type` fills them from another branch); `LeaderData::strong_vs`, the
  game's own "strong against" list, is a long hard-coded chain and not ported (the damage table stands in).
- **Stock-game messages** (`vanilla.py`, `docs/debug-sessions.md`): matched by text and function, so a mod's own
  file giving the same text is left out too.
- **End is no crash**: unit tests only; the race itself (Frida's `detached` before `finalize`) was not forced live.

## The score (0.7.12, 2026-12-10)

Until 0.7.12 every score we showed (`state`, the Players strip, the Sight summary, `match.txt`) was the wrong
field: `+0x18` of the leader's encoded block, `LeaderDataEncrypt::leftover`, not `+0x18` of the leader record. That
is why it swung from minute to minute in runs 2026-12-10-001 and -002. The score is now `LeaderData::score`, the
player's own, which `Leader::compute_score` sums every tenth frame and the script function `score` returns. In a
team game (`Game::is_team_game`) each player also has `team_score`, shown as "score N (team M)": the score the
score list and the Score victory use (`LeaderData::get_team_score`), the average of the player's score and its
team-mates' (during a match, players allied both ways), rounded toward zero. Still open: not run live (unit tests
only).

## Fixes from run 2026-12-10-002 (0.7.11, 2026-12-10)

0.7.11 fixes four things that run showed:
- **Idle events** take the game's own test (`ScenarioFuncSet::find_idle_citizen`): Citizens on the map with no
  order. Scholars never go idle (they work inside a University); the 10 "your Scholar idle" lines were ours, and
  so was the ronplay line that told the agent to order Scholars into a University (removed).
- **A tech already researched** is refused as such (`LeaderData::has_tech`), with the line's next level; it used
  to read "does not make The Art of War" (the tech came with the Industrial start).
- **A build order for non-Citizens** is refused; the game only moved a Rifleman to the site.
- **Tech names**: research lines, order lines and `research --type` use the names the game shows in each age
  (`Thermodynamics (Science 1, Written Word)`).

Still open:
- **Not run live**: all four (unit tests and the agent harness only). `has_tech` is called on the game thread
  like `researching`; the per-age names come from the files on disk, not the game's memory, so a plugin that
  changes them in memory only would not show.
- **The score still swings** (8641, 16001, 15137, 11553, 13665, 9729, 12993 in that run): explained and fixed
  in 0.7.12 (we read the wrong field).
- **No Military research in 7 minutes** while pop sat at 50/50: a play problem, not a tool one; the new refusal
  names the next level instead of a misleading "does not make".

## Fixes from run 2026-12-10-001 (0.7.10, 2026-12-10, `docs/ally-requests.md`)

0.7.10 brings three things. RON Revived's ally requests now reach the agent, which answers with
`diplomacy help|refuse`. A refused train or research names each building's reason, "still being built"
included. And `events` re-reads your player every 5 s, writes every drain to the timeline, and names a hit by
the victim's own side "own fire". Still open:
- **Not run live**: an answer by `diplomacy help` (the taunt or the tribute), the ally's march after it, and
  the construction-site reason in a refusal (unit tests and the agent harness only).
- **Why `me` named another seat early in the match** is a hypothesis (read while the match loads); the 5 s
  re-read covers it without proving it.
- **Every player's score swings between about 8k and 15k** from minute to minute in that run: our read did it
  (the wrong field; fixed in 0.7.12).
- **`devtools/rondbg/ronplay.md` is an older copy** of `agent/ronplay.md` (160 lines against 181), and
  the workspace's `rondbg` skill still points at it.

## The Conquer the World second-battle crash (0.7.9, 2026-12-09)

Fixed in 0.7.9: the record hook inside `Game::run` overwrote `Game::run_solo`'s `Game *`, so a campaign's
second battle crashed (`docs/developers.md` "Hooks inside a function"). Found on the way, still open:
- **Crash at a normal match's end** (app run 2026-12-09-007, access violation in `ucrtbase`): outside a
  campaign `run_solo` hands the same bad pointer to `Game::close`, so it is probably the same cause. Not
  reproduced either way.
- **Crash at the campaign's setup** (app run 2026-12-09-010, `String::operator=` in `Tribes::init` from
  `ConquestSetupWin::on_button_clicked`): before any battle, so not this cause. Unexplained.
- **A false freeze** (runs 2026-12-09-027 and -032): after a resign, at "Game Over. Press F10 for menu."
  with no window, the game makes no new frames while the match still counts as playing, and the engine
  logged "no new frame for 5 s while the match plays" as a severe freeze.
- **The engine press of "Continue to Strategic Map"** (`modal --press QUIT_CTW` on `EndGameWin`) raises
  an exception inside the press: the game logs "EndGameWin ended via quit button." but the window stays.
  Still there with the fix (run 2026-12-09-032), so not this cause; a mouse click on the button works.
- **`campaign move` hit the wrong territory**: now and then its click landed on a Lakota territory and
  opened their declare-war Yes/No window; No and the move again worked.
- **RON Revived's `Error::report` hook stays off in a debugger run**: the debugger hooks `Error::report`
  first, and RON Revived's own hook checks the function's first bytes, finds Frida's jump and quietly
  skips itself.

## Play's three positions, Matrix Vision and the new Wire commands (0.7.0, 2026-12-09, `docs/pure-wire.md`)

Play is Wire, Hybrid or LMH, and Sight became the on/off switch Matrix Vision (user decisions,
2026-12-09). Wire gained the rest of the unit and building commands, battle diplomacy (`diplomacy`) and the
Conquer the World map (`campaign`); on the map Wire refuses the mouse and keys. Built and covered by the engine
and UI tests. Live-checked: the engine press (`modal --press`). Not yet tried in the game: the new order verbs,
`diplomacy`, `campaign` (each research file's "Built" section lists its checks). Not built: the Negotiate
window's trade lists, nuke targeting on the map, `air-strike` on a tile (`docs/pure-wire.md` "Still open").
To watch for: how often Hybrid falls back to the mouse and keys, and whether its reasons in Agent actions say
which order was missing.

## The RoN: Revived switch (0.5.1, 2026-12-08, `docs/revived-switch.md`)

Built and covered by the engine and UI tests; not tried live (the user tries new UI features and reports,
2026-12-08). To watch for:
- **Restart after turning Revived off** when the match used Revived-only content (Romania, Revived's maps): what
  autostart falls back to, and whether Restart's report lists it clearly.
- **The goodbye's two lines** in an online lobby and match: whether the game's flood check lets the second line
  through within the 10 s of retries, and whether 2 s is enough for the last line to go out before the game closes.
- **The online lobby's window class**: the goodbye is typed only in `SetupWin`; if the lobby is another class, the
  goodbye is skipped there (the report says so).
- **The loader's scripts** after a flip (the launcher swap in `patriots.exe`, a console for a moment) under the
  debugger's own start, which runs `riseofnations.exe` directly.
- **Known, left alone:** Apply in the game's own Plugins panel after Apply & Wait overwrites our change.
- **A UI check flaked once** (2026-12-09, `build.ps1 -Test` after merging main into `claude/ui-pill`): in `playing`,
  "RoN: Revived switch with a game" timed out waiting for `POST /api/revived (Apply & Wait)` (6 s), and the next
  check, "after Restart engine a new #1 starts unread", timed out on `POST /api/say`, probably from the first. The
  same code passed 106/106 just before and right after. Ruled out: a missed click (`click` calls the element's
  `click()`), a busy fake backend (`ThreadingHTTPServer`), disabled popup buttons (only during an apply). Not ruled
  out: machine load or the page's request timing. If it comes back, log the page's requests around the click.

## Debug sessions (0.5.0, 2026-12-08)

Design `docs/debug-sessions.md` ("As built" for the differences). Engine, host and UI tests pass (engine 818,
host 270, UI 103).

Seen live (2026-12-08, the engine alone, Steam on, RON Revived 2026.12.01 and loader 1.2.0 installed):
- **Steam:** an agent battle with Steam on (signed in); the headless picture and the capture worked with Steam's
  overlay; `run.json` has `steam_signed_in: true`; the status says `steam: on (signed in)`.
- **Session folders:** one per start, each with `timeline.txt`, `installed.txt`, `recording\` and `summary.txt`,
  whose Incidents list names each folder, its kind, its count and the guess state.
- **`installed.txt`:** RON Revived listed as loaded with its version, the loader's version, the stock exe's hash,
  Steam signed in. This PC has no game mods, so the mod lines said none.
- **`match.txt`:** a Quick Battle's setup (map, size, rules, every option) and both seats (the agent, a computer
  player and its difficulty). At a crash in the menus: `match details not read: no match is playing`.
- **Severe mark** (the window's `/api/mark` with `severe`): an incident with `shot.png`, 20 frames before,
  `match.txt`, `installed.txt`, `match-log.txt`, `dump.txt` (46 threads) and a 1.0 MB `game.dmp`. The agent got
  `SEVERE PROBLEM #1` with the folder. The message-log line showed with no box, but the game drops the square
  brackets: it reads `Debugger severe problem saved (mark)`.
- **Freeze** (the game thread suspended from outside for 7 s): an incident after 5 s, 17 frames before, no shot (as
  designed), a 1.0 MB dump, and `dump.txt` names the game thread's frames from `rise_z.map` (in `Scene::render`);
  the timeline's hitch line said 7008 ms.
- **Crash** (RON Revived's `crash_test=1`, at PLAY): `crash-filter` arrived; the incident has a 1.2 MB `game.dmp`,
  `dump.txt`'s Exception (a write at `0x10` in `RON Revived+0x1B4EC [plugin]`) and `revived-crash\` with RON
  Revived's report and `.dmp`; the `detached` counted into the same incident (`seen 2 times`); the thread was
  released and the game closed by itself.
- **`game.dmp` in cdbX64** (`cdbX64.exe -z game.dmp`, then `.effmach x86`): it opens and switches to the x86 view.

Not yet seen live:
- **A level-2 or level-3 report** could not be forced: `call` and `console` run game code inside the engine's own
  hook, and Frida fires no hook for a call made in a hook callback or from Frida's own thread (a second Frida
  session's call raised no report, and `Error::report` faulted off the game thread; Frida caught it). Still to see
  on a real report: `dump.txt` starting with "Stack at the report" (ACCURATE in the hook), a repeat making no second
  incident, and the backtrace's cost. You play's open item stands: a forced level-2 report once closed the
  fullscreen game.
- **Message-log lines for errors:** a level-1 report, a script error and a plugin error each showing a line;
  `game lines: N posted`; an ERROR in a loop giving one line per 30 s with the count; Show errors in the game off
  giving none; the lines never reaching the agent as `GAME NOTICE`.
- **`installed.txt` with mods:** a local and a Workshop mod listed; whether Workshop items arrive too late for the
  session's copy.
- **Steam not running:** `SteamAPI_Init` returning 0 and `steam_signed_in: false`.
- **Agent games recorded:** the CPU cost of the ring's 4 a second JPEGs when no viewer stream is open.
- **`match.txt`** of a CtW battle and an online match (online it makes no income call).
- **`.sympath <game>\sbl`** in WinDbg naming the frames from `rise.pdb`, the same as `dump.txt`; how long a crash
  holds the game (under 1 s).
- **Message boxes:** none showing during a visible match; at the menus of a visible You game a box showing (the
  original called through `NativeFunction`) and the timeline saying `(shown)`.
- **The app's severe mark:** both hot keys registering (`0x5250`, `0x5253`), `Ctrl+Shift+F10` in a You game, the
  sound, the button on the You card and in the debug status, Open folder and Open session folder.
- **The agent's guess:** the agent waking on `SEVERE PROBLEM`, reading `rules/incident.md`, writing `guess.md`
  without a permission prompt (the `Write` glob against the real `%LOCALAPPDATA%` path), and `incident.txt` then
  saying `written (guess.md)`; past the cap no message and `no agent guess (limit)`.
- **Online, against a second machine** (not soloable): the debug status showing Multiplayer debug and the counts
  tracking; the timeline's mode lines each way; every player's commands logged, and their cost in a 4 to 8 player
  game; `waiting for another player` when the other player stalls over 1 s, and no freeze incident; a
  `[Debugger]` line only on this machine; no desync.

Known limits:
- A stack overflow or a fail-fast crash (`__fastfail`, CFG, `/GS`) never reaches `UnhandledExceptionFilter`: the
  crash incident comes from the game's end, without a dump.
- `game.dmp` is written by a 64-bit writer: WinDbg needs `.effmach x86` and `.cxr`, not `.ecxr`, for the x86
  stack. A 32-bit helper would give a native dump but means one more binary.
- For a level-2/3 report the box is answered at once; the shot and the dump come a moment later, so after a FATAL
  the game survives the shot may show the state after the answer (the report's stack is taken in the hook).
- Past the cap (20 incidents, 500 MB of dumps, under 2 GB free) a new problem's folder holds `incident.txt` only;
  past 20 incidents the agent is not messaged.
- While `process_turn` waits for another player, `Game::loop` is not re-entered, so `[Debugger]` lines wait; a
  line older than 10 s is dropped.
- Steam sign-in is often not known yet when the session's `installed.txt` is written.
- A new match whose frame counter starts below the last match's only delays freeze detection until the old
  number is passed.
- A player's colour in `match.txt` is the leader index + 1 (the game's list names colours only by number).
- Level-1 warnings that flood even with the throttle would need a per-minute digest line (not built).
- Agent games with Steam on show on the person's Steam profile as playing; Start with Steam is the way out.
- The status row's kind pill is cut to 34 characters (full text in its tooltip) to keep the toolbar's height.
- The UI check's "ready: the Claude Code banner" timed out once and did not repeat.

## You play (0.4.0, 2026-12-07, `docs/you-play.md`)

- **Next step (user's choice, 2026-12-07):** replay in the debugger: open a run's `recording\*.rcx` and
  step through it beside its timeline.
- **Conquer the World with You:** the hand-over at the campaign screen was not confirmed live. In the one
  run, the game's window was behind another window for the whole 60 s wait (an inactive game neither
  pumps nor draws), and the person's own settings play the intro movies; once in front, the game showed
  the person's saved Alexander campaign. Decide whether the wait should count only while the window is
  active, and check what the game opens when the profile has a campaign in progress.
- **Error reports at level 2 or 3** were not seen in a real game. A forced level-2 `Error::report` through
  `call` closed the fullscreen game about half a second after its box appeared, with no crash report;
  cause not found. Level-1 reports from the game were logged as warnings.
- Not seen live: Start the Game (Main Menu) for either player; a multiplayer match in a You run; the
  game-window rule against false freezes (added after a CtW battle logged one); the Play and Matrix Vision
  switches disabled during a You game (UI tests only).
- The agent's rule for reading run folders covers the default home only, not a `--home` run.
- At 3840x2160 a trigger writes about 11 MB (20 ring frames of ~560 KB plus the shot), so the 500 MB cap
  is reached after about 45 triggers.

## Notices and chat (2026-12-02, `docs/notices-and-chat.md`)

Seen live (a headless single-player battle): the log, red warnings and their folding (POPULATION LIMIT REACHED,
the 30 s "You are at your population limit!" reminder, "Citizen created." x4), the `train` reply's cap line, and
`chat` on Wire to everyone and to allies (the lines show in the game's log, accented letters included; no echo to
the agent). Not yet seen live:
- **Other players' chat arriving** (`Leader::receive_chat` for your leader; a computer player's taunts may come the
  same way) and its `to you` / `to N players` audience: needs a second human or an online match.
- **The setup room**: its lines (`SetupWin::add_chat`, the sender's name by `NetPlayer::get_name`), its system
  lines as notices, and `chat` there by typing (is the room's chat line focused for `type`? Does the room echo your
  own line, which is dropped for 15 s by its text?).
- **`chat` on Play-by-LMH** (the CHAT_ALL / CHAT_ALLIES / CHAT_ENEMIES hotkey, `type`, Enter): unit-tested only;
  the Play switch is the person's to flip.
- **Centre notices** (`IFaceMainBase::do_notice`) and scenario / instruction lines: hooked, not yet seen.
- Lines the agent's own jobs cause on the pump thread (an order's immediate refusal) are not seen by the hooks; the
  order replies carry those.

## Buttons, cities and the wishlist (0.3.0, 2026-12-03, `docs/buttons.md`)

Seen live (headless single player, Greeks): `options` on a City, Library, Barracks, Market, Castle, Citizens (main and
build pages), a Scout and a General; the person's panel unchanged after each; `order use` training, research, a line
upgrade (Elite Pikemen), Market sell and buy (one lot of 100), the endless queue on (with a unit queued), the City
Center's idle-Citizen button, a General's Create Decoys (a cast order taken); `sites` and `order build --city`; `cities`;
`units --idle`, working counts, `group` and `@NAME`; income per minute against the resource panel; `wait seconds`.
Not yet seen live:
- **An ability that aims** (a unit or a tile): sent with `target` or x, y as `Options::target_spell` passes them, after
  `GroupOut::validate_spell` on the group as the click does; only no-target casts were seen (Create Decoys left a cast
  order; Forced March acted at once and left none, so its reply says to check the notices).
- **Market `_500` and `_ALL`**: their flags (1, 2) come from the code order in `Options::exec`; the panel shows only
  the plain buttons, so `use` presses those.
- **`options` on a mixed or large unit group** (Generals first, `Options::purge`), and on another player's object (it
  is refused before any read).
- **`events` merging in a real fight**: unit-tested only.
- **`cities` with several cities** and a city with no room for a building.
- **`order use` online**: the commands are the same player commands as `order`; not run in a multiplayer match.

Known gaps:
- **Buttons with no Wire press yet**: disband, rename city, alarm, auto explore, transport, assimilate and the other
  codes `options` lists as "not by wire yet". On Hybrid the agent clicks them by hand; on Wire it cannot.
- **`cities` counts a building under construction as present**, and many-per-city buildings show as missing until the
  first one.
- **`step` over 900 frames** hits its 60 s wall-clock limit (older than this work); `wait seconds` slices its wait.
- Fixed 2026-12-09: `ronplay.md` is merged at each start, so an existing workspace gets the template's new lines and keeps its own (design section 8).

Deferred minors from the 0.3.0 review:
- `options`' `restored` flag compares the bytes it has just written, so it cannot catch a field outside the saved
  ranges; and only `options` reports it (`can`, `use`, `cities` ignore it).
- `queue_fail` (the global `can_queue` writes) is read but not put back by the options job.
- More than 64 units in `options` or `use` are cut to 64 without a word.
- `@NAME` is not expanded on `army`'s script path (`explore`, `who`): a raw error; `--type`/`--idle` are ignored there.
- A merged hit line takes its `[engine]` mark from its first hit only.
- `cities` and `sites` run long placement loops on the game thread (a full radius per type with no room); online that
  holds every player's frame for that time.
- `sites`' type is the bare building name; the MCP text's "as options page build names it" reads like "build Granary".
- `units --idle` ignores `who` and `enemies` without saying so.

## Wire play and Sight (0.2.0)

Not yet seen live:
- **The acceptance match was not played to a win.** Run 2026-12-02-012 played 33 game minutes on Wire with Sight In sight (Matrix Vision off today) by orders and events alone, but the match did not end: its Custom rules had no time-limit victory, and the scripted decision loop stayed in the Ancient Age.
- **City captured or lost events** (`Cities::capture_city`, its argument order from its messages only). They also carry no tile or name yet (the `Cities` list layout was not read).
- **Resources at the cap** (the leader block's `^ 0x8932` flag decoding). Resources low was seen.
- **The research/grant split.** `Leader::gain_tech` is "research done" only when called from `Build::finished` or `Build::queue_up` (`events.RESEARCH_SITES`, return addresses from the disassembly); everything else is "techs granted". Static only. The addresses are the stock exe's: a patched exe (CBP) may differ.
- **An attack order on an enemy at war** (command 0x04), and **repair** (sent as swarm-around with order 13, as the interface does). Attack on a player at peace is refused, as the interface refuses it.
- **`can`'s cost per call:** about 600 `can_make` calls per building in one job on the game thread, unmeasured. There is no cap on the ids per call.
- **Orders arriving on another machine** online, with no desync: needs a second player.
- **An enemy at the edge of sight** walking in and out of `seen` with Matrix Vision off, compared with the picture.

Fixed from the logs of match 2026-12-02-003 (not yet seen live): the city-limit check, the cost and stock on
a "too few resources" refusal, the population line in `state`, dead ids left out of an order, the before/after
read of what units took, the squad note, `army explore` no longer moving the camera, a game closed under a
call answered in one line, and the person's `learn` / `correction` messages kept in `ronplay.md`.

Known gaps and bugs:
- **Garrison into a building that holds no such units** (citizens into a University or Temple) is sent and
  dropped by the game; no pre-check reads the building's garrison room or the units it takes.
- **Explore is a script order** (`unit_explore_order`, the run marked altered); the Scout's own auto-explore
  (`Options::do_auto_explore`) has no player-command path here yet.
- **Attacker attribution.** Two early hits reported own units as the attacker of an own citizen and an own farm (run 2026-12-02-012, 6:03); later lines named real attackers. Check `take_damage`'s attacker arguments (stack args 7 and 8, the attacker's id and player).
- **`count`, `trace` and `hooks` hidden-call totals reveal other players' activity with Matrix Vision off.** The spec's table allows these ops with it off, but their totals (and `trace`'s "calls seen" and hidden-call count) count every player's calls, against its anti-goal of knowing nothing the player could not. Decide: hide the totals, or accept them.
- **Fogged enemy buildings are hidden with Matrix Vision off.** The game draws a building seen once in its last known state; with Matrix Vision off the agent sees another player's building only while it is in sight now (`is_now_seen`), so the agent forgets what it scouted. Stricter than the game, never looser. A per-run "last seen" memory would fix it without a leak.
- Fixed 2026-12-09: **`ronplay.md` was seeded, not owned**, so an existing workspace never got the new `## wire` section. It is merged now (design section 8).
- **No `rvdbg quick` CLI command**: Random Quick Match is reachable from MCP (`quick_match`) and the window only.
- With Matrix Vision off, explored ground that is not in sight now still shows the land class (Forest included, from the block flag) and the territory owner as they are now, and a shown city its current owner, name and radius; `tile --build`'s verdict can name a building the player does not see. Whether the game keeps these from the player is not checked.
- With Matrix Vision off, `trace` lines of your own objects' calls keep integer arguments, such as `take_damage`'s attacker id (possibly unseen); `watch --rw` names the AI's readers; `get` on your own record prints its `@0x` address. CtW rivals' tribute and strength are hidden by our call.
- **Re-probe: `damage_object` made no events in one live test though it calls `take_damage`** (`ScenarioFuncSet::damage_object` calls vtable +0x16C at `0x009F5C94`, `Object::take_damage` in all 13 vtables; the live "0 calls" was run 2026-12-02-009).
- With the unit-ceiling plugin (ids past 32767, or past 2000 units) the events' fixed per-player arrays and the units/buildings split by id are wrong, as in `units.py`.

Deferred minors (from the reviews):
- `rules._ROWS` has an `explore` row that names no op (explore is an `army` argument; `mode_rule` handles it).
- `mode_of` asks the game's status once per agent request, in every mode.
- `window` is in the Always row, so on LMH the agent may bring the game window forward or minimise it.
- After a single-player start reaches a multiplayer match, the window shows Matrix Vision on until the agent's next request moves it to off.
- `op_start` sets `online` before it validates the Agent options.
- The toolbar's Random Quick Match label can stay on a later Quick Battle started from the game's menus.
- `orders`: `order_type_index` duplicates a name resolver; `gather_max` is read as a signed byte; `orderSizeVerdict` can be ambiguous online when 2n is near the command length; `--ids` before `x y` needs `--`; `takes()` swallows read errors; the outcome check matches the substring ": nothing"; an unreadable `is_enemy` reads "not at war".
- Granted techs coalesce into one line only when their entries are adjacent in the ring.
- `can`: the "already researched" reason can come before a more useful one.
- UI: no test for the switch's arming running out, and the Random Quick Match check does not see the agent start (`/host/agent/start`). Below about 1090 px the toolbar's tools wrap to a second line.
- Agent pack: `agent/CLAUDE.md` lost its short CLI-form note (size); `mcp_tools._raw()` wording and some long lines; `look`'s description could name `events` and `seen` and say Wire looks only to check.

## Host (`src/`)
- **Workspace in a chosen folder as it is.** Picking Documents, Desktop or an existing project writes the template straight into it and makes the whole folder the agent's working folder. Write into `<dir>\RoN-RV-Debugger` when the folder is not empty and has no `.rvdbg\written.json`.
- **Logoff or shutdown with a game running** leaves the game's settings files changed until the next program start (no `WM_ENDSESSION` handling). Run the shutdown order on `WM_ENDSESSION`.
- **Closing can take up to about 33 s with no sign**, and a relaunch meanwhile does nothing. Show that it is closing.
- **A file a newer template no longer owns** stays in the workspace (a dropped skill stays active). Remove it when its hash still matches `written.json`, else rename it `.old`.
- **`setup_check.py` and `claude --version` run outside the job object**: closing during the warm-up leaves Python building caches for up to 10 minutes.
- **An unpacked runtime is trusted forever**: one damaged by antivirus is never repaired.
- **No Content-Security-Policy** on the page (rondbg's viewer had one).
- **`--browser` mode**: the cookie reaches every 127.0.0.1 port in the person's browser.
- **`PUT /host/settings`** changes `gameDir` and `workspaceDir` without the checks setup runs.
- **Settings are saved without a flush.**

## Engine and agent pack (`devtools/rondbg/`, `agent/`)
- **ctw, battle and restart stop the running game before the coexistence refusal**, so the person loses the match and nothing starts. Run the check before the stop.
- **Coexistence is one-way**: rondbg cannot see this program. A developer who starts a rondbg game while one runs here gets the test settings saved as the "originals".
- ~~**The `agent-event` hook exits 1 while the engine is down**, which shows as a hook error in the pane on every notification.~~ Fixed in 0.7.21: it exits 0 and prints nothing.
- **`RVDBG_ATLAS=bundled` can never work** (no bundled index ships).
- **`GetForegroundWindow` answers with the game's window for every caller** in a headless game, not only RON Revived.
- **The PLAY module check is not a guarantee** with RON Revived's `[debug] remote_control=1`.
- **The old `winmm.dll` RON Revived shows "Version ?"** in the window.
- **`tools/payload.py` copies the working tree**, not `git ls-files`.
- **`NOTICE.md` covers Frida only through its wheel's `COPYING`.**
- **The README's uninstall** leaves Claude Code's own traces of the workspace (its project entry and history).
- **A crash during the game's own shut-down leaves no thread list or dump**: by then the agent's script is gone ("script has been destroyed", WinError 299 on the process), so the incident has the exception line only (run 2026-12-09-007, the `d3d11.dll` unload the capture DLL now prevents).
- `devtools/rondbg/README.md` still describes the `config.json` game lookup (nothing writes it; the host always passes `RON_DIR`).

## UI (`ui/`)
- **Links in the terminal do nothing** in the window, after a dialog.
- **Settings Save writes back stale folder values.**
- **Minimising stops the game sound.**
- **Under 900 px with theater remembered**, the chip and banner show over the picture while the panel is also open.
- **`battle-options` is requested once a second** until it succeeds.
- **Prefs are saved 300 ms after a change**: closing inside that time loses the change.
- **Browser mode: a restarted host leaves the tab dead** (the per-start cookie changes).
- **Running setup again can end a running game** without a word.
- **The UI is dark-only** (rondbg followed the system light or dark).

## Not yet seen live
- The WebView2 window with a real game and the Claude Code panel (the window's start was checked with `--verify-host`; everything else ran in `--browser` mode). The panel under the game, its tabs, Ctrl+` and the Guide (2026-12-01) were checked on the built exe's page in headless Edge.
- Ctrl+` in the WebView2 window itself: headless Edge hands it to the page, but WebView2's own accelerator-key handling was not seen.
- The native folder dialog (Browse).
- Claude Code being closed by the pseudoconsole after the program crashes.
- Ending an orphaned game at engine start, after an engine crash.
- RON Revived's PLAY for the old `winmm.dll` build.
