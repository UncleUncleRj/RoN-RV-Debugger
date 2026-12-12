# Upstream: rondbg

**Since 2026-12-09 this folder is both** (owner): the engine moved from `engine/` into `devtools/rondbg/`
and replaced the frozen rondbg 2.5.0 that had been moved here unchanged from the RoN workspace's root
repository the same day. rondbg is developed again, as the engine: one module, run by the app in app mode
and by Claude Code on its own (`docs/developers.md`, "The engine and rondbg"). What rondbg 2.5.0 had that
the engine had dropped came back: its viewer page (`viewer/`, served when standalone, on the viewer core
`ui/js/viewer-core/` it shares with the window) and run folders in the RoN workspace. Its testers' zip
(`package.py`) did not: the app's installer replaced it. Old rondbg's
history before the move is in the root repository; git follows the 42 files the two shared.

Everything below is the history of the copy: `engine/` in it is this folder before 2026-12-09.

`engine/` is rondbg, the debugger in the RoN workspace's `devtools/rondbg`, copied here and converted
into RoN-RV-Debugger's engine. rondbg itself was never changed for this program.

**The engine now goes its own way** (owner, 2026-12-02). rondbg is no longer developed, and nothing is
ported in either direction: no rondbg commits come here, and the engine's changes (Wire play and Sight,
`docs/wire-play.md`) do not go back. Change `engine/` directly. This file keeps the copy's history and
records what differs from rondbg; the port steps at the end were used until then and are kept only as
history.

| | |
|---|---|
| Upstream | the RoN workspace's root repository, folder `devtools/rondbg` (no longer developed) |
| Base | `3308b26` (rondbg 2.5.0 plus the numbered Talk messages and `reply --to`) |
| Synced to | `3308b26`, final: no more ports |
| Files copied | 50 of the 56 tracked files, plus `vendor/pdb_types.py` (below) |
| Tests | 195 at the copy; 225 with app mode (30 more: 20 in `tests/test_appmode.py`, 4 in `test_talk.py`, 6 in `test_viewer.py`); 461 with Wire play and Sight (0.2.0), all passing |

`<RoN>` below is the RoN workspace folder, the checkout of that root repository.

## What was copied

The tracked files are listed by `git -C <RoN> ls-tree -r --name-only 3308b26 devtools/rondbg` (56 files).
Each copied file is its blob at `3308b26`, byte for byte (`git -C <RoN> show 3308b26:devtools/rondbg/<file>`),
converted to CRLF.

```text
devtools/rondbg/.gitignore
devtools/rondbg/README.md
devtools/rondbg/actions.py
devtools/rondbg/agent.js
devtools/rondbg/atlas.py
devtools/rondbg/battle.py
devtools/rondbg/capture/.gitignore
devtools/rondbg/capture/build.ps1
devtools/rondbg/capture/rondbg_cap.c
devtools/rondbg/common.py
devtools/rondbg/ctw.py
devtools/rondbg/daemon.py
devtools/rondbg/framebuf.py
devtools/rondbg/game.py
devtools/rondbg/make_ronkeys.py
devtools/rondbg/mcp_server.py
devtools/rondbg/mcp_tools.py
devtools/rondbg/package.py
devtools/rondbg/package/README.txt
devtools/rondbg/paths.py
devtools/rondbg/pdbtypes.py
devtools/rondbg/play.py
devtools/rondbg/rondbg.py
devtools/rondbg/ronkeys.md
devtools/rondbg/ronplay.md
devtools/rondbg/rules.py
devtools/rondbg/settings.py
devtools/rondbg/symbols.py
devtools/rondbg/talk.py
devtools/rondbg/tests/test_atlas.py
devtools/rondbg/tests/test_battle.py
devtools/rondbg/tests/test_d3dgl.py
devtools/rondbg/tests/test_daemon.py
devtools/rondbg/tests/test_exe.py
devtools/rondbg/tests/test_framebuf.py
devtools/rondbg/tests/test_headless.py
devtools/rondbg/tests/test_mcp.py
devtools/rondbg/tests/test_paths.py
devtools/rondbg/tests/test_pdbtypes.py
devtools/rondbg/tests/test_players.py
devtools/rondbg/tests/test_settings.py
devtools/rondbg/tests/test_symbols.py
devtools/rondbg/tests/test_talk.py
devtools/rondbg/tests/test_units.py
devtools/rondbg/tests/test_viewer.py
devtools/rondbg/tests/test_vinput.py
devtools/rondbg/tests/test_windows.py
devtools/rondbg/units.py
devtools/rondbg/viewer.py
devtools/rondbg/viewer/demo.html
devtools/rondbg/viewer/index.html
devtools/rondbg/viewer/view.css
devtools/rondbg/viewer/view.js
devtools/rondbg/vinput.py
devtools/rondbg/windows.py
devtools/rondbg/winproc.py
```

