using System.ComponentModel;
using System.Net;
using System.Net.WebSockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;

namespace RoNRVDebugger.Tests;

/// <summary>The ConPTY session and its scrollback. The only program these tests start is cmd.exe.</summary>
public class TerminalSessionTests
{
    private static readonly TimeSpan Wait = TimeSpan.FromSeconds(10);

    [Fact]
    public async Task Echo_round_trip()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/c", "echo", "rvdbg-ok"), 120, 30, output.Add);
        Assert.True(session.Pid > 0);
        int code = await session.Completion.WaitAsync(Wait);
        Assert.Equal(0, code);
        Assert.Contains("rvdbg-ok", output.Text);
    }

    [Fact]
    public async Task Input_reaches_the_child_and_the_exit_code_comes_back()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 120, 30, output.Add);
        session.Write("set /a 40000+2345\r");
        await output.WaitForAsync("42345", Wait);
        session.Write("exit 7\r");
        Assert.Equal(7, await session.Completion.WaitAsync(Wait));
    }

    [Fact]
    public async Task Environment_is_added_to_and_an_empty_value_removes()
    {
        string removed = "RVDBG_TEST_GONE_" + Guid.NewGuid().ToString("N")[..8];
        Environment.SetEnvironmentVariable(removed, "still-here");
        try
        {
            var env = new Dictionary<string, string> { ["RVDBG_TEST_ADDED"] = "Zoë-value", [removed] = "" };
            LaunchSpec spec = TestSpecs.Cmd("/d", "/c", $"echo [%RVDBG_TEST_ADDED%] [%{removed}%]") with { Env = env };
            var output = new OutputCollector();
            await using TerminalSession session = TerminalSession.Start(spec, 200, 30, output.Add);
            Assert.Equal(0, await session.Completion.WaitAsync(Wait));
            Assert.Contains("[Zoë-value]", output.Text);
            Assert.Contains($"[%{removed}%]", output.Text);
            Assert.DoesNotContain("still-here", output.Text);
        }
        finally
        {
            Environment.SetEnvironmentVariable(removed, null);
        }
    }

    [Fact]
    public async Task Resize_does_not_throw()
    {
        var output = new OutputCollector();
        TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 80, 25, output.Add);
        session.Resize(100, 40);
        session.Resize(1, 1);
        session.Resize(0, -5);
        session.Resize(100_000, 100_000);
        session.Write("exit\r");
        Assert.Equal(0, await session.Completion.WaitAsync(Wait));
        session.Resize(90, 30); // after the end
        await session.DisposeAsync();
        session.Resize(90, 30); // after dispose
        session.Write("ignored");
    }

    [Fact]
    public async Task Stop_ends_a_running_session()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 80, 25, output.Add);
        await session.StopAsync().WaitAsync(Wait);
        Assert.True(session.Completion.IsCompleted);
    }

    [Fact]
    public void A_missing_program_throws()
    {
        var spec = new LaunchSpec(@"C:\nowhere\no-such-program.exe", [], new Dictionary<string, string>(), Path.GetTempPath());
        Assert.Throws<Win32Exception>(() => TerminalSession.Start(spec, 80, 25, _ => { }));
    }

    [Fact]
    public void Scrollback_caps_at_256k()
    {
        var ring = new ScrollbackRing(TerminalHub.ScrollbackBytes);
        Assert.Equal(256 * 1024, TerminalHub.ScrollbackBytes);
        string chunk = new string('x', 999) + "\n";
        for (int i = 0; i < 300; i++) ring.Append(chunk);
        ring.Append("THE-END");
        string text = ring.Text();
        Assert.Equal(256 * 1024, Encoding.UTF8.GetByteCount(text));
        Assert.EndsWith("xx\nTHE-END", text);

        var wide = new ScrollbackRing(1000);
        for (int i = 0; i < 300; i++) wide.Append("ëë😀");
        string kept = wide.Text();
        Assert.True(Encoding.UTF8.GetByteCount(kept) <= 1000);
        Assert.True(Encoding.UTF8.GetByteCount(kept) > 990);
        Assert.Equal(kept, Encoding.UTF8.GetString(Encoding.UTF8.GetBytes(kept))); // no broken surrogate pair
        Assert.EndsWith("ëë😀", kept);

        wide.Clear();
        Assert.Equal("", wide.Text());
    }
}

/// <summary>The hub: one session at a time, the C8 state, the frames for the terminal WebSocket, no job object.</summary>
public class TerminalHubTests
{
    private static readonly TimeSpan Wait = TimeSpan.FromSeconds(10);

