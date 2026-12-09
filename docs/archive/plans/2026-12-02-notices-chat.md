# Notices and chat: implementation plan

> Archived 2026-12-09: built as GAME NOTICE / CHAT FROM to the agent, the chat and notices tools (2026-12-02). Its checkboxes were never ticked, so they do not show what was done.

> For agentic workers: run task by task; each ends with its tests passing and a commit.

**Goal:** what the game tells the player in text (warnings, the log, instructions, centre notices) and other
players' chat reach the agent with a marker; the agent answers chat with one `chat` tool; `train` says when the
population cap holds it.

**Architecture:** read-only hooks in `engine/agent.js` (a new "Game text" section, attached at start like
`console_say`, in every mode) `send()` one message per line; `game.py` hands them to the daemon; the daemon keeps
notices in `gametext.Notices` (deduplicated, handed out with every agent reply) and posts chat into the `Inbox`
(kind `chat`, wakes `inbox --wait`). `chat` runs `LeaderOut::issue_chat` on the game thread (Wire, in a match),
or the chat hotkey + `type` + Enter (LMH, and the setup room in both modes).

**Spec:** `docs/notices-and-chat.md`

## Global constraints

- Hooks only read; they call nothing but `String::str` and, in the setup room, `NetPlayer::get_name` (a const
  read). No hook runs code on another thread.
