# rondbg viewer and talk channel: what RoN-RV-Debugger must carry over

Read in `devtools/rondbg/` (nothing run): `viewer.py`, `viewer/*`, `talk.py`, `battle.py`, `ctw.py`, and the daemon code they call (`daemon.py` 97-167, 428-747, 1058; `play.py` 43-45, 127-208, 377, 466; `actions.py`). Claims are from code, not runtime.

## 1. User-visible features by region

`index.html` is an empty shell; `view.js` (the entry ES module, no libraries) inserts all markup (`markup.js`), starts the page's modules (`viewer/*.js`) on the viewer core it shares with the app (`ui/js/viewer-core/`, served as `/viewer-core/`), and `events.js` connects to `/events`.

### Header bar (`header.bar`, wraps)
| Control | Does | Key | Route | States |
|---|---|---|---|---|
| Clock `#clock`, `#frameno` | game time (frame/15), "frame N" | | status | "no game" / "waiting for rondbg" |
| State pill `#state` | Connecting, No game, In the menus, Playing, Playing multiplayer, Paused | | status | colour by `data-kind` |
| Exe pill `#exe` | `exe_variant` + "4 GB" green / "2 GB only" amber | | status | hidden without a game |
| Online badge `#online` | `status.online` | | status | |
| Play mode `#playmode` (2 labels + `#pmSwitch`) | Play-by-Wire / Play-by-LMH, user-only | | `POST api/playmode` | disabled busy/disconnected; Wire while online = amber; to Wire online needs a 2nd click within 4 s after a warning |
| Facts `dl#facts` | Mode, modal window open, Picture size, Capture state, "frozen, N s behind" (lag > 45 frames), Sound, Drawn/shown, Activation cleared, Viewers (= MJPEG streams) | | status | warn amber, err red |
| Link `#link` | Connecting / Connected / Live / "Disconnected, last update N s ago" (> 3 s) | | SSE | |
| Sound `#mute` | Mute/Unmute, 3-bar RMS meter; "Enable sound" when the AudioContext is suspended | M | `/audio.pcm` | `data-audio` standby/live/muted/blocked |
| Save screenshot `#shot` | next frame as PNG to `<Pictures>\rondbg\` (`RONDBG_USER_SHOTS`), path shown | | `POST api/screenshot` | disabled without a game |
| Restart game `#restart` | same match (options, nations, seed pinned); after CtW a new campaign | | `POST api/restart` | 2nd click within 4 s; hidden online; enabled if `can_restart` or a game |
| Start new game `#newBtn` | menu: New battle…, New Conquer the World campaign… (dialog Start = confirmation) | Down opens; Up/Down/Home/End/Esc/Tab | | hidden online; disabled busy/disconnected; works with no game |
| End game `#end` | stop, close, restore settings | | `POST api/end` | 2nd click within 4 s; kept online |
| `output#shotmsg` | one shared result line (busy/ok/err) | | | |

### Picture pane (`section#screen`)
- `img#pic` = MJPEG (`stream.mjpg?r=N`). Placeholder: "Connecting to rondbg", "No game running", "Waiting for the first frame" + reason (capture DLL failed, capture error, no-draw run, capture starting, stream stopped). Desaturated when status is older than 3 s.
- Overlays from `action` events (refused ones skipped): the agent's pointer ring (also from `game.input.x/y`), click ripples (left blue, right red), drag trails, wheel chevrons, captions for keys ("Ctrl+S") and typed text.
- Transport capsule `#transport` (bottom centre): Slower, Play/Pause, Faster, gauge of 4 notches + speed name (localised from `gamespeeds`). Keys Space, `-`/`_`, `=`/`+`. `POST api/control`. Hidden without a game; off outside a match ("Not in a match"), in multiplayer/online ("Multiplayer"), while busy; Slower off at speed 0, Faster at 3; paused = amber button.
- Corner `#corner`: Theater (T; hidden in full screen and under 900 px), Full screen (F; Esc leaves the fallback). Overlay controls dim after 2.4 s without pointer movement.