    [Fact]
    public async Task One_session_at_a_time_and_its_state()
    {
        var events = new HostEvents();
        using HostEvents.Subscription published = events.Subscribe();
        var hub = new TerminalHub(events, () => "own");
        Assert.Equal("none", hub.State().State);
        Assert.Equal("own", hub.State().Mode);

        AgentState running = await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        Assert.Equal("running", running.State);
        Assert.Equal("installer", running.Kind);
        Assert.True(running.Pid > 0);
        Assert.NotNull(running.StartedAt);
        Assert.Null(running.Claude);

        var busy = await Assert.ThrowsAsync<TerminalBusyException>(() => hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "no"), "agent"));
        Assert.Equal("a terminal session is running", busy.Message);

        AgentState stopped = await hub.StopAsync().WaitAsync(Wait);
        Assert.Equal("exited", stopped.State);
        Assert.Equal(running.Pid, stopped.Pid);
        Assert.NotNull(stopped.ExitCode);

        List<JsonElement> agentEvents = await Frames.ReadUntilAsync(published.Reader,
            e => e.GetProperty("type").GetString() == "agent" && e.GetProperty("state").GetString() == "exited", Wait);
        JsonElement first = agentEvents.First(e => e.GetProperty("type").GetString() == "agent");
        Assert.Equal("running", first.GetProperty("state").GetString());
        Assert.Equal("installer", first.GetProperty("kind").GetString());
        Assert.Equal("own", first.GetProperty("mode").GetString());

        // A new session may start once the last one ended.
        AgentState again = await hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "again"), "agent", new AgentClaude(@"C:\x\claude.exe", "1.2.3"));
        Assert.Equal("agent", again.Kind);
        Assert.Equal("1.2.3", again.Claude?.Version);
        await hub.StopAsync().WaitAsync(Wait);
    }

    [Fact]
    public async Task Clients_get_hello_scrollback_live_output_and_exit()
    {
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        using TerminalHub.Client early = hub.Connect();
        List<JsonElement> hello = await Frames.ReadUntilAsync(early.Frames, f => f.GetProperty("type").GetString() == "hello", Wait);
        Assert.Single(hello);
        Assert.Equal("none", hello[0].GetProperty("state").GetProperty("state").GetString());

        await hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "rvdbg-ok"), "installer");
        List<JsonElement> live = await Frames.ReadUntilAsync(early.Frames, f => f.GetProperty("type").GetString() == "exit", Wait);
        Assert.Contains("rvdbg-ok", Frames.Output(live));
        Assert.Equal(0, live[^1].GetProperty("code").GetInt32());

        using TerminalHub.Client late = hub.Connect();
        Assert.True(late.Frames.TryRead(out string? helloText));
        JsonElement lateHello = TestJson.Parse(helloText!);
        Assert.Equal("hello", lateHello.GetProperty("type").GetString());
        Assert.Equal("exited", lateHello.GetProperty("state").GetProperty("state").GetString());
        Assert.True(late.Frames.TryRead(out string? replay));
        JsonElement scrollback = TestJson.Parse(replay!);
        Assert.Equal("output", scrollback.GetProperty("type").GetString());
        Assert.Contains("rvdbg-ok", scrollback.GetProperty("data").GetString());
    }

    [Fact]
    public async Task Input_and_resize_go_to_the_running_session()
    {
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        hub.Input("nobody listens\r");
        hub.Resize(100, 30);
        using TerminalHub.Client client = hub.Connect();
        await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        hub.Resize(132, 43);
        hub.Input("set /a 40000+2345\r");
        await Frames.ReadUntilAsync(client.Frames, f => Frames.Output([f]).Contains("42345"), Wait);
        hub.Input("exit 3\r");
        List<JsonElement> end = await Frames.ReadUntilAsync(client.Frames, f => f.GetProperty("type").GetString() == "exit", Wait);
        Assert.Equal(3, end[^1].GetProperty("code").GetInt32());
        Assert.Equal(3, hub.State().ExitCode);
    }

    [Fact]
    public async Task The_session_process_joins_no_job_of_the_program()
    {
        // Programs Claude Code opens (a browser for /login) must outlive the program, so the terminal's process stays out of
        // the kill-on-close job: it is in a job only when this test process is (and then only through inheritance).
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        AgentState state = await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        IntPtr child = Native.OpenProcess(Native.ProcessQueryLimitedInformation, false, state.Pid!.Value);
        Assert.NotEqual(IntPtr.Zero, child);
        try
        {
            Assert.True(Native.IsProcessInJob(child, IntPtr.Zero, out bool childInJob));
            Assert.True(Native.IsProcessInJob(Native.GetCurrentProcess(), IntPtr.Zero, out bool selfInJob));
            Assert.Equal(selfInJob, childInJob);
        }
        finally
        {
            Native.CloseHandle(child);
            await hub.StopAsync().WaitAsync(Wait);
        }
    }

    private static class Native
    {
        public const uint ProcessQueryLimitedInformation = 0x1000;
        [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
        [DllImport("kernel32.dll")] public static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
        [DllImport("kernel32.dll")] public static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr handle);
    }
}