Left out (6 files):
- `package.py` and `package/README.txt`: rondbg's testers' zip. This program has its own build.
- `viewer/index.html`, `viewer/view.js`, `viewer/view.css` and `viewer/demo.html`: rondbg's browser page.
  The RoN-RV-Debugger window has its own page (`ui/`). Standalone rondbg serves its page again (see the top of
  this file): today `viewer/` holds the page's modules (`viewer/*.js`, the demo's `demo-fakes.js` and
  `demo-open.js`), on the viewer core `ui/js/viewer-core/` that the window shares.

`README.md`, `ronplay.md` and `ronkeys.md` were upstream's documents, kept unchanged so that ports stayed
simple. The README describes rondbg as a tool of the RoN workspace, including the parts left out here;
since the engine went its own way it also describes this engine's own tools (Wire play and Sight).
`ronplay.md` and `ronkeys.md` here are still upstream's; the agent's workspace has its own
`agent/ronplay.md`.

## Changes from upstream

- `viewer.py`: in app mode the standalone page's addresses (`/`, `/index.html`, `/view.js`, `/view.css`, `/demo`,
  the page's modules such as `/markup.js` and `/demo-fakes.js`, the stylesheet parts `/css/<part>.css` (`OLD_PAGE`),
  and `/viewer-core/<name>.js`) answer 404 with `{"error": "the RoN-RV-Debugger window serves the page"}`.
- `tests/test_viewer.py`: the tests that read the page's files are gone (`PageUrlTest`, and the page half
  of `test_page_and_refusals`, which is now `test_refusals`). `test_old_page_routes_answer_404` checks
  the 404.
- App mode: `appmode.py`, which has no upstream counterpart, and the lines marked `# app mode`. Below.
- Battle teams (RoN-RV-Debugger only, not in rondbg): `PLAYERn_TEAM` overrides (`battle.py` `team_style`,
  `team_overrides`, `team_pins`; `daemon.op_start`, `_match_recipe`, `_fingerprint`), `game.py` `start(teams=)`,
  the "Battle teams" section and the `teams` export in `agent.js`, and `tests/test_teams.py` (12 tests). A
  port of upstream's `battle.py`, `daemon.py` or `agent.js` keeps them.
- The tile query, which has no upstream counterpart: `tiles.py`, `tests/test_tiles.py` (16 tests),
  `PlayOps.build_type_index` and `PlayOps.op_tile` in `play.py`, the `tile` entries in `rondbg.py` and
  `mcp_tools.py`, and in `agent.js` the `tile` branch of `runJob` and the section at the end of the file
  (README.md, Tile query). An upstream change near those places keeps them.
- The toolbar's kind of game and which game (RoN-RV-Debugger only): `gamekind.py`, `mods.py`,
  `tests/test_gamekind.py` (14 tests), `game_type` in `common.AGENT_SYMBOLS`, the `options` offset and
  `Game.mod_paths` in `game.py`, `gameType`/`opts` in `agent.js` `status` and its `modpaths` export, and
  `kind`/`mods` in `viewer.py` `snapshot`. A port of upstream's `status` or `snapshot` keeps them.
- Wire play and Sight (0.2.0, after which the engine went its own way; `docs/wire-play.md`): the
  switches as a table (`rules.MODE_TABLE`, replacing `rules.LMH_OPS`), `orders.py`, `sight.py`,
  `sightlimits.py`, `sightlimits_data.py` and `make_sightlimits_data.py`, `events.py`, the Agent options
  and Random Quick Match in `battle.py`, the `order`, `sees` and `can` jobs and the Events section in
  `agent.js`, and `army` on player commands. rondbg has none of these.

### App mode

`appmode.py` holds the program's folders, names and version. It reads the host's environment
(`RVDBG_APP`, `RVDBG_STATE`, `RVDBG_VERSION`, `RVDBG_USER_SHOTS`) and imports nothing from the engine.