### Players strip (`details#roster`)
Summary "Players" + count + Hide/Show pill (remembered). Eight tiles (players 1-8): name (+Defeated), "Nation, Agent|human|computer", Age, Score (", team N" in a team game), six resources with signed income, cities, military, four Library lines as 7 pips (Military red, Civic blue, Commerce green, Science yellow). Empty: dashed "N/A"; agent seat: blue top rule. Multiplayer/online: others show only name, nation, age, score, defeated ("Resources, army and research are private"). Data: `status.players`, while `playing`.

### Feeds column
- **Talk to Agent** (`form#talk`): textarea (max 2,000, grows to 120 px); Enter sends, Shift+Enter newline (the server collapses it to a space); hint "Enter sends. The agent reads it with its next command." then "Sent…" / "Not sent: …". `POST api/say`, 8 s.
- **Agent actions** (`ol#acts`, newest first, 200 kept): game-time gutter, label (Click, Drag, Key, "Agent is looking at the game", Console…), argument summary, result notes (error, modal before/after, paused, OLD PICTURE, interface changes, "The camera moved", "Nothing changed: the click may have hit nothing", file path), source pill cli/mcp, ms. The conversation is interleaved: user messages ("You #12", "Not read yet" -> "Read, no answer yet" amber -> "Answered" green), button messages (amber: "You pressed End game", "You paused the match"…), agent replies (blue, "Agent to #12"). The user's own pause/resume/speed actions are hidden unless they failed. Not shown at all: read-only agent ops (`state`, `panel`, `keys`, `get`, `units`, `modal`, `log`…) and `ctw`/`battle`; only `LOGGED`, `SELF_LOGGED`, `look`, `say`, `reply` are recorded.
- **Game output** (`details#logBox`, open, not remembered, 300 kept): lines tagged debug (A/W), headless (H), capture (C), pop-up (P), load (L), `!` (console, agent-error, detached); pop-ups as amber cards (caption, text, "Answered: …"/"Not answered") + count badge.

### Dialogs (`<dialog>` + `showModal`; Esc or a backdrop click cancels; page shortcuts off while open)
- **New battle** (`#battleDlg`): players table (player 1 = agent, name ≤30 Latin-1 chars; others "Computer"; Nation; Colour 1-8, a taken colour swaps; Handicap; remove; add up to 8); rules panel: Game (Teams & allies, Map, Map size, Game rules, Difficulty, Game speed, Map seed: empty = new map), Rules, Victory, Uneven teams; with Game rules = Standard the 17 `standard_fixed` rows read "Set by Standard rules". Footer: message, Reset (autostart.ini), Cancel, Start battle. Lists from `GET api/battle-options`, fetched at page load and again only on Reset. "About 20 s".
- **New CtW campaign** (`#ctwDlg`): Nation (`GET api/ctw-nations`: Random then A-Z, max 24), Cancel / Start campaign. "About 12 s". Both note "The running game closes when the new one starts."

### Remembered in localStorage (all in try/catch)
`rondbg-muted` (URL `?muted=1|0` wins), `rondbg-theater` (URL `?theater=1`), `rondbg-roster`, `rondbg.battle` (last *started* setup, revalidated against current lists), `rondbg.ctwNation`. Keys are per origin: `127.0.0.1:5185`, `:5186` and `localhost` each have their own.

## 2. HTTP routes (`viewer.py`)

`ThreadingHTTPServer` on 127.0.0.1:5185 (next free up to 5194; no `--view-port` option despite the design note); address in `%TEMP%\rondbg\viewer.json`. **Guard** (`guard()`, on static and API routes): `Host` must be `127.0.0.1:P` or `localhost:P`; an `Origin` must be `http://` + one of those; a `Sec-Fetch-Site` must be `same-origin` or `none`; else 403. No token (since 2026-11-30). Unknown paths 404 before the guard. Headers: `Cache-Control: no-store`, `nosniff`, `Referrer-Policy: no-referrer`, CSP `default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`.