/// <summary>GET /host/agent, POST /host/agent/start and the terminal WebSocket.</summary>
public class AgentEndpointsTests
{
    private static readonly TimeSpan Wait = TimeSpan.FromSeconds(15);
    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);

    [Fact]
    public async Task Agent_state_is_none_before_any_start()
    {
        using var host = new TestHost();
        JsonElement agent = await host.JsonAsync(HttpMethod.Get, "/host/agent");
        Assert.Equal("none", agent.GetProperty("state").GetString());
        Assert.Equal("isolated", agent.GetProperty("mode").GetString());
        Assert.Equal(JsonValueKind.Null, agent.GetProperty("pid").ValueKind);
        JsonElement info = await host.JsonAsync(HttpMethod.Get, "/host/info");
        Assert.Equal("none", info.GetProperty("agent").GetProperty("state").GetString());
    }

    [Fact]
    public async Task Stop_without_a_session_answers_the_state()
    {
        using var host = new TestHost();
        JsonElement agent = await host.JsonAsync(HttpMethod.Post, "/host/agent/stop", "{}");
        Assert.Equal("none", agent.GetProperty("state").GetString());
    }

    [Fact]
    public async Task Start_rejects_a_body_that_is_not_json()
    {
        using var host = new TestHost();
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/agent/start", "{nope"));
    }

    [Fact]
    public async Task Terminal_websocket_says_hello()
    {
        using var host = new TestHost();
        using var socket = new ClientWebSocket();
        socket.Options.SetRequestHeader("Cookie", $"{HostServer.CookieName}={host.Server.Token}");
        await socket.ConnectAsync(new Uri($"ws://127.0.0.1:{host.Server.Port}/host/term"), CancellationToken.None);
        var buffer = new byte[64 * 1024];
        WebSocketReceiveResult received = await socket.ReceiveAsync(buffer, CancellationToken.None).WaitAsync(Wait);
        JsonElement hello = TestJson.Parse(Encoding.UTF8.GetString(buffer, 0, received.Count));
        Assert.Equal("hello", hello.GetProperty("type").GetString());
        Assert.Equal("none", hello.GetProperty("state").GetProperty("state").GetString());
        await socket.SendAsync(Encoding.UTF8.GetBytes("{\"type\":\"resize\",\"cols\":100,\"rows\":30}"), WebSocketMessageType.Text, true, CancellationToken.None);
        await socket.CloseAsync(WebSocketCloseStatus.NormalClosure, "done", CancellationToken.None).WaitAsync(Wait);
    }

    [Fact]
    public async Task Terminal_websocket_needs_the_cookie()
    {
        using var host = new TestHost();
        using var socket = new ClientWebSocket();
        await Assert.ThrowsAsync<WebSocketException>(() =>
            socket.ConnectAsync(new Uri($"ws://127.0.0.1:{host.Server.Port}/host/term"), CancellationToken.None));
    }

    [Fact]
    public async Task Terminal_route_refuses_plain_http()
    {
        using var host = new TestHost();
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Get, "/host/term"));
    }

    [Fact]
    public async Task Start_without_claude_offers_install()
    {
        using var setup = new AgentSetup();
        var hub = new TerminalHub(setup.Context.Events, () => "isolated");
        (int status, object body) = await AgentEndpoints.StartAgentAsync(setup.Context, hub, false, _ => null);
        Assert.Equal(404, status);
        JsonElement json = TestJson.Parse(JsonSerializer.Serialize(body, Web));
        Assert.Equal("Claude Code not found", json.GetProperty("error").GetString());
        Assert.True(json.GetProperty("install").GetBoolean());
    }

    [Fact]
    public async Task Start_without_a_workspace_says_finish_setup()
    {
        using var setup = new AgentSetup();
        setup.Context.Settings.WorkspaceDir = null;
        var hub = new TerminalHub(setup.Context.Events, () => "isolated");
        (int status, object body) = await AgentEndpoints.StartAgentAsync(setup.Context, hub, false, _ => setup.Claude);
        Assert.Equal(409, status);
        Assert.Contains("setup", JsonSerializer.Serialize(body, Web));
    }

    [Fact]
    public async Task Start_while_a_session_runs_is_409()
    {
        using var setup = new AgentSetup();
        var hub = new TerminalHub(setup.Context.Events, () => "isolated");
        await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        try
        {
            (int status, object body) = await AgentEndpoints.StartAgentAsync(setup.Context, hub, false, _ => setup.Claude);
            Assert.Equal(409, status);
            Assert.Equal("a terminal session is running", TestJson.Parse(JsonSerializer.Serialize(body, Web)).GetProperty("error").GetString());
        }
        finally
        {
            await hub.StopAsync().WaitAsync(Wait);
        }
    }

    /// <summary>
    /// The whole start with an npm-style claude.cmd that only prints what it was given: the session files are rendered, the
    /// launch goes through cmd.exe /d /s /c, and the arguments (paths with spaces and ë, a prompt full of cmd's special
    /// characters) and the environment arrive intact.
    /// </summary>
    [Fact]
    public async Task Start_runs_a_cmd_shim_with_the_arguments_intact()
    {
        using var setup = new AgentSetup();
        var hub = new TerminalHub(setup.Context.Events, () => "isolated");
        hub.Resize(2000, 50); // no wrapping of the long line
        using TerminalHub.Client client = hub.Connect();

        (int status, object body) = await AgentEndpoints.StartAgentAsync(setup.Context, hub, false, _ => setup.Claude);
        Assert.Equal(200, status);
        var state = Assert.IsType<AgentState>(body);
        Assert.Equal("running", state.State);
        Assert.Equal("agent", state.Kind);
        Assert.Equal("isolated", state.Mode);
        Assert.Equal(setup.Claude.Path, state.Claude?.Path);
        Assert.Equal("9.9.9", state.Claude?.Version);

        List<JsonElement> frames = await Frames.ReadUntilAsync(client.Frames, f => f.GetProperty("type").GetString() == "exit", Wait);
        Assert.Equal(0, frames[^1].GetProperty("code").GetInt32());
        string text = Frames.Plain(Frames.Output(frames));
        string argsLine = Frames.LineAfter(text, "ARGS:");
        string claudeDir = Path.Combine(setup.Home, "claude");
        string prompt = SessionTemplates.KickstartText.Replace("{{WORKSPACE}}", setup.Workspace);
        Assert.Equal(
        [
            "--setting-sources", "project,local", "--strict-mcp-config",
            "--mcp-config", Path.Combine(claudeDir, "mcp.json"),
            "--settings", Path.Combine(claudeDir, "session-settings.json"),
            "--name", "RoN-RV-Debugger",
            "--model", "opus",
            "--effort", "medium",
            prompt
        ], Argv.Split("claude " + argsLine).Skip(1));
        Assert.Equal($"1|{setup.Context.StateDir}|{HostContext.Version}|1|false", Frames.LineAfter(text, "ENV:"));
        Assert.Equal(prompt, File.ReadAllText(Path.Combine(claudeDir, "kickstart.txt")));
        Assert.True(File.Exists(Path.Combine(claudeDir, "mcp.json")));
        Assert.True(File.Exists(Path.Combine(claudeDir, "session-settings.json")));
        Assert.Equal(setup.Workspace, Frames.LineAfter(text, "CWD:"));
    }

    /// <summary>A host context over a temporary home with session templates, a workspace, and a fake claude.cmd.</summary>
    private sealed class AgentSetup : IDisposable
    {
        public AgentSetup()
        {
            string agent = SessionTemplates.Make(Dir.Folder("agent"));
            Home = Dir.PathOf(@"Zoë home\RoN-RV-Debugger");
            Workspace = Dir.Folder(@"Zoë docs\RoN-RV-Debugger");
            string shim = Path.Combine(Dir.Folder(@"Zoë npm\npm"), "claude.cmd");
            File.WriteAllText(shim,
                "@echo off\r\n" +
                "echo ARGS:%*\r\n" +
                "echo ENV:%RVDBG_APP%^|%RVDBG_STATE%^|%RVDBG_VERSION%^|%CLAUDE_CODE_DISABLE_AUTO_MEMORY%^|%ENABLE_CLAUDEAI_MCP_SERVERS%\r\n" +
                "echo CWD:%CD%\r\n");
            Claude = new ClaudeInfo(shim, "9.9.9", "npm");
            var runtime = new RuntimePaths(@"C:\py\python.exe", Dir.Folder("engine"), Dir.Folder("ui"), agent, Dir.PathOf("notices"), "dev");
            Context = new HostContext(Home, AppSettings.Load(Home), new HostEvents(), runtime);
            Context.Settings.WorkspaceDir = Workspace;
        }

        public TempDir Dir { get; } = new();
        public string Home { get; }
        public string Workspace { get; }
        public ClaudeInfo Claude { get; }
        public HostContext Context { get; }

        public void Dispose() => Dir.Dispose();
    }
}