- **One state folder.** Everything the engine writes goes under `<state>`: `RVDBG_STATE`, required in
  app mode, else `%LOCALAPPDATA%\RoN-RV-Debugger\state`. Nothing goes to `%TEMP%\rondbg` or
  `%LOCALAPPDATA%\rondbg`.
  - `common.TMP` is `<state>`: the port file, `daemon.log`, `viewer.json`, the restore marker, `backup\`
    and the `look` pictures are there.
  - `common.CACHE_DIR` is `<state>\cache`: the symbol, type, hash and Atlas caches.
  - Runs go to `<state>\runs`, and `config.json` is read from `<state>`.
  - The port file is `<state>\port.json`: `port`, `http_port`, `pid`, `version` and `token`, written whole.
- **No walks up the folder tree.** `common.project_root()`, `common.in_project()` and
  `atlas.atlas_pages_dir()` are gone, so a copy inside the RoN workspace never writes into its `decomp`
  runs or reads its Atlas checkout.
  - The Atlas comes from the public site, else the bundled index.
  - `vendor/pdb_types.py` is the RoN root repository's `decomp/ron-ee-6674863f/scripts/pdb_types.py` at
    `3308b26`, byte for byte, converted to CRLF. Upstream found it by the walk.
- **Names.** What the engine shows says `rvdbg`: the messages, the CLI's `prog`, the MCP server's name,
  instructions and log prefix, the Atlas User-Agent `rvdbg/<version>`, the viewer's `Server` header and
  the mutex `Local\rvdbg-daemon`. Internal names keep `rondbg`: the module files (`rondbg.py`),
  `capture/rondbg_cap.dll`, and the shared memory `Local\rondbg-frame-<pid>` and
  `Local\rondbg-audio-<pid>` (fixed in `capture/rondbg_cap.c`). `test_no_rondbg_strings_left` fails on
  any other string literal that says `rondbg`.
- **Environment.** `RONDBG_ATLAS` is now `RVDBG_ATLAS`, and `RONDBG_USER_SHOTS` is `RVDBG_USER_SHOTS`
  (default `<Pictures>\RoN-RV-Debugger`). `RONDBG_RUNS` is gone.
- **Frida's temporary files.** At start the daemon points `TEMP` and `TMP` at `<state>\tmp` and deletes
  its subfolders older than an hour (`appmode.use_state_tmp`). A folder with an open file is kept whole.
- **Tests.** `tests/_test_state.py` gives each test run its own temporary state and Pictures folders.
  Every test module imports it on the line after its `sys.path.insert` (marked `# app mode`), before any
  engine module. Changed upstream tests: the MCP server name in `test_mcp.py`, `RVDBG_USER_SHOTS` in
  `test_talk.py` and `RVDBG_ATLAS` in `test_atlas.py`.

### Lifetime, clients and the talk fixes

The RoN-RV-Debugger host owns the engine: it starts it, hands it its ports and a secret, and stops it.

- **The TCP token.** Each daemon start makes one (`Daemon.token`, 32 hex characters) and writes it to the
  port file. In app mode the TCP handler answers a request without it `{"id": n, "ok": false, "error":
  "bad token"}`. The viewer's routes call `Daemon.handle` directly and need none. Outside app mode no token
  is checked.
- **The HTTP server.** `viewer.from_env` sets it up: the port is `RVDBG_HTTP_PORT` (0 picks a free one,
  and the port file says which), else 5185 and the next free ones. In app mode `guard` also wants the host's
  `RVDBG_HTTP_SECRET` as the header `X-Rvdbg-Secret`, and an empty secret refuses every request. With the
  secret, the Origin and Sec-Fetch-Site checks are skipped and the Host need only be `127.0.0.1` or
  `localhost` at any port: the host's proxy passes the page's own headers on.
- **No idle exit** in app mode (`Daemon.should_idle_exit`).
- **Clients never start an engine** in app mode. `rondbg.request` (the CLI) and the MCP server answer
  `rondbg.NOT_RUNNING` when there is no port file, nothing answers at its port, or the engine drops the
  connection. Both print that sentence as it is, without `error: `.
- **The settings of a killed program.** In app mode `Daemon.__init__` first restores what a restore marker
  lists (`_recover_settings`, through `Backup.recover`). The marker in `<state>` is always this program's,
  so when its pid is still a running `riseofnations.exe` (a game an engine crash left hidden), the start
  ends that game first; a reused pid is never touched. A game it cannot end keeps the marker, and a
  failure is logged (`daemon.log`) without stopping the start.