| Route | Request -> response |
|---|---|
| GET `/`, `/index.html`, `/view.js`, `/view.css`, the page's modules (`/markup.js`, `/layout.js`, `/status.js`, `/events.js`, `/players.js`, `/controls.js`, `/windows.js`, `/messages.js`, `/demo.js`, `/storage.js`), `/demo` (`demo.html`, with `/demo-fakes.js` and `/demo-open.js`), `/viewer-core/<name>.js` | static (`STATIC` and `CORE_DIR` in `viewer.py`); in app mode each answers 404 |
| GET `/events` | SSE, below |
| GET `/stream.mjpg` | `multipart/x-mixed-replace; boundary=frame`, parts `--frame\r\nContent-Type: image/jpeg\r\nContent-Length: N\r\n\r\n<jpeg>\r\n`; 15 fps, quality 80; capture encodes only while `streams > 0`; follows a restarted game; ends with no game; 503 "no game running" |
| GET `/audio.pcm` | `application/octet-stream`: 16-byte LE header `struct '<4sIHHI'` = `RPKT`, rate u32, channels u16, flags u16 (0), length u32, then s16le PCM; an empty packet (48000, 2, 0) every 0.5 s of silence breaks dead sockets; ring written only while `audio_streams > 0`; client caps packets at 1 MiB, latency 55-240 ms |
| GET `/frame.jpg` | latest JPEG (`op_frame`); unused by the page |
| GET `/api/ctw-nations` | `{nations}` or `{error}` |
| GET `/api/battle-options` | `{lists:{key:[names]}, defaults, players:[{tribe,who,handicap,name}], nations, rules:[{key,label,group}], standard_fixed, colours:8, max_players:8, agent_name:'Agent Smith'}` |
| POST `/api/say` | `{text}` -> `{id, lines}` |
| POST `/api/screenshot` | -> `{path, width, height, game_frame}` |
| POST `/api/end`, `/api/restart` | -> `{started}` at once; work on a thread, `busy` in status |
| POST `/api/ctw` | `{nation}` -> `{started}` |
| POST `/api/battle` | `{setup:{options:{key:name}, players:[{tribe,who,handicap,name?}], seed}}` -> `{started}`; `battle.overrides` validates first |
| POST `/api/control` | `{action: pause|resume|toggle|slower|faster}` -> `{done, paused, speed}` |
| POST `/api/playmode` | `{mode: wire|lmh}` -> `{play_mode, name}` |
| POST `/api/revived` | `{on: bool, action: write|restart, goodbye?}` -> `{plugin, on, changed, action[, started]}`; restart works on a thread, `busy` `revived` in status (RoN-RV-Debugger 0.5.1) |

Failures are 200 `{error}` (online refusal, busy, no game, bad value); 400 bad JSON; 413 over 8,192 bytes (bodies up to 1 MiB are drained first: a Windows reset fix).

**SSE:** `retry: 2000`, an immediate `status`, then the backlog (last 200 hub events of type action/popup/log/message-read), then live; `: ping` after 15 s idle. Events: `status` (pushed each second while any client listens), `action` `{t, frame, source: cli|mcp|viewer, op, args, result, ms}`, `log` `{src, text, frame, t}`, `popup` `{caption, text, answer, frame, t}`, `message-read` `{id, read}`, `message-answered` `{ids, answered}`; other hub types become `log` with `src:'!'`. The page dedupes replays by per-type timestamp and reconnects every 2 s.

**Status snapshot:** `game` (agent.js `status()`: frame, playing, mp, paused, speed 0-3, mode, drawn, presented, headlessError, modal, captureDll, input{x,y,busy}… + pid, run, exe_variant), `capture` {ready, width, height, encode_ms, error, lag…}, `audio` {state, sample_rate, error…}, `players`, `streams`, `audio_streams`, `busy` (null|end|restart|ctw|battle), `can_restart`, `online`, `play_mode`, `page` (file mtimes: a change reloads the tab), `unread`, `url`, `t`.

