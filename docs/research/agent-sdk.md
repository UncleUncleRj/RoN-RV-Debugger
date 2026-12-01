# Claude Agent SDK (Python) as RoN-RV-Debugger's agent engine

Sources: the wheel `claude_agent_sdk-0.2.189-py3-none-win_amd64.whl` (only its `.py` files extracted, to `...\scratchpad\understand\sdk_py\`; `claude.exe` read in memory, never run) and the live docs (2026-11-30).
Keys: `S:file:line` = `...\sdk_py\claude_agent_sdk\<file>`; `D:x` = `https://code.claude.com/docs/en/x` (`D:sdk/x` = `.../agent-sdk/x`); `W` = wheel inspection; `[skill]` = claude-api skill model table (cached 2026-11-03).

## Conclusions

1. One long-lived `ClaudeSDKClient` per session: viewer messages via `client.query()` at any time, output via `receive_messages()`, Stop = `interrupt()`.
2. rondbg as an in-process SDK MCP server built from `mcp_tools.TOOLS` + `mcp_server.call_tool`; server name `rondbg`.
3. No OS sandbox on Windows: a `tools` whitelist without shell/web tools, a `PreToolUse` guard, `can_use_tool` answered in an app dialog.
4. Isolation: `setting_sources=[]`, `strict_mcp_config=True`, app-owned `CLAUDE_CONFIG_DIR`/`CLAUDE_CODE_TMPDIR`; prompt from a file, gameplay notes as plugin skills.
5. Each person's own API key; by default the SDK would silently use an existing Claude Code subscription login (point 4 prevents it).
6. Bundled `claude.exe`: 384 MiB, Anthropic-signed, Claude Code 2.1.332.
7. Cost ≈ requests × context size; it needs limits.

## 1. `ClaudeSDKClient` vs `query()`

**`query()`** is one-shot and one-way. Its docstring: "Send all messages upfront", "No interrupts" (S:query.py:24-28).

**`ClaudeSDKClient`** always runs in streaming mode (S:client.py:210). Its methods (S:client.py:93-631):
- connection: `connect`, `disconnect`, `async with`
- turns: `query(prompt | AsyncIterable[dict])`, `receive_messages`, `receive_response`, `interrupt`
- settings: `set_permission_mode`, `set_model`
- status: `get_context_usage`, `get_mcp_status`, `get_server_info`
- other: `reconnect_mcp_server`, `toggle_mcp_server`, `stop_task`, `rewind_files`

The client must stay inside the async context where it connected (S:client.py:58-64).

**Sending a message while the agent works.** `query()` writes a line to the CLI's stdin at any time (S:client.py:272-306).
- The docs: "A message you send during tool calls reaches Claude after those tool calls finish. Claude then answers it and your earlier message in one response. If the turn ends first, Claude starts a new turn for it" (D:sdk/streaming-vs-single-mode).
- To match answers to messages, send each message as a dict with a fresh `uuid` and `"origin": {"kind": "human"}`. Then read `ResultMessage.user_message_uuids` (S:types.py:1391-1420, 1805-1824).
- `receive_response()` can stop at the result of an injected turn (S:types.py:1407), so the live feed should use `receive_messages()`.

**Interrupt.** The turn ends as `error_during_execution`. Messages sent earlier are still delivered afterwards (D:sdk/streaming-vs-single-mode). The result's `terminal_reason` is `aborted_streaming` or `aborted_tools` (S:types.py:1789-1797).

**Live feed.** These message types arrive as the agent works (S:types.py:1245-1964; D:headless):

| Message | What it carries |
|---|---|
| `StreamEvent` | With `include_partial_messages=True`: raw API events with text, thinking and tool-input deltas |
| `AssistantMessage` | `TextBlock`, `ThinkingBlock`, `ToolUseBlock`; also `usage` |
| `UserMessage` | `ToolResultBlock`, including image dicts |
| `SystemMessage` | `init`, `compact_boundary`, `status`, `api_retry`, `task_*` |
| `RateLimitEvent` | rate-limit state |
| `ConversationResetMessage` | after `/clear` |

Unknown message types are skipped (S:_internal/message_parser.py:397-401). To see thinking text, pass `thinking={"type":"adaptive","display":"summarized"}`; otherwise it is "omitted" (S:types.py:2269-2289).

**`ResultMessage` fields** (S:types.py:1740-1824):
- `subtype`, `is_error`, `num_turns`, `session_id`, `duration_ms`, `duration_api_ms`, `stop_reason`, `terminal_reason`
- `total_cost_usd`, `usage`, `result`, `errors`, `api_error_status`, `permission_denials`, `user_message_uuids`
- `model_usage`, broken down per model: `inputTokens`, `outputTokens`, `cacheReadInputTokens`, `cacheCreationInputTokens`, `costUSD`, `contextWindow`, …

In streaming mode each turn emits a result: `usage` covers that turn only, while `total_cost_usd` and `model_usage` are running totals for the connection (read the latest, don't add up). All are client-side estimates (D:sdk/cost-tracking).

The session ID is in the `init` message's `data["session_id"]` and in `ResultMessage.session_id` (D:sdk/sessions).

## 2. Custom tools (rondbg)

**Defining tools**
- `@tool(name, description, input_schema, annotations)` builds an `SdkMcpTool`. A complete JSON Schema dict passes through unchanged (S:__init__.py:267-361, 436-456).
- `create_sdk_mcp_server(name, version, tools)` returns `McpSdkServerConfig(type="sdk", instance=mcp.server.Server)`. `instance` may also be any server you build yourself (S:__init__.py:517-645; S:types.py:933-948).

**Arguments and results**
- The SDK validates arguments with jsonschema. Bad input and exceptions become error results (S:__init__.py:620-641).
- The handler must return `{"content": [...], "is_error": bool}`, with `is_error` in snake_case (S:__init__.py:634-638). rondbg's `call_tool` returns `isError` (`devtools\rondbg\mcp_server.py:150-190`), so the adapter has to map it.
- Images pass through as `{"type":"image","data":b64,"mimeType":...}` (S:__init__.py:489-492).
- Python drops audio, binary resources and `structuredContent` (D:sdk/custom-tools).

**Names and permissions**
- Tools are named `mcp__<key>__<tool>`, where `<key>` is the server's name in `mcp_servers`.
- Allow rules accept a glob only after a literal prefix: `mcp__rondbg__*` (D:sdk/mcp; D:sdk/permissions).
- `ToolAnnotations(readOnlyHint=True)` lets Claude run the tool in parallel with other read-only tools (S:__init__.py:213-264; D:sdk/custom-tools).

**Limits**
- Output: 25,000 tokens (`MAX_MCP_OUTPUT_TOKENS`, images included), or 50,000 characters of text. Larger results go to a file.
- `MCP_TOOL_TIMEOUT` is about 28 hours by default.
- A **30-minute idle abort** applies to stdio servers. It does not apply to SDK in-process servers.
- `MCP_TIMEOUT` is 30 s for connecting (D:env-vars; D:sdk/mcp).

**Tool search is on by default.** It also defers SDK tools, costing an extra `ToolSearch` round trip the first time each tool is used.
- `ENABLE_TOOL_SEARCH=false` loads all tools up front (D:sdk/tool-search).
- Per-tool `alwaysLoad` is TypeScript-only.

**rondbg today:** 47 tools (`mcp_tools.py:46`); timeouts up to 640 s (`restart`) and wait + 30 s (`inbox`) (`mcp_tools.py:83,133`); each call is a blocking JSON line over TCP to 127.0.0.1 (`rondbg.py:22-74`).

| | In-process (recommended) | stdio `mcp_server.py` |
|---|---|---|
| Extra process | none | `python.exe` per session |
| `restart`, `inbox(wait=3600)` | no idle limit | aborts after 30 min idle |
| Drop `view`/`inbox`, route `reply` to the UI | filter in the host | edit the server |
| Code | ~15 lines; run `call_tool` through `anyio.to_thread.run_sync` | none |

Set `readOnlyHint` only if the daemon can handle requests in parallel.

## 3. Permissions

**Permission modes** (S:types.py:25-27): `default`, `acceptEdits`, `plan`, `bypassPermissions`, `dontAsk`, `auto`.
- `set_permission_mode()` changes the mode during a session.
- Since CLI 2.1.302, `default` denies calls that need approval "unless you approve it through an allow rule, hook, canUseTool callback, or permission prompt tool" (D:sdk/permissions).

**Order of checks** (D:sdk/permissions):
1. hooks
2. deny rules (`disallowed_tools` and settings)
3. ask rules
4. the permission mode
5. allow rules (`allowed_tools` and settings)
6. `can_use_tool`

**Which option does what**
- `tools` controls which built-in tools exist (MCP tools are not affected).
- `allowed_tools` only pre-approves calls.
- `disallowed_tools`: a bare name removes the tool; a scoped rule denies matching calls in every mode.
- `allowed_tools` does not limit `bypassPermissions` (D:sdk/permissions).
- `Edit(path)` rules also cover `Write`. `//path` is an absolute path; `/path` is relative to the working directory.

**`can_use_tool(name, input, ToolPermissionContext)`** returns `PermissionResultAllow(updated_input, updated_permissions)` or `PermissionResultDeny(message, interrupt)` (S:types.py:260-320).
- The context carries `title`, `display_name`, `description` and `suggestions`: ready-made text for the app's dialog.
- It never runs for calls that an earlier step already approved (S:types.py:2619-2635).
- It "can stay pending indefinitely", so the app must time out its own dialog.
- `AskUserQuestion` also arrives here. Answer with `updated_input={"questions":…,"answers":{question: label}}` (D:sdk/user-input).

**Hooks** available in Python (S:types.py:324-335):
- `PreToolUse`, `PostToolUse`, `PostToolUseFailure`
- `UserPromptSubmit`, `Stop`, `SubagentStop`, `SubagentStart`
- `PreCompact`, `Notification`, `PermissionRequest`

They are registered with `HookMatcher(matcher, hooks, timeout=60, on_failure)`. A `PreToolUse` hook returns `permissionDecision` (`allow`, `deny`, `ask` or `defer`) and can return `updatedInput` (S:types.py:551-558, 880-904). A hook's deny holds even in `bypassPermissions` mode.

**Sandbox:** none on Windows. The SDK says "Enable bash sandboxing (macOS/Linux only)" (S:types.py:1208), and the sandbox runtime uses bubblewrap or sandbox-exec (D:sdk/secure-deployment).

**Recommended setup**
- `tools=["Read","Glob","Grep","Edit","Write","Skill","AskUserQuestion"]`.
- `disallowed_tools=["Bash","PowerShell","WebFetch","WebSearch"]` as a second guard.
- `allowed_tools` = the safe rondbg tools by name (`set`, `call` and `eval` go to the dialog), plus `Edit(/notes/**)`.
- A `PreToolUse` hook that denies writes outside the workspace.
- `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`.
- Online chat text is untrusted input. Without shell and web tools there is no way to send data out.

## 4. Isolation, CLAUDE.md, skills, sessions

**What loads by default.** Leaving out `setting_sources` loads the user, project and local sources: settings, CLAUDE.md files, skills, agents, hooks and `.mcp.json`. `[]` turns these off (D:sdk/claude-code-features).

**What loads regardless of `setting_sources`** (D:sdk/claude-code-features):
- managed policy settings, which cannot be turned off;
- `~/.claude.json`, which `CLAUDE_CONFIG_DIR` relocates;
- auto memory, turned off with `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`;
- claude.ai connectors, turned off with `strict_mcp_config` or `ENABLE_CLAUDEAI_MCP_SERVERS=false`.

**`CLAUDE_CONFIG_DIR`.** "All settings, session history, and plugins are stored under this path", and so is `.credentials.json` (D:env-vars; D:authentication).

**Trap:** if `skills` is set and `setting_sources` is `None`, the SDK fills in `["user","project"]` by itself (S:_internal/transport/subprocess_cli.py:514-515). So always pass `[]` explicitly.

**Don't use the `project` source.** It loads the CLAUDE.md of every *parent* directory and runs `<cwd>/.claude/settings.json` hooks (D:sdk/claude-code-features), so a stray `C:\Users\<x>\CLAUDE.md` would leak in. Instead:
- **Our CLAUDE.md** is passed as `system_prompt={"type":"file","path":…}`, which becomes `--system-prompt-file` (S:subprocess_cli.py:531-532).
  - Windows caps the command line at about 32 KB, so long prompts passed as a string fail (D:sdk/python).
  - `system_prompt=None` sends an empty `--system-prompt`, a minimal prompt without Claude Code's safety text (S:subprocess_cli.py:525-526; D:sdk/modifying-system-prompts).
  - A custom prompt should explain that system reminders come from the app.
  - The `claude_code` preset makes the agent call itself Claude Code, which the branding rules forbid (§5).
- **The gameplay notes** go in a local plugin: `plugins=[{"type":"local","path":…}]` with the layout `<plugin>/skills/<name>/SKILL.md`. The skills are then named `plugin:skill`. Add `skills="all"` (D:sdk/plugins; D:sdk/skills).

**Transcripts** are stored at `<CLAUDE_CONFIG_DIR>\projects\<cwd, with every non-alphanumeric character turned into '-'>\<session_id>.jsonl`.
- `CLAUDE_CODE_PROJECT_DIR_NAME` sets that folder name.
- Transcripts include the images, so they grow.
- `CLAUDE_CODE_SKIP_PROMPT_HISTORY=1` writes none, but then a session cannot be resumed (D:sdk/sessions).

**Resuming:** `resume=<id>` (same machine, same config directory), `continue_conversation`, `fork_session`; `list_sessions()`, `get_session_messages()`, `delete_session()` can feed a history UI. Cost totals carry over (D:sdk/cost-tracking).

**Bare mode** (`extra_args={"bare": None}`) never reads OAuth, but SDK hook callbacks don't run in it (D:headless): not a fit.

## 5. Auth and policy

**Order of precedence** (D:authentication). In SDK runs, an API key that is present is always used.
1. cloud-provider variables (`CLAUDE_CODE_USE_BEDROCK`/`VERTEX`/`FOUNDRY`)
2. `ANTHROPIC_AUTH_TOKEN`
3. `ANTHROPIC_API_KEY`
4. `apiKeyHelper`
5. `CLAUDE_CODE_OAUTH_TOKEN`
6. Anthropic profile or federation (`%APPDATA%\Anthropic`)
7. the `/login` subscription

**Where the login is kept on Windows:** `%USERPROFILE%\.claude\.credentials.json`, or under `CLAUDE_CONFIG_DIR` when that is set (D:authentication). The SDK's own resume code copies it from there (S:_internal/session_resume.py:326-367).

**An existing Claude Code login is used without asking.** With the default config and no key, the bundled CLI signs in with the person's subscription (`apiKeySource:"none"`, S:types.py:1555-1558; subscription sessions are handled at S:types.py:2908-2911). To prevent this:
- Set `CLAUDE_CONFIG_DIR` to the app's folder.
- Remove the variables from precedence steps 1, 2, 5 and 6, and `ANTHROPIC_BASE_URL`, from `os.environ`. `options.env` can only add variables, never remove them (S:subprocess_cli.py:759-770).
- Pass `ANTHROPIC_API_KEY`.
- Refuse to continue unless the `init` message reports `apiKeySource == "ANTHROPIC_API_KEY"`.

**Policy, quoted exactly:**
- "Unless previously approved, Anthropic does not allow third party developers to offer claude.ai login or rate limits for their products, including agents built on the Claude Agent SDK. Use the API key authentication methods described in the Quickstart instead." (D:sdk/overview)
- "Developers building products or services that interact with Claude's capabilities, including those using the Agent SDK, should use API key authentication through Claude Console or a supported cloud provider. Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens" (D:legal-and-compliance)
- Products that run Claude Code: "The Claude Code binary must not be modified"; "may not remove, disable, or restrict any authentication method built into it"; "Each end user must authenticate with their own Anthropic API key, Claude subscription plan credentials, or 3P inference provider credential" (D:legal-and-compliance)
- Use falls under the Commercial Terms of Service.
- Branding allows "Claude Agent" and "{YourAgentName} Powered by Claude", but not "Claude Code" (D:sdk/overview).

**For the design:** first-run setup takes the person's own API key (stored with DPAPI); never ship our key, touch claude.ai credentials, or pay for or relay usage. An opt-in to one's own Claude login is a question for Anthropic.

**Other options:**
- `client_app="RoN-RV-Debugger/<ver>"` tags requests with the app's name (S:types.py:2902-2916).
- A local proxy can keep the key away from the agent entirely: set `ANTHROPIC_BASE_URL` to a proxy run by the .NET host, which adds the key (D:sdk/secure-deployment).

## 6. Runtime on Windows

**The bundled CLI** (W):

| | |
|---|---|
| Files | `_bundled\claude.exe` and `claude.version` ("2.1.332 (Claude Code)") |
| Size | 403,083,424 bytes; 178,031,464 compressed |
| SHA-256 | `e6652f9170a07df45f1db3e0520f1df0f7b385181ff74f70f49398a67b5fd320` |
| Type | x64 PE32+, **console subsystem**, a Bun single-file executable; ProductVersion 2.1.332.0 |
| Signature | Authenticode, signed by "Anthropic, PBC"; issuer "DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1"; timestamped 2026-11-24 20:50:03Z. I only read the strings in the signature; I did not verify it with WinVerifyTrust |

**How the SDK finds the CLI.** The bundled copy comes first. Otherwise it uses a native `claude.exe` from an absolute PATH entry or from `~/.local/bin`; it **refuses `.cmd`/`.bat` files** (S:subprocess_cli.py:272-343, 393-425).
- Set `cli_path` explicitly when repackaging.
- The binary "is pinned to the SDK package version" (D:sdk/hosting).
- The version check only warns below 2.0.0. `CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK` turns it off (S:subprocess_cli.py:43, 268-270).

**Starting the process.** The SDK calls `anyio.open_process` with no `creationflags` (S:subprocess_cli.py:828-836). If the host has no console, every `claude.exe` start opens a console window. Launch the Python host from .NET with `CreateNoWindow=true` so the children inherit a hidden console; this needs testing.

**Environment the SDK sets or changes:** `CLAUDE_CODE_ENTRYPOINT=sdk-py` and `CLAUDE_AGENT_SDK_VERSION`, and it drops `CLAUDECODE` (S:subprocess_cli.py:759-770).

**Output buffer.** `max_buffer_size` defaults to 1 MiB per JSON line. Above that the SDK raises `CLIJSONDecodeError` (S:subprocess_cli.py:42, 1065-1073). JPEG tool results are echoed back, so set it to 32 MiB.

**Initialize timeout.** `CLAUDE_CODE_STREAM_CLOSE_TIMEOUT`, in milliseconds, with a 60 s minimum (S:client.py:176-181).

**Shell** (D:env-vars):
- Git Bash is optional: "On Windows without Git Bash, the [PowerShell] tool is enabled automatically" (`CLAUDE_CODE_USE_POWERSHELL_TOOL`).
- `CLAUDE_CODE_GIT_BASH_PATH` points to Git Bash.
- `BASH_DEFAULT_TIMEOUT_MS` defaults to 120000.

**Updates and telemetry** (D:env-vars): `DISABLE_UPDATES=1` (for "distributing Claude Code through your own channels"), `DISABLE_AUTOUPDATER=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` (updates, telemetry, error reporting); `DISABLE_TELEMETRY`/`DISABLE_ERROR_REPORTING` opt out with any value, even `0`. They also stop feature flags, which nothing here needs. `CLAUDE_CODE_TMPDIR` moves temp files.

**Python and dependencies.**
- The wheel requires Python 3.10 or later. Its classifiers stop at 3.13, so **3.14 is allowed but not declared**.
- Dependencies: `anyio`, `jsonschema`, `mcp>=1.23,<3`, `sniffio` (W).
- mcp 2.3.0 pulls in native wheels: pydantic-core, cryptography and `pywin32>=311`.
- jsonschema needs rpds-py (not checked).
- At build time, check that wheels exist with `pip download --only-binary=:all: --platform win_amd64 --python-version 3.14`.
- rondbg's `package.py` already ships an embeddable CPython.
- Plan for about 1 GiB of RAM per agent, and outbound HTTPS to `api.anthropic.com` (D:sdk/hosting).

**Without Python:** only the stream-json CLI is documented; in-process tools, hooks and `can_use_tool` use the SDK's undocumented control protocol (S:types.py:2919-3024).

## 7. Models, effort, cost limits

**Options:** `model`, `fallback_model`, `effort` (`low`/`medium`/`high`/`xhigh`/`max`), `thinking` (+`display`), `max_turns`, `max_budget_usd`, `task_budget={"total":N}`, and `set_model()` mid-session (S:types.py:2509-2900; S:subprocess_cli.py:559-727).

**Models** [skill]:

| Model | Price per million tokens | Notes |
|---|---|---|
| `claude-opus-5-5` | $4 in / $20 out, cache reads $0.20 | effort defaults to medium; disabling thinking returns a 400 error |
| `claude-sonnet-5-5` | $2 / $10, cache reads $0.10 | disabling thinking returns a 400 error |
| `claude-haiku-5-5` | $0.10 / $0.50 | prompts up to 100K tokens |

**`max_budget_usd`** counts the connection's own spend (not resumed totals; `/clear` resets it) and ends the turn as `error_max_budget_usd`; the crossing response still runs, so it overshoots (D:sdk/cost-tracking). With no session timeout (D:sdk/hosting) and unclear `max_turns` semantics in streaming mode, the host needs its own spend guard.

**What a session costs.** Every tool call is one API request that re-reads the cached context. A rough formula is requests × context tokens × cache-read price.
- Example: 360 requests/h × 150K tokens × $0.20/MTok ≈ **$10.80 per hour on Opus 5.5**, plus output. Sonnet 5.5 costs about half that.
- A screenshot costs about width × height / 750 tokens; 1280×720 is about 1.2K.
- Levers: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` (≥100000), smaller `look` images, a cheaper model, `/compact` guided by `get_context_usage()`.

## 8. Host sketch (pseudo-code, not run)

```python
# agent_host.py: started by the .NET app (CreateNoWindow); UI = NDJSON over 127.0.0.1
import os, uuid, anyio
from claude_agent_sdk import (ClaudeSDKClient, ClaudeAgentOptions, SdkMcpTool, create_sdk_mcp_server,
    HookMatcher, PermissionResultAllow, PermissionResultDeny,
    StreamEvent, AssistantMessage, UserMessage, SystemMessage, ResultMessage)
import mcp_tools, mcp_server                       # rondbg, stdlib only

for k in ("ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_BASE_URL",
          "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"):
    os.environ.pop(k, None)                        # options.env cannot unset

def rondbg_tool(t):
    async def handler(args):
        r = await anyio.to_thread.run_sync(mcp_server.call_tool, t["name"], args)
        return {"content": r["content"], "is_error": r.get("isError", False)}
    return SdkMcpTool(t["name"], t["description"], t["inputSchema"], handler)
rondbg = create_sdk_mcp_server("rondbg", "2.5.0",
    [rondbg_tool(t) for t in mcp_tools.TOOLS if t["name"] not in ("view", "inbox")])

async def ask_person(tool, inp, ctx):              # can_use_tool -> dialog, with a timeout
    with anyio.move_on_after(120):
        if await ui.ask("approve", tool=tool, input=inp, title=ctx.title) == "allow":
            return PermissionResultAllow(updated_input=inp)
    return PermissionResultDeny(message="The user did not allow this.")

async def guard(inp, tool_use_id, ctx):            # PreToolUse, every call
    if inp["tool_name"] in ("Write", "Edit") and not inside(inp["tool_input"]["file_path"], WORK):
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                "permissionDecision": "deny", "permissionDecisionReason": "Workspace only."}}
    return {}

