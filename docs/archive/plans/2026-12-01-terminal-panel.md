# Terminal panel and region guide: implementation plan

> Archived 2026-12-09: built as the person's own Claude Code in a panel (2026-12-01). Its checkboxes were never ticked, so they do not show what was done.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude Code's terminal moves from the top of the right column into a VS Code-style panel under the
game viewer, the right column goes back to Talk to Agent and Agent actions, and every region of the window
says what it is for.

**Architecture:** UI only. The host, the engine and contracts C1-C8 do not change. `#agent-pane` becomes a
direct grid item of `.desk` (column 1, row 2) with two tabs: Claude Code (the existing xterm) and Game output
(the existing `#output` list, no longer a `<details>`). CSS places it per screen: setup (column 3), theater
(the old output area), narrow (in the page flow). A new `ui/js/guide.js` draws the legend overlay.

**Tech Stack:** plain ES modules, CSS, xterm.js (vendored); tests in headless Edge over CDP
(`tests/ui/ui-check.mjs` + `tests/ui/fake_backend.py`).

**Spec:** `docs/design.md` §6 (the window), as changed on 2026-12-01.

## Global Constraints

- Keep the element ids the code and tests use: `#agent-pane`, `#paneBody`, `#term`, `#agentLamp`,
  `#agentState`, `#paneToggle`, `#headStart`, `#headResume`, `#agentRestart`, `#agentStop`, `#output`, `#logs`,
  `#logCount`, `#popCount`, `#logEmpty`, `#talk`, `#feed`, `#splitter`.
- Prefs: `agentCollapsed` (kept), `panelHeight`, `panelTab` (`claude` | `output`), `sideWidth` (replaces
  `agentWidth`, which was sized for the terminal), `guideSeen`.
- Ctrl+` (`KeyboardEvent.code === 'Backquote'`) never reaches Claude Code.
- A running session is never fully hidden: collapsed shows the tab strip with the lamp and state.
- Work within the design system in `ui/styles.css` (walnut, leather, well, vellum, verdigris, honey, madder;
  Alegreya Sans, Alegreya, JetBrains Mono). No new colours.
- CRLF for every text file; frontend-design skill for the UI.

## Review Focus

1. A Claude Code wait while the Game output tab is active or the panel is collapsed or maximized: the panel
   must open on the Claude Code tab.
2. Window height of 800 px with the panel open: the picture keeps at least `PIC_MIN` (220 px) and the panel at
   least its minimum, whatever height the prefs hold.
3. Ctrl+` typed while xterm has the focus: it must toggle the panel and send nothing to the terminal.
4. Setup screen: the panel stands on the right at full height, with no tabs, sash or maximize.
5. Theater mode: the panel is visible beside Talk to Agent and the feed, and the page never scrolls sideways.

---

### Task 1: The panel

**Files:**
- Modify: `ui/index.html` (move `#agent-pane` after `.game`; tabs, sash, maximize; `#output` into the panel)
- Modify: `ui/styles.css` (desk grid rows, panel, tabs, sash, setup, theater, narrow)
- Modify: `ui/js/agent.js` (tabs, height, maximize, Ctrl+`, side width defaults)
- Modify: `ui/js/view.js` (the picture height no longer leaves room for the game output)
- Test: `tests/ui/ui-check.mjs`, `tests/ui/fake_backend.py`

**Interfaces:**
- Produces: `#agent-pane[data-tab="claude"|"output"]`, `#agent-pane[data-collapsed]`,
  `.desk[data-panel-max]`, `--panel-h` on `.desk`; tab buttons `#tabClaude`, `#tabOutput`; `#paneMax`;
  `#paneSash` (role separator, horizontal).

- [ ] **Step 1: Region and behaviour checks (failing).** In `ui-check.mjs`: in `ready`/`playing`, a geometry
  check that `#agent-pane` lies below `#players` and left of `#talk`, and that `#talk` starts at the desk's top.
  Behaviour checks in `ready`: Ctrl+` with the terminal focused collapses the panel; Ctrl+` again opens it with
  the focus in `#term`; the terminal's echo shows no backquote; `#tabOutput` shows `#logs` and hides `#term`;
  `#paneMax` hides `#picture` and restores it; ArrowUp on `#paneSash` grows the panel and PUTs `panelHeight`.
  In `agent-waiting` (prefs `panelTab: output`, collapsed): the wait opens the panel on the Claude Code tab.
  `theater`: `#agent-pane` visible.
- [ ] **Step 2: Run** `node tests/ui/ui-check.mjs http://127.0.0.1:5291 <out> ready agent-waiting theater`;
  expect FAIL on the new checks.
- [ ] **Step 3: Build the panel** (markup, styles, agent.js, view.js) per the Interfaces and §6.
- [ ] **Step 4: Run all scenarios**; expect every check to pass; look at the 1600 and 1100 px pictures.
- [ ] **Step 5: Commit** `ui: Claude Code in a VS Code-style panel under the game; Game output as its second tab`.

### Task 2: Names and the Guide

**Files:**
- Create: `ui/js/guide.js`
- Modify: `ui/index.html`, `ui/styles.css`, `ui/js/app.js`, `tests/ui/ui-check.mjs`, `tests/ui/fake_backend.py`

**Interfaces:**
- Produces: `startGuide({prefs, isMainScreen}) -> {open(), close(), showOnce()}`; `#guideBtn`; `#guide`
  (overlay) with one `.guide-frame[data-region]` per shown region: `toolbar`, `viewer`, `players`, `panel`,
  `talk`, `actions`.

- [ ] **Step 1: Checks (failing).** `ready`: `#guideBtn` opens `#guide` with six frames, each inside the
  window and over its region; Escape closes it and returns the focus to `#guideBtn`; `?` opens it again. A new
  scenario `first-guide` (prefs without `guideSeen`): the guide shows by itself once and Got it PUTs
  `guideSeen: true`. Fake worlds default to `guideSeen: true`.
- [ ] **Step 2: Run them**; expect FAIL.
- [ ] **Step 3: Build** the names (picture label, panel tab purposes, feed purpose, Talk hint) and the guide.
- [ ] **Step 4: Run all scenarios**; expect PASS; look at the guide's picture at both widths.
- [ ] **Step 5: Commit** `ui: every region says what it is for; the Guide lays a legend over the window`.

### Task 3: Docs and the whole check

- [ ] **Step 1:** README (pane -> panel, Ctrl+`, Guide), `docs/developers.md`, `docs/open-items.md` if
  anything is left.
- [ ] **Step 2:** CRLF on every changed file; `pwsh -File build.ps1 -Test` passes.
- [ ] **Step 3:** Run the built exe's window (`--home` throwaway) and look at it: panel, tabs, Ctrl+`, the
  Guide.
- [ ] **Step 4: Commit** `docs: the panel and the Guide`; merge `claude/rv-panel` into `main`.