Client: ticker 500 ms, stale after 3 s, retries 2 s; POST timeouts 8-90 s (the timeout text blames "another viewer tab").

## 3. Talk protocol end to end

1. **User -> daemon.** `POST /api/say` -> `Daemon.handle({'op':'say','args':{'_source':'viewer',…}})` -> `op_say` -> `Inbox.post`: whitespace collapsed, ≤2,000 chars, `id` from a per-daemon counter starting at 1, `read`/`answered` None, 500 kept, waiters woken. Recorded as action `say` {id, text, kind} (source viewer) in `actions.jsonl` and the hub. No game needed.
2. **Button messages** (same path, `kind` ≠ say, no answer wanted): `viewer_button` posts before the work (end, restart, ctw, battle; a failure posts "<Button> failed: <error>"); `viewer_control` after pause/resume or a speed key (pause, resume, speed); `set_play_mode` on a change (playmode). Each text carries its rule (End: "Do not start another unless asked"; Pause: leave it paused; Speed: keep it).
3. **Delivery.** After every request whose source is in `AGENT_SOURCES = ('cli','mcp')` (not `shutdown`): `Inbox.take()` (skipped for `inbox` itself) marks unread messages read (hub `message-read`) and appends `message_lines()` as `rep['messages']`; except on `reply`, `reminder_lines()` adds "Please respond to message #12 (reply --to 12)" for read, unanswered typed messages not just delivered. CLI `format_reply` and MCP `_lines`/`_caption` print them after the reply, never cut. `inbox [--wait S] [--peek]` returns them directly; the agent keeps `inbox --wait 3600` running in the background to be woken (MCP timeout wait + 30 s).
4. **Line format:** `HEAD[ #id] (viewer[, game time M:SS]): text`. HEAD: say `MESSAGE FROM THE USER` (the only numbered kind), end `THE USER ENDED THE GAME`, restart `THE USER RESTARTED THE MATCH`, ctw `THE USER STARTED A NEW CTW GAME`, battle `THE USER STARTED A NEW BATTLE`, pause `THE USER PAUSED THE MATCH`, resume `THE USER RESUMED THE MATCH`, speed `THE USER CHANGED THE GAME SPEED`, else (playmode) `FROM THE USER`.
5. **Reply.** `reply TEXT [--to 12,14]` / MCP `reply{text,to}` -> `op_reply`: unknown ids refused; action `reply` {text, to} -> feed "Agent to #12"; `Inbox.answer(ids, or every read one)` -> hub `message-answered` -> "Answered". Returns "shown in the viewer: …", "still to answer: #14".
6. **Rules outside the code** (skill, CLAUDE.md): reply first, then act; after THE USER ENDED THE GAME start nothing unless asked; "stop playing" = hands off, keep listening; keep the user's speed and pause.

**Gaps found:** `message-answered` is not in `Hub.recent`, so after a reconnect or the auto-reload every answered message reads "Read, no answer yet"; button messages get the same status span and read "Read, no answer yet" forever; history is only the in-memory Inbox and a 200-event backlog shared with log lines (numbering restarts per daemon); Shift+Enter newlines are lost; viewer traffic does not reset the daemon's idle timer (`IDLE_S` 3600; `d.last` set only in `handle`/`op_inbox`), so an hour of watching without an agent ends the game; `.btn-new[data-armed]` CSS is dead since v2.5.0.

## 4. Visual design

