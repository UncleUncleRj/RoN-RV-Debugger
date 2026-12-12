using System.Net;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

public sealed class SetupServiceTests
{
    [Fact]
    public async Task Check_game_parses_setup_check()
    {
        using var rig = new SetupRig();
        string game = rig.Game("Rise of Nations", "no-sbl-pdb", "no-rise2-ini");
        using HostEvents.Subscription events = rig.Context.Events.Subscribe();

        JsonElement report = await rig.Service.CheckGameAsync(game);

        Assert.False(report.GetProperty("ok").GetBoolean());
        Assert.Equal(game, report.GetProperty("game_dir").GetString());
        Assert.Equal("argument", report.GetProperty("found_by").GetString());
        Assert.Equal(new[] { "no-sbl-pdb", "no-rise2-ini" },
            report.GetProperty("problems").EnumerateArray().Select(p => p.GetProperty("code").GetString()));
        Assert.Contains("Zoë", report.GetProperty("user_dir").GetString());

        JsonElement call = Assert.Single(rig.Calls());
        Assert.Equal(new[] { "--json", "--game", game }, call.GetProperty("argv").EnumerateArray().Select(a => a.GetString()));
        Assert.True(call.GetProperty("safe_path").GetBoolean(), "-P");
        Assert.True(call.GetProperty("ignore_environment").GetBoolean(), "-E");
        JsonElement env = call.GetProperty("env");
        Assert.Equal(rig.Context.StateDir, env.GetProperty("RVDBG_STATE").GetString());
        Assert.Equal("1", env.GetProperty("RVDBG_APP").GetString());
        Assert.Equal(HostContext.Version, env.GetProperty("RVDBG_VERSION").GetString());
        Assert.Equal(Path.Combine(rig.Context.StateDir, "tmp"), env.GetProperty("TEMP").GetString());

        JsonElement evt = (await Frames.ReadUntilAsync(events.Reader, IsSetupWith("game"), TimeSpan.FromSeconds(5))).Last();
        Assert.Equal(game, evt.GetProperty("game").GetProperty("game_dir").GetString());

        JsonElement missing = await rig.Service.CheckGameAsync(rig.Dir.PathOf("no such folder"));
        Assert.Equal("no-game", Assert.Single(missing.GetProperty("problems").EnumerateArray()).GetProperty("code").GetString());
    }

    [Fact]
    public async Task Check_without_a_folder_uses_the_saved_one_else_finds_it()
    {
        using var rig = new SetupRig(new { default_game = @"D:\Steam\steamapps\common\Rise of Nations" });
        JsonElement found = await rig.Service.CheckGameAsync(null);
        Assert.Equal("steam-default", found.GetProperty("found_by").GetString());

        if (Environment.GetEnvironmentVariable("RON_DIR") is { Length: > 0 }) return; // RON_DIR comes before the setting
        string saved = rig.Game();
        rig.Context.Settings.GameDir = saved;
        JsonElement report = await rig.Service.CheckGameAsync(null);
        Assert.True(report.GetProperty("ok").GetBoolean());
        Assert.Equal(saved, report.GetProperty("game_dir").GetString());
    }

    [Fact]
    public async Task Warm_publishes_progress()
    {
        using var rig = new SetupRig();
        await rig.Service.CheckGameAsync(rig.Game());
        using HostEvents.Subscription events = rig.Context.Events.Subscribe();

        await rig.Service.WarmAsync().WaitAsync(TimeSpan.FromSeconds(30));

        List<JsonElement> warm = (await Frames.ReadUntilAsync(events.Reader,
                e => IsSetupWith("warm")(e) && e.GetProperty("warm").GetProperty("state").GetString() != "running",
                TimeSpan.FromSeconds(5)))
            .Where(IsSetupWith("warm")).Select(e => e.GetProperty("warm")).ToList();
        Assert.True(warm.Count >= 2, string.Join(" ", warm));
        Assert.All(warm.SkipLast(1), w => Assert.Equal("running", w.GetProperty("state").GetString()));
        Assert.Equal("done", warm[^1].GetProperty("state").GetString());
        Assert.Equal(new[] { "symbols", "types" }, warm.Select(w => w.GetProperty("step").GetString()).Where(s => s is not null).Distinct());
        Assert.False(warm[^1].TryGetProperty("error", out _));

        JsonElement call = rig.Calls().Last();
        Assert.Equal(new[] { "--warm", "--game", rig.Game() }, call.GetProperty("argv").EnumerateArray().Select(a => a.GetString()));
        Assert.Equal("done", Snapshot(await rig.Service.SnapshotAsync()).GetProperty("warm").GetProperty("state").GetString());
    }

    [Fact]
    public async Task Warm_failure_is_reported()
    {
        using var rig = new SetupRig(new { warm_fail = "types" });
        await rig.Service.CheckGameAsync(rig.Game());

        await rig.Service.WarmAsync().WaitAsync(TimeSpan.FromSeconds(30));

        JsonElement warm = Snapshot(await rig.Service.SnapshotAsync()).GetProperty("warm");
        Assert.Equal("failed", warm.GetProperty("state").GetString());
        Assert.Contains("fake types failure", warm.GetProperty("error").GetString());
    }

