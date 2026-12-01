# Upstream: rondbg

`engine/` is rondbg, the debugger in the RoN workspace's `devtools/rondbg`, copied here and converted
into RoN-RV-Debugger's engine. rondbg itself is never changed for this program. Its later fixes are
ported here one upstream commit at a time (below).

| | |
|---|---|
| Upstream | the RoN workspace's root repository, folder `devtools/rondbg` |
| Base | `3308b26` (rondbg 2.5.0 plus the numbered Talk messages and `reply --to`) |
| Synced to | `3308b26` |
| Files copied | 50 of the 56 tracked files |
| Tests | 195, all passing (at the copy) |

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
  The RoN-RV-Debugger window has its own page (`ui/`).

`README.md`, `ronplay.md` and `ronkeys.md` are upstream's documents, kept unchanged so that ports stay
simple. The README describes rondbg as a tool of the RoN workspace, including the parts left out here.

## Changes from upstream

- `viewer.py`: the old page's addresses (`/`, `/index.html`, `/view.js`, `/view.css`, `/demo`) answer 404
  with `{"error": "the RoN-RV-Debugger window serves the page"}`.
- `tests/test_viewer.py`: the tests that read the page's files are gone (`PageUrlTest`, and the page half
  of `test_page_and_refusals`, which is now `test_refusals`). `test_old_page_routes_answer_404` checks
  the 404.
- App mode: `appmode.py`, which has no upstream counterpart, and the lines marked `# app mode`.

## Tests

`cd engine; python -P -E -m unittest discover -s tests`. At the copy there are 195: upstream's 195, minus
`PageUrlTest` (it read `viewer/view.js`), plus `test_old_page_routes_answer_404`.

## Porting upstream fixes

Run these from this repository's root. `<tmp>` is an absolute path to a folder outside both repositories.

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
4. Run the tests (above). All must pass.
5. Update "Synced to" (and "Tests") in the table at the top, and commit.