- **Tokens** (`view.css:3-77`): paper `#eef1ec`, panel `#f8faf6`, ink `#17252e`/`#4a5a62`/`#6d7b80`, line `#cbd3ca`/`#dfe5dd`, agent `#1e5bb8`, right `#b8322a`, amber `#8f5d00`, good `#2c6b3f` (each + soft tint), matte `#0e171d` behind the picture, fx `#3b7ff0`/`#ff5a4e`, pip-yellow `#d9a400`. Dark set under `prefers-color-scheme: dark` (guarded by `:root:not([data-theme="light"])`) and `:root[data-theme="dark"]`: paper `#131e25`, panel `#18252e`, ink `#dce5e8`, agent `#7fb0ff`. Picture controls are fixed dark glass in both themes. The notes call it a "survey-map palette" whose one bold element is the transport capsule.
- **Type:** system stacks only: `--ui` Segoe UI Variable Text, `--ui-display` Segoe UI Variable Display, `--mono` Cascadia Mono; 14px/1.45, tabular numbers.
- **Layout:** body = 100dvh column; `main.layout` grid `var(--pic-w) minmax(340px,1fr)`, areas `"pic feeds" "roster feeds"`. `--pic-w` = min(width − 340, (height − strip) × 16/9), at least 420 when width allows; the pane is always 16:9 and letterboxes the capture (`--ar`). Feeds: Talk, Actions (flex 3), Game output (flex 2 open).
- **Breakpoints:** ≤900 px stacked page scroll, no theater, tiles wrap (min 160 px); ≤760 px dialogs full width, player rows fold to two lines; ≤520 px compact header and transport.
- **Theater:** one scrolling column; pane height min(width × 9/16, height); strip; feeds as two columns `"talk log" "actions log"`, height max(440px, 72dvh).
- **Full screen:** `#screen.requestFullscreen({navigationUI:'hide'})` when user activation allows, else a fixed inset-0 fallback (`body[data-fs-fallback]`); overlays come along.
- **Dialogs:** panel card, radius 10, deep shadow, dim backdrop; rules on paper; green Start.
- **demo.html:** a design harness at `/demo` (`http://127.0.0.1:5185/demo`; ES modules do not run from `file://`), whose `demo-fakes.js` fakes EventSource, fetch, picture and sound (`RONDBG_STREAM_SRC`, `RONDBG_DEMO_*`), with `?theme ?state ?players ?fs ?theater ?open=menu|battle|ctw ?online ?mode ?paused ?speed`. The new UI needs the same kind of mock, plus a fake agent.

