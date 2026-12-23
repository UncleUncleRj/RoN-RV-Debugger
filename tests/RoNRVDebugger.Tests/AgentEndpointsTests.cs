using System.Net;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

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
            "--model", "haiku",
            "--effort", "medium",
            prompt
        ], Argv.Split("claude " + argsLine).Skip(1));
        Assert.Equal($"1|{setup.Context.StateDir}|{HostContext.Version}|1|false", Frames.LineAfter(text, "ENV:"));
        Assert.Equal(prompt, File.ReadAllText(Path.Combine(claudeDir, "kickstart.txt")));
        Assert.True(File.Exists(Path.Combine(claudeDir, "mcp.json")));
        Assert.True(File.Exists(Path.Combine(claudeDir, "session-settings.json")));
        Assert.Equal(setup.Workspace, Frames.LineAfter(text, "CWD:"));
    }

    /// <summary>The prompt that names the player's model gets the one picked in the window ("default" as its alias).</summary>
    [Theory]
    [InlineData("sonnet", "sonnet")]
    [InlineData("default", "opus")]
    public async Task Start_puts_the_picked_model_into_the_prompt(string setting, string named)
    {
        using var setup = new AgentSetup();
        File.WriteAllText(setup.Dir.PathOf(@"agent\templates\kickstart.txt"), "Start ron-player with model {{MODEL}}.");
        setup.Context.Settings.AgentModel = setting;
        var hub = new TerminalHub(setup.Context.Events, () => "isolated");

        (int status, _) = await AgentEndpoints.StartAgentAsync(setup.Context, hub, false, _ => setup.Claude);
        await hub.StopAsync().WaitAsync(Wait);

        Assert.Equal(200, status);
        Assert.Equal($"Start ron-player with model {named}.", File.ReadAllText(Path.Combine(setup.Home, "claude", "kickstart.txt")));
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