- **UTF-8 on every stream.** The CLI and the MCP server read and write stdin, stdout and stderr in UTF-8
  with `errors='replace'` (`rondbg.utf8_stdio`), whatever the console: through a pipe Python would use
  the ANSI code page and lose the person's non-ASCII text.
- **`view`** in app mode answers `The RoN-RV-Debugger window shows the game (N viewer connection(s)).` and
  opens nothing. The MCP tool's description says so.
- **`agent_event`.** Claude Code's Notification hook runs `rvdbg agent-event --stdin`, which reads the hook's
  JSON (`notification_type`, else `hook_event_name`, and `message`); `--kind K --message M` does the same
  by hand. The op pushes the hub event `{"type": "agent", "kind", "message", "t"}`, and `/events` passes it
  on. Its source `hook` is not an agent source, so it takes none of the user's messages, and Play-by-LMH
  does not limit it.
- **The talk fixes** (in both modes).
  - A typed message keeps its line breaks (`talk.clean_text`: CRLF and CR become LF; at most 2000
    characters).
  - Each message has a state (`talk.message_state`, `Inbox.states`): `unread`, `read` or `answered` for
    a typed one, and `no-answer-needed` for a button's.
  - `/events` sends `talk-state` after its replay, so answered marks survive a reconnect.
  - `Hub.subscribe` returns `(queue, backlog)`, and its caller sends the backlog. An upstream change that
    calls it must take the pair.
  - The `agent` and `talk-state` events go out with their `type`, as the window's contract states them;
    the upstream events go out without it, as before.

## Tests

`cd engine; python -P -E -m unittest discover -s tests`. At the copy there were 195: upstream's 195, minus
`PageUrlTest` (it read `viewer/view.js`), plus `test_old_page_routes_answer_404`. App mode adds 30: 20 in
`tests/test_appmode.py`, 4 in `tests/test_talk.py` (`TalkFixesTest`) and 6 in `tests/test_viewer.py`
(`test_guard_secret`, `test_secret_only_in_app_mode`, `AppModeHttpTest` and `EngineEventsTest`).

One module: `python -P -E -m unittest discover -s tests -p test_appmode.py -v`. The dotted form
(`-m unittest tests.test_appmode`) cannot work here, because `-P` keeps the current folder off `sys.path`.

## Porting upstream fixes (history)

No longer done: rondbg is not developed any more (top of this file). The steps below were run
from this repository's root; `<tmp>` is an absolute path to a folder outside both repositories.

1. List the upstream commits that are not ported yet, oldest first:
   `git -C <RoN> log --oneline --reverse 3308b26..main -- devtools/rondbg`.
   After the first port, start from the "Synced to" commit instead of `3308b26`.
2. Apply each commit's diff with the paths mapped from `devtools/rondbg/` to `engine/`, without the
   files that were left out:
   ```text
   git -C <RoN> diff <sha>^ <sha> --output=<tmp>\<sha>.diff -- devtools/rondbg ":(exclude)devtools/rondbg/package.py" ":(exclude)devtools/rondbg/package" ":(exclude)devtools/rondbg/viewer"
   git apply -p3 --directory=engine <tmp>\<sha>.diff
   ```
   - `-p3` strips `a/devtools/rondbg/`, and `--directory=engine` puts `engine/` in its place.
   - If `git apply` refuses the patch, run it again with `--reject`. It applies the hunks that fit and
     writes the others to `*.rej` files. Apply those by hand, then delete the `.rej` files.
   - A commit that changed only left-out files gives an empty diff: skip it. If such a change to the old
     page should reach the window too, make it in `ui/` by hand.
3. Keep the app-mode lines: `appmode.py` and every line marked `# app mode`. Where an upstream hunk
   touches one of them, apply what the hunk means and keep our line.
   - A new upstream test module gets the `import _test_state` line after its `sys.path.insert`.
   - A new message that says `rondbg` says `rvdbg` here. `test_no_rondbg_strings_left` names each one.
   - New paths go under `<state>` (`appmode.state_path`), never `%TEMP%` or a walk up the folder tree.
4. Port `pdb_types.py` too. `git -C <RoN> log --oneline 3308b26..main -- decomp/ron-ee-6674863f/scripts/pdb_types.py`
   lists its changes. Copy the newest version to `vendor/pdb_types.py` byte for byte, then convert it to CRLF.
5. Run the tests (above). All must pass.
6. Update "Synced to" (and "Tests") in the table at the top, and commit.