    [Fact]
    public async Task Warm_needs_a_game_that_passed()
    {
        using var rig = new SetupRig();
        Assert.Throws<SetupConflictException>(() => { _ = rig.Service.WarmAsync(); });
        await rig.Service.CheckGameAsync(rig.Game("Rise of Nations", "no-sbl-map"));
        Assert.Throws<SetupConflictException>(() => { _ = rig.Service.WarmAsync(); });
    }

    [Fact]
    public async Task Snapshot_has_the_C7_shape()
    {
        using var rig = new SetupRig();
        JsonElement s = Snapshot(await rig.Service.SnapshotAsync());

        Assert.Equal(new[] { "game", "warm", "claude", "workspace", "done" }, s.EnumerateObject().Select(p => p.Name));
        Assert.Equal(JsonValueKind.Null, s.GetProperty("game").ValueKind);
        Assert.Equal("""{"state":"idle","step":null}""", s.GetProperty("warm").GetRawText());
        Assert.Equal(SetupRig.FoundClaude.Path, s.GetProperty("claude").GetProperty("path").GetString());
        Assert.Equal("2.1.333", s.GetProperty("claude").GetProperty("version").GetString());
        Assert.Equal("local-bin", s.GetProperty("claude").GetProperty("foundBy").GetString());
        Assert.Equal(rig.Context.DefaultWorkspaceDir, s.GetProperty("workspace").GetProperty("dir").GetString());
        Assert.Equal("missing", s.GetProperty("workspace").GetProperty("state").GetString());
        Assert.False(s.GetProperty("done").GetBoolean());

        await rig.Service.SnapshotAsync();
        Assert.Equal(1, rig.Detections); // detected once, then remembered
    }

    [Fact]
    public async Task Workspace_goes_to_the_default_or_the_chosen_folder()
    {
        using var rig = new SetupRig();
        WorkspaceInfo first = rig.Service.WriteWorkspace(null);
        Assert.Equal(new WorkspaceInfo(rig.Context.DefaultWorkspaceDir, "ok"), first);
        Assert.True(File.Exists(Path.Combine(first.Dir, "CLAUDE.md")));

        string chosen = rig.Dir.PathOf(Path.Combine("D Drive", "Agent Zoë"));
        WorkspaceInfo second = rig.Service.WriteWorkspace(chosen);
        Assert.Equal(new WorkspaceInfo(chosen, "ok"), second);
        Assert.Equal(chosen, Snapshot(await rig.Service.SnapshotAsync()).GetProperty("workspace").GetProperty("dir").GetString());
        Assert.Null(rig.Context.Settings.WorkspaceDir); // saved by finish, not before
    }

    [Fact]
    public async Task Finish_saves_the_settings()
    {
        using var rig = new SetupRig();
        string game = rig.Game();
        await rig.Service.CheckGameAsync(game);
        WorkspaceInfo ws = rig.Service.WriteWorkspace(null);

        await rig.Service.FinishAsync();

        AppSettings saved = AppSettings.Load(rig.Home);
        Assert.True(saved.SetupDone);
        Assert.Equal(game, saved.GameDir);
        Assert.Equal(ws.Dir, saved.WorkspaceDir);
        Assert.True(Snapshot(await rig.Service.SnapshotAsync()).GetProperty("done").GetBoolean());
    }

    [Fact]
    public async Task Finish_with_another_game_folder_asks_before_ending_a_running_game()
    {
        using var rig = new SetupRig();
        await using EngineHost engine = EngineHost.Owned(rig.Context, null,
            () => FakeEngine.Info(rig.Dir, new Dictionary<string, string> { ["FAKE_ENGINE_GAME"] = "1" }));
        engine.Start();
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(20));
        string game = rig.Game();
        await rig.Service.CheckGameAsync(game);
        rig.Service.WriteWorkspace(null);
        using HostEvents.Subscription events = rig.Context.Events.Subscribe();

        // No answer yet: refused, nothing saved, the engine (and its game) untouched.
        var asked = await Assert.ThrowsAsync<SetupGameRunningException>(() => rig.Service.FinishAsync());
        Assert.Equal(SetupGameRunningException.Question, asked.Message);
        Assert.False(AppSettings.Load(rig.Home).SetupDone);
        Assert.Null(rig.Context.Settings.GameDir);
        Assert.Equal("running", engine.State.State);

