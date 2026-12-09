# Notices and chat: what the screen tells the player reaches the agent

## Why

The agent repeats orders the game has already refused on screen. In match 2026-12-02-003 it ordered
citizens about 20 times while the game kept showing "POPULATION LIMIT REACHED! Research Military at the
Library.": every order came back `sent`, because at the cap the game takes the queue and trains nothing, and
the red line on screen went nowhere the agent reads. The inbox carries only the person's viewer messages.
On Wire and Hybrid the agent seldom looks, so whatever the game tells the player by text is lost.

Second: other players' chat (the setup room before a match, the match itself) should reach the agent at once,
and the agent should be able to answer, by the engine on Wire and Hybrid and by the keyboard on LMH.

## Goals

- Every line the game shows the player (red warnings, the message log, instructions, scenario messages, the
  big centre notices) reaches the agent as text, marked as a game notice, under every switch position (it is
  on the player's screen, so Sees Through Shroud off allows it).
- Chat from the setup room and from the match reaches the agent marked as chat, with the sender and who it was
  sent to; the agent answers with one `chat` tool that works in every Play position.
- A `train` order at the population cap says so in its reply, not only `sent`.

## Non-goals

- The lobby browser's Global Chat room (user 2026-12-02: no need to react to it).
- Browser whispers / the private chat window: the game never delivers the other side's lines (Atlas
  `online.html#private-chat`: `BuddyChatWin::add_chat` is only fed by the local player's own sends). "Private"
  chat therefore means a match line sent to the agent's player alone, which the match path covers.
- Showing notices in the viewer (the person sees them on the picture already).

## Anti-goals

- Flooding the agent: a warning the game repeats every few seconds must not cost a turn each time.
- Waking an idle agent for game noise.

## Approaches

1. **Hook the game's own message calls (chosen).** All text for the player enters through two places
   (static census, rise_z.map names): the message window `MessageWin` (`add_message` 0x007E9FB0, the log,
   which `add_simple_message` and `add_bubble_message` also reach; `add_feedback` 0x007E9AB0, the red scroll,
   128 callers; `add_instructions` 0x007E9850; `add_scen_message` 0x007E8990) and the centre announcer
   `IFaceMainBase::do_notice` (two overloads, 0x0080D8C0 and 0x008107D0; `do_pause_notice` 0x0080D9E0 left
   out). Exact, complete, the game's own words.
2. Derive the conditions from state (cap, low resources), as `events` does for a few. Rejected: only catches
   what we think of, drifts from the screen.
3. Read the picture. Rejected: slow, costly, unreliable.

## Design

**Capture (agent.js, a new Notices section).** Read-only hooks on the six functions above copy the text
(`String`, by value or by reference per signature) and the frame when the call starts, and push
`[kind, frame, text, extra]` into a ring of 256. Kinds: `feedback`, `log`, `instructions`, `scenario`,
`notice`. They run in every mode, single player and online (reading only, no game state written), and only
while a match or the setup screen exists.
- `add_feedback` already fires only for the console player's own buildings (`Build::do_queue` compares the
  building's owner with `console+0x298`), so what passes is what that player's screen shows.
- Chat lines also land in `add_message`; those are taken from the chat hooks (below) and the copy from the
  log is dropped (the hook knows it runs inside the chat path).
- Built: only the `do_notice` form with a texture is hooked (the other form and the clocks call it); the match
  chat hook is `Leader::receive_chat` (once per recipient leader; only the local player's, not its own lines),
  with `process_chat`'s recipient bits.

**Chat capture.**
- Match: `CommandPackage::process_chat` 0x009454F0 (every machine runs it; sender, audience, text; a line
  the service blocks is not shown, so not passed). Observers' lines: `NetDaemon::process_chat` 0x00950740.
- Setup room: the callback `Main::main` registers with `SetLobbyMessageReceivedCallback` (address to find),
  and `NetDaemon::process_chat` when there is no crossplay lobby.
- The agent's own lines are not echoed back.

**Delivery (daemon, talk.py).** Two new inbox kinds:
- `GAME NOTICE: POPULATION LIMIT REACHED! Research Military at the Library.` The same text within 30 s
  becomes one line with a count (`(x4 in 30 s)`). Notices ride on every tool reply, above the result, the way
  unread user messages do, and `events` shows them too. They do not wake `inbox --wait` and never ask for a
  reply. Rationale: a playing agent calls a tool every few seconds anyway; an idle one should not be woken by
  "Not enough wood". **Our call.**
- `CHAT FROM <name> (to everyone | to allies | to you | setup room): <text>`. Chat wakes `inbox --wait` like a
  person's message and rides on tool replies; it is not nagged as "Please respond" (the agent decides, the
  existing rule says to answer players who talk to it). **Our call.**
- Both go into the run's `actions.jsonl` (`notice`, `chat`), so match logs show what the agent was told.

**Answering: a `chat` tool.** `chat "text" [--to all|allies|enemies|<player>]`, default all.
- Wire and Hybrid: the game's player command, the same route the chat box takes (`LeaderOut::issue_chat` 0x006D2C50 ->
  `CommandManager::issue_chat`); in the setup room the setup screen's own send (flood check + `SendLobbyChat`,
  or the NetDaemon message on LAN). Online too: it is the player's own command.
- LMH: the hands: the chat hotkey from `keys`, `type`, Enter (what a person does); the existing rule against
  typing in the last seconds of the countdown applies.
- 128 characters per line, as the chat box allows; longer text is refused with the limit.
- Built: `String(wchar_t const*)` only borrows its text, and a borrowed String given to `issue_chat` reached the
  package with its first 8 bytes and last character overwritten (live); the job hands it an owned copy made by
  `String::dup_string`, as `NetPlayer::get_name` makes its result.

**Order reply at the cap.** `train` checks `LeaderData::check_population` (as `Build::do_queue` does) and, at
the cap, sends anyway but answers `sent, but at the population cap (N of N): nothing trains until it rises
(Military research at the Library)`; `MAXIMUM POPULATION LIMIT` when the game's limit is reached, as the game
words it.

**Agent instructions.** `agent/CLAUDE.md`, `ronplay.md`, the play skill and `ron-player`: a GAME NOTICE is the
game refusing or warning: act on it before repeating the order; answer CHAT with `chat`.

**Atlas.** The two entry families, the feedback owner check and the population texts go on `hud.html`
(messages); the chat receive paths on `online.html`.

## Left to the builder

- `String` layout for reading the text (pdb_types), and the exact argument positions per hook.
- How the log hook knows a line came from the chat path (a flag set while `process_chat` runs is the simplest).
- The setup-room callback's address, and the setup screen's send route for Wire.
- `issue_chat`'s audience argument values (`ChatBox` modes, Atlas `online.html#match-chat`).
- Tests: format, dedup window, mode table (all four modes pass notices), `chat` refusals; one live run that
  reaches the cap and one that chats in a LAN/setup room if available.