- Notice marker `GAME NOTICE`; chat marker `CHAT FROM <name> (<audience>)`. Dedup window 30 s.
- One chat line at most 128 characters (the chat box's limit).
- CRLF for every text file; `pwsh -File build.ps1 -Test` passes.

## Review focus

1. A notice repeated every few seconds (feedback while several queues stall) -> one line with a count, not a flood.
2. The agent's own chat line echoed back by the game -> not delivered to it.
3. A chat line sent to several players -> delivered once (receive_chat runs once per recipient leader).
4. A match chat line also lands in the log (`add_message` via `display_chat`) -> delivered as chat only.
5. Notices while no match and no setup screen (menus) -> still delivered (they are on screen), but empty texts
   and the `tell` flag off -> dropped.

---

### Task 1: gametext.py: notices, chat audience, formatting

**Files:** create `engine/gametext.py`, `engine/tests/test_gametext.py`.

**Produces:**
- `SYMBOLS` (name -> mangled map name) for the hooks: `add_message`, `add_feedback`, `add_instructions`,
  `add_scen_message`, `do_notice` (the IFaceTex form), `process_chat`, `receive_chat`, `setup_add_chat`,
  `netplayer_name`, `issue_chat`, `string_wctor`.
- `class Notices(window_s=30, keep=200)`: `add(kind, text, frame, now)`; `drain() -> [entry]` (unread since the last
  drain, repeats folded: `{'kind','text','frame','count','first','last'}`); `recent(n) -> [entry]`.
- `notice_lines(entries) -> [str]`: `GAME NOTICE (game time m:ss): <text>` plus ` (x4 in 30 s)` when count > 1.
- `audience(bits, me, sender) -> str`: `-1` -> `to everyone`; bits naming only you (and the sender) -> `to you`;
  else `to N players`.
- `chat_text(m, names) -> str` for `talk.message_lines`: `CHAT FROM <name> (<audience>, game time m:ss): <text>`;
  setup room: `CHAT FROM <name> (setup room): <text>`.

Tests: fold of three same texts within 30 s into one entry count 3; a fourth after 31 s a new entry; different kinds
not folded; empty text ignored; the audience cases; line formats exactly as above.

### Task 2: talk.py: the chat kind

**Files:** `engine/talk.py`, `engine/tests/test_talk.py`.
- `Inbox.post(..., kind='chat', extra=None)` keeps `extra` (sender, audience, room) on the message;
  `message_state` of a chat message is `no-answer-needed`; `message_lines` formats `chat` through
  `gametext.chat_text` (names filled by the daemon before formatting: `m['from_name']`).
Tests: a chat message wakes `take(wait)`; it never enters `pending()` (no "Please respond"); its line format.

### Task 3: agent.js "Game text" hooks and game.py wiring

**Files:** `engine/agent.js` (section after Events), `engine/game.py`, `engine/common.py`.
- `gtOn(cfg)` attaches: the four `MessageWin` adds (text: `add_message` args[0] is `String const&`; the others take
  `String` by value at `esp+4`), skipped when `this+0x604` (`tell`) is 0 or while `gt.inChat`; `do_notice` args[2];
  `process_chat` stores `ChatCommand+1` (bits) for its run; `receive_chat` (ECX leader -> leader index by
  `leaders_va`/`leader_bytes`; args[0] text; args[1] the sender's setup row -> leader by `game + row*0x8C + 0x77`)
  sets `gt.inChat` until it leaves; `SetupWin::add_chat` (args[0] text; args[2] NetPlayer or null -> name by
  `NetPlayer::get_name`, null: a setup-room system line, sent as a notice of kind `setup`).
- Message: `{type: 'gametext', kind, text, frame, from, to, bits}`.
- `game.py`: `_on_message` hands `gametext` to `self.on_gametext` (set by the daemon) and does not keep them in
  `self.events`; the agent config gets the addresses (common.AGENT_SYMBOLS gains `string_wctor`).
Tests: `test_gametext` config test (every symbol resolves in the shipped map, via the Symbols fixture used by
`test_symbols.py`), `node --check engine/agent.js` (in build.ps1 -Test).

### Task 4: daemon: delivery, `notices` and `chat` ops, mode table

**Files:** `engine/daemon.py`, `engine/rules.py`, `engine/mcp_tools.py`, `engine/rondbg.py`, tests
`test_daemon.py`, `test_modes.py`, `test_mcp.py`.
- `_on_gametext(ev)`: kind `chat` -> drop unless `to` is your leader and `from` is not; post to the inbox (`chat`)
  and record a `chat` action; setup-room chat -> drop when the name is yours; else `Notices.add` and record a
  `notice` action.
- `handle`: for agent sources, `notice_lines(self.notices.drain())` go before the user's message lines.
- `op_notices(max=20)`: the recent ones (peek, not drained).
- `op_chat(text, to='all')`: to in all|allies|enemies; 1..128 characters; in a match + Wire: job `chat` (agent.js:
  `LeaderOut::issue_chat` with ECX = leaders + who*0x6EEC, a game `String` from the wide constructor, mode 1 all,
  2 allies, 3 enemies; refuse while the game takes no orders); LMH, or no match: Shift+Enter / Ctrl+Enter /
  Alt+Enter (setup room: no key, the chat box has the focus), `op_type(text)`, Enter. Records `chat_send`.
- `rules._ROWS`: `chat`, `notices` in the always row.
Tests: own echo dropped; not-to-me dropped; notices drained once; `chat` refusals (empty, 129 characters, bad `to`);
mode table rows.

### Task 5: train at the cap

**Files:** `engine/play.py` (`op_order`), `engine/tests/test_orders.py`.
- After a `train` sent: read your leader's `pop` / `pop_cap`; at or over the cap append
  `  at the population cap (N of N): nothing trains until it rises (Military research at the Library)`, or
  `... the game's population limit: nothing more trains` when the cap is the game's limit.
Test: the helper `cap_line(pop, cap, game_max)` cases.

### Task 6: the agent's instructions and the docs

**Files:** `agent/CLAUDE.md`, `agent/ronplay.md`, `agent/.claude/skills/rvdbg-play/SKILL.md`,
`agent/.claude/agents/ron-player.md`, `engine/README.md`, `docs/developers.md`, `README.md`, `docs/open-items.md`.
- A GAME NOTICE is the game refusing or warning: act on it before repeating an order; CHAT FROM: answer with `chat`
  (say you are an AI agent when asked); `notices` lists the recent ones.

### Task 7: live check

- Start a single-player battle with the engine alone (`RVDBG_STATE=<scratch>`), train citizens past the cap, see
  `GAME NOTICE: POPULATION LIMIT REACHED! ...` in the next reply and the `train` reply's cap line; `chat hello`
  in Wire (the line shows in the game's log, no echo to the agent).