opts = ClaudeAgentOptions(
    cli_path=ENGINE / "claude.exe", cwd=WORK, setting_sources=[], strict_mcp_config=True,
    system_prompt={"type": "file", "path": str(WORK / "CLAUDE.md")},
    plugins=[{"type": "local", "path": str(APP / "agent-plugin")}], skills="all",
    tools=["Read", "Glob", "Grep", "Edit", "Write", "Skill", "AskUserQuestion"],
    mcp_servers={"rondbg": rondbg}, allowed_tools=SAFE_RONDBG + ["Edit(/notes/**)"],
    permission_mode="default", can_use_tool=ask_person,
    hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[guard])]},
    model=cfg.model, effort=cfg.effort, thinking={"type": "adaptive", "display": "summarized"},
    include_partial_messages=True, max_buffer_size=32 << 20, max_budget_usd=cfg.cap,
    client_app="RoN-RV-Debugger/1.0", stderr=log.write, resume=cfg.last_session,
    env={"ANTHROPIC_API_KEY": key, "CLAUDE_CONFIG_DIR": str(DATA / "claude"),
         "CLAUDE_CODE_TMPDIR": str(DATA / "tmp"), "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
         "ENABLE_TOOL_SEARCH": "false", "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
         "DISABLE_UPDATES": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
         "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1", "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "150000"})

def user_msg(text, uid):
    async def gen():
        yield {"type": "user", "message": {"role": "user", "content": text},
               "parent_tool_use_id": None, "uuid": uid, "origin": {"kind": "human"}}
    return gen()

async def main():
    async with ClaudeSDKClient(opts) as client, anyio.create_task_group() as tg:
        tg.start_soon(pump, client)
        async for cmd in ui.commands():                          # viewer -> agent
            if cmd.kind == "say":     await client.query(user_msg(cmd.text, str(uuid.uuid4())))
            elif cmd.kind == "stop":  await client.interrupt()
            elif cmd.kind == "model": await client.set_model(cmd.model)

async def pump(client):                                          # agent -> viewer
    async for m in client.receive_messages():
        if isinstance(m, StreamEvent):        ui.send("delta", m.event)
        elif isinstance(m, AssistantMessage): ui.send("assistant", m.content, m.usage)
        elif isinstance(m, UserMessage):      ui.send("tool_result", m.content)
        elif isinstance(m, SystemMessage) and m.subtype == "init":
            if m.data.get("apiKeySource") != "ANTHROPIC_API_KEY": await refuse(client)
            cfg.last_session = m.data["session_id"]
        elif isinstance(m, ResultMessage):
            ui.send("turn", m.total_cost_usd, m.usage, m.user_message_uuids)
            if (m.total_cost_usd or 0) > cfg.cap: await client.interrupt()

anyio.run(main)
```

## Still to verify by running it

1. `CreateNoWindow` children stay hidden?
2. `alwaysLoad` on a Python SDK-server dict; `priority` key honoured?
3. Session state after `error_max_budget_usd`.
4. Native wheels for cp314, or ship 3.13?
5. rondbg daemon and concurrent requests.
6. Anthropic's answer on an opt-in to one's own Claude login.