### Browser-specific behaviour, and WebView2
| Today | In a WebView2 window |
|---|---|
| `view` (`op_view`) opens a Brave tab (`winproc.open_in_browser`), refuses a second when `hub.clients() > 0`; agent rules "open the viewer on every start", "one tab" | the window is the viewer: `view` becomes "show the window" or goes; drop those rules from the agent's CLAUDE.md |
| "Enable sound": Chromium suspends the AudioContext on a CLI-opened tab until a click or key | create the environment with `AdditionalBrowserArguments = "--autoplay-policy=no-user-gesture-required"` (a documented WebView2 flag); keep the blocked state as fallback |
| 6 connections per host per profile; each tab holds 2-3 streams; a hidden tab gives back its picture | one page = 3 streams + POSTs, fine; a second WebView in the same profile shares the pool, so carry agent events on `/events`; set `controller.IsVisible = false` when minimised |
| `requestFullscreen` covers the monitor | fills only the WebView; the host handles `ContainsFullScreenElementChanged` and makes the window borderless full-monitor |
| Page served by the daemon at `http://127.0.0.1:P` | navigate the WebView straight there. SC4-DevTools' pattern (virtual host `app.local` + a `WebResourceRequested` proxy buffering with `ReadAsByteArrayAsync`, `DesktopWindow.cs:84-181`) cannot carry MJPEG, PCM or SSE: the response stream "must have all the content data available" when the deferral completes. Allow the origin in `NavigationStarting`; a top-level navigation should send `Sec-Fetch-Site: none` (check) |
| localStorage in the browser profile | lives in the WebView2 user data folder: set one under %LOCALAPPDATA% (the default beside the exe fails in Program Files); pin the port or keep prefs in the host |
| Browser context menu, zoom, F5/F12 | disable as SC4 does (`AreDefaultContextMenusEnabled`, `IsZoomControlEnabled`, `AreBrowserAcceleratorKeysEnabled`, `AreHostObjectsAllowed`, deny `PermissionRequested`, cancel `DownloadStarting`, handle `NewWindowRequested`) |
| Closing the tab leaves the hidden game running | closing the exe asks or stops and restores (SC4 asks via `sc4AskClose` when a hidden game would be stranded) |
| No host actions (open `Pictures\rondbg`, flash the taskbar) | a `chrome.webview.postMessage` bridge plus an injected `window.ronDesktop` flag (as SC4's `sc4Desktop`); CSP `connect-src 'self'` and `frame-ancestors 'none'` stay: agent data must come from the same origin, no iframing |

## 5. What the UI must add for an embedded agent

Names from the Claude Agent SDK Python reference (code.claude.com/docs/en/agent-sdk/python, read 2026-11-30); bundling and auth details not checked.

1. **Delivery replaces `inbox --wait`.** Keep `Inbox` as the one queue and numbering. Agent idle: the host sends the pending lines as a new turn (`ClaudeSDKClient.query`). Agent mid-turn: keep the piggy-back on tool results; offer "Interrupt and send" (`interrupt()`, then drain `receive_response()`). Tools served in-process (`create_sdk_mcp_server`, `@tool`) must still reach the daemon with `_source='mcp'` (or a source added to `AGENT_SOURCES`), else no message reaches the agent; never `'viewer'`, which skips the Play-by-LMH check.
2. **Answered:** keep `reply` as the explicit, numbered answer, or count the turn's final assistant text; fix the answered-state replay.
3. **Agent pane:** streamed text (`include_partial_messages=True` -> `StreamEvent`), assistant text apart from `reply`, every tool call and result (`ToolUseBlock`/`ToolResultBlock` in `AssistantMessage`/`UserMessage`; `look` images as thumbnails), errors and refusals (`ResultMessage.is_error`, `stop_reason`). Merge with the daemon's action feed (call = intent, action = effect with frame, ms, CAMERA MOVED) without doubling clicks.
4. **Agent state and controls:** idle, thinking, running a tool, waiting for permission, budget reached, error; Start/Stop agent, Interrupt, Hands off (keeps listening), new session / resume (`session_id`), model (`set_model`), effort, permission mode (`set_permission_mode`). Play-by-Wire/LMH stays user-only and daemon-enforced.
5. **Cost:** `ResultMessage.total_cost_usd` and `model_usage` (cumulative in streaming mode, subagents included: show the latest, do not sum), `usage` tokens, `num_turns`, `duration_ms`; caps `max_budget_usd`, `max_turns`; a context meter (`get_context_usage()`).
6. **Permission prompts:** `can_use_tool(name, input, ctx)` -> an approval card (Allow once / for the session / Deny with a reason -> `PermissionResultAllow`, `PermissionResultDeny(message, interrupt)`) plus a taskbar flash. Pre-approve look-and-play tools (`allowed_tools`); ask for memory writes (`set`, `call`), sim-changing `console`, `start --visible/--loud` (the notify-before-a-loud-run rule), writes into `<game>`; remove Bash/Write/Edit/web tools for testers (`disallowed_tools`) unless a developer mode is on.
7. **First-run setup:** sign-in, model; game folder (Steam app 287450), exe variant, `sbl\rise_z.map` + `rise.pdb` (the daemon needs both), RON Revived and its `[qol] play_button=1` (stops every headless autostart), WebView2 runtime, capture DLL; consent (hidden game, settings backed up and restored); folders; a test start showing the picture.
8. **Lifetime:** the exe owns the daemon: no idle exit while the window is open; own mutex and temp names, or deliberate sharing with a developer's rondbg (`Local\rondbg-daemon`, `%TEMP%\rondbg\{port,viewer.json}`); stop and restore on close.
9. **Talk box becomes the chat composer:** keep newlines, show queued vs delivered vs answered, keep history across reloads.