        // The person said to end it: saved, and the engine restarts without taking a standalone rondbg's slot.
        await rig.Service.FinishAsync(endGame: true);
        Assert.Equal(game, AppSettings.Load(rig.Home).GameDir);
        await Frames.ReadUntilAsync(events.Reader,
            e => e.GetProperty("type").GetString() == "engine" && e.GetProperty("state").GetString() == "starting",
            TimeSpan.FromSeconds(30));
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(20));
        Assert.Equal("0", FakeEngine.RecordedEnvironment(Path.Combine(rig.Dir.Root, "state"))
            .GetProperty("env").GetProperty("RVDBG_TAKE_OVER").GetString());
        await engine.StopAsync();
    }

    [Fact]
    public async Task Finish_with_the_same_game_folder_does_not_ask()
    {
        using var rig = new SetupRig();
        string game = rig.Game();
        rig.Context.Settings.GameDir = game;
        await using EngineHost engine = EngineHost.Owned(rig.Context, null,
            () => FakeEngine.Info(rig.Dir, new Dictionary<string, string> { ["FAKE_ENGINE_GAME"] = "1" }));
        engine.Start();
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(20));
        await rig.Service.CheckGameAsync(game);
        rig.Service.WriteWorkspace(null);

        await rig.Service.FinishAsync();

        Assert.True(AppSettings.Load(rig.Home).SetupDone);
        Assert.Equal("running", engine.State.State);
        await engine.StopAsync();
    }

    [Fact]
    public async Task Finish_route_answers_409_game_running_then_ends_it_on_end_game()
    {
        using var host = new SetupHost();
        await using EngineHost engine = EngineHost.Owned(host.Rig.Context, null,
            () => FakeEngine.Info(host.Rig.Dir, new Dictionary<string, string> { ["FAKE_ENGINE_GAME"] = "1" }));
        engine.Start();
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(20));
        await host.CallAsync(HttpMethod.Post, "/host/setup/game", JsonSerializer.Serialize(new { dir = host.Rig.Game() }));
        await host.CallAsync(HttpMethod.Post, "/host/setup/workspace", """{"dir":null}""");

        (HttpStatusCode status, JsonElement body) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", "{}");
        Assert.Equal(HttpStatusCode.Conflict, status);
        Assert.True(body.GetProperty("game_running").GetBoolean());
        Assert.Equal(SetupGameRunningException.Question, body.GetProperty("error").GetString());
        Assert.False(host.Rig.Context.Settings.SetupDone);

        (status, body) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", """{"end_game":true}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.True(host.Rig.Context.Settings.SetupDone);
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(30));
        await engine.StopAsync();
    }

    [Fact]
    public async Task Finish_requires_game_ok_and_workspace()
    {
        using var host = new SetupHost();

        (HttpStatusCode status, JsonElement body) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", "{}");
        Assert.Equal(HttpStatusCode.Conflict, status);
        Assert.Contains("game", body.GetProperty("error").GetString());

        await host.CallAsync(HttpMethod.Post, "/host/setup/game", JsonSerializer.Serialize(new { dir = host.Rig.Game() }));
        (status, body) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", "{}");
        Assert.Equal(HttpStatusCode.Conflict, status);
        Assert.Contains("workspace", body.GetProperty("error").GetString());

        await host.CallAsync(HttpMethod.Post, "/host/setup/workspace", """{"dir":null}""");
        (status, body) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", "{}");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal("""{"ok":true}""", body.GetRawText());
        Assert.True(host.Rig.Context.Settings.SetupDone);
    }

    [Fact]
    public async Task Install_runs_the_installer_in_the_terminal_then_looks_again()
    {
        using var rig = new SetupRig(installer: () => TestSpecs.Cmd("/c", "echo installing && exit 0"));
        rig.Claude = null;
        Assert.Equal(JsonValueKind.Null, Snapshot(await rig.Service.SnapshotAsync()).GetProperty("claude").ValueKind);
        using HostEvents.Subscription events = rig.Context.Events.Subscribe();
        rig.Claude = SetupRig.FoundClaude; // the installer put it there

        await rig.Service.InstallClaudeAsync();

        List<JsonElement> seen = await Frames.ReadUntilAsync(events.Reader, IsSetupWith("claude"), TimeSpan.FromSeconds(20));
        Assert.Contains(seen, e => e.GetProperty("type").GetString() == "agent" && e.GetProperty("kind").GetString() == "installer");
        Assert.Equal(SetupRig.FoundClaude.Path, seen[^1].GetProperty("claude").GetProperty("path").GetString());
        Assert.Equal("exited", rig.Terminal.State().State);
    }

    [Fact]
    public async Task Install_while_a_session_runs_is_refused()
    {
        using var rig = new SetupRig();
        await rig.Terminal.StartAsync(TestSpecs.Cmd("/k"), "agent");
        await Assert.ThrowsAsync<TerminalBusyException>(rig.Service.InstallClaudeAsync);
    }

    [Fact]
    public void Default_workspace_is_in_Documents()
    {
        Assert.Equal(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "RoN-RV-Debugger"),
            SetupService.DefaultWorkspace());
    }

    internal static Func<JsonElement, bool> IsSetupWith(string key) =>
        e => e.GetProperty("type").GetString() == "setup" && e.TryGetProperty(key, out _);

    internal static JsonElement Snapshot(object snapshot) =>
        TestJson.Parse(JsonSerializer.Serialize(snapshot, snapshot.GetType(), new JsonSerializerOptions(JsonSerializerDefaults.Web)));
}
