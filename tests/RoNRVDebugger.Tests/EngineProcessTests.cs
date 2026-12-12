using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace RoNRVDebugger.Tests;

public sealed class EngineProcessTests
{
    private static readonly TimeSpan StartWithin = TimeSpan.FromSeconds(10);

    [Fact]
    public async Task Starts_waits_for_port_file_and_reports_running()
    {
        using var dir = new TempDir();
        HostContext ctx = FakeEngine.Context(dir);
        ctx.Settings.AutoPlay = false;
        using var job = new JobObject();
        await using var engine = new EngineProcess(job);
        var seen = new List<EngineState>();
        engine.StateChanged += state => { lock (seen) seen.Add(state); };

        EngineStartInfo info = EngineStartInfo.FromSettings(ctx) with { DaemonScript = FakeEngine.Script, StartTimeout = StartWithin };
        engine.Start(info);
        Assert.Equal("starting", engine.State.State);
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);

        lock (seen) Assert.Equal(["starting", "running"], seen.Select(state => state.State));
        Assert.Null(engine.State.Error);
        Assert.Equal(engine.Pid, engine.PortFile!.Pid);
        Assert.Equal(info.Secret, engine.HttpTarget!.Secret);
        Assert.Equal(new Uri($"http://127.0.0.1:{engine.PortFile.HttpPort}/"), engine.HttpTarget.BaseAddress);

        // Every app-mode variable, from the settings and the context.
        JsonElement recorded = FakeEngine.RecordedEnvironment(ctx.StateDir);
        JsonElement env = recorded.GetProperty("env");
        string Var(string name) => env.GetProperty(name).GetString()!;
        Assert.Equal("1", Var("RVDBG_APP"));
        Assert.Equal(ctx.StateDir, Var("RVDBG_STATE"));
        Assert.Equal(ctx.Settings.GameDir, Var("RON_DIR"));
        Assert.Equal("0", Var("RVDBG_HTTP_PORT"));
        Assert.Matches("^[0-9a-f]{32}$", Var("RVDBG_HTTP_SECRET"));
        Assert.Equal(info.Secret, Var("RVDBG_HTTP_SECRET"));
        Assert.Equal("0", Var("RVDBG_AUTO_PLAY"));
        Assert.Equal("0", Var("RVDBG_TAKE_OVER"));
        Assert.Equal("online", Var("RVDBG_ATLAS"));
        Assert.Equal(ctx.ShotsDir, Var("RVDBG_USER_SHOTS"));
        Assert.Equal(SourceTree.ProjectVersion(), Var("RVDBG_VERSION"));
        long started = long.Parse(Var("RVDBG_PROGRAM_STARTED"), System.Globalization.CultureInfo.InvariantCulture);
        Assert.InRange(started, DateTimeOffset.UtcNow.ToUnixTimeSeconds() - 86400, DateTimeOffset.UtcNow.ToUnixTimeSeconds());
        Assert.Equal(info.ProgramStarted, started);
        Assert.Equal(Path.Combine(ctx.StateDir, "tmp"), Var("TEMP"));
        Assert.Equal(Path.Combine(ctx.StateDir, "tmp"), Var("TMP"));
        Assert.True(Directory.Exists(Path.Combine(ctx.StateDir, "tmp")));
        // <python> -P -E <script>, in the engine folder.
        Assert.True(recorded.GetProperty("safe_path").GetBoolean());
        Assert.Equal(1, recorded.GetProperty("ignore_environment").GetInt32());
        Assert.Equal(Path.GetDirectoryName(FakeEngine.Script), recorded.GetProperty("cwd").GetString());

        Assert.Throws<InvalidOperationException>(() => engine.Start(info));
    }

    [Fact]
    public void Settings_without_a_game_folder_cannot_start()
    {
        using var dir = new TempDir();
        HostContext ctx = FakeEngine.Context(dir);
        ctx.Settings.GameDir = null;

        var error = Assert.Throws<InvalidOperationException>(() => EngineStartInfo.FromSettings(ctx));
        Assert.Contains("game folder", error.Message);
    }

    [Fact]
    public async Task Reports_failed_when_child_exits()
    {
        using var dir = new TempDir();
        await using var engine = new EngineProcess(job: null);
        EngineStartInfo info = FakeEngine.Info(dir);
        engine.Start(info);
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);
        int pid = engine.Pid!.Value;

        using (Process child = Process.GetProcessById(pid)) child.Kill();
        await FakeEngine.WaitForAsync(() => engine.State, "failed", TimeSpan.FromSeconds(2));

        Assert.Matches(new Regex(@"^engine exited \(code -?\d+\)$"), engine.State.Error);
        Assert.Null(engine.HttpTarget);
        Assert.Null(engine.PortFile);
        // The dead engine's port file goes, so clients say the engine is not running.
        Assert.False(File.Exists(Path.Combine(info.StateDir, "port.json")));
    }

    [Fact]
    public async Task A_start_that_says_why_it_ends_shows_that_sentence()
    {
        using var dir = new TempDir();
        string script = dir.PathOf("busy.py");
        File.WriteAllText(script, "import sys\nprint('error: an older line', file=sys.stderr)\n" +
            "print('error: a standalone rvdbg engine (pid 7) is running a game', file=sys.stderr)\nsys.exit(3)\n");
        await using var engine = new EngineProcess(job: null);
        engine.Start(FakeEngine.Info(dir) with { DaemonScript = script });

        await FakeEngine.WaitForAsync(() => engine.State, "failed", TimeSpan.FromSeconds(5));

        Assert.Equal("a standalone rvdbg engine (pid 7) is running a game", engine.State.Error);
    }

    [Fact]
    public async Task Restart_engine_lets_the_engine_take_over_the_slot()
    {
        using var dir = new TempDir();
        HostContext ctx = FakeEngine.Context(dir);
        await using EngineHost host = EngineHost.Owned(ctx, job: null, () => FakeEngine.Info(dir));
        string Var(string name) =>
            FakeEngine.RecordedEnvironment(Path.Combine(dir.Root, "state")).GetProperty("env").GetProperty(name).GetString()!;

        host.Start();
        await FakeEngine.WaitForAsync(() => host.State, "running", StartWithin);
        Assert.Equal("0", Var("RVDBG_TAKE_OVER"));

        await host.RestartAsync();
        await FakeEngine.WaitForAsync(() => host.State, "running", StartWithin);
        Assert.Equal("1", Var("RVDBG_TAKE_OVER"));
        await host.StopAsync();
    }

    [Fact]
    public async Task Reports_failed_when_the_port_file_never_comes()
    {
        using var dir = new TempDir();
        string script = dir.PathOf("silent.py");
        File.WriteAllText(script, "import time\ntime.sleep(60)\n");
        await using var engine = new EngineProcess(job: null);
        engine.Start(FakeEngine.Info(dir) with { DaemonScript = script, StartTimeout = TimeSpan.FromSeconds(1) });
        int pid = engine.Pid!.Value;

        await FakeEngine.WaitForAsync(() => engine.State, "failed", TimeSpan.FromSeconds(5));

        Assert.Equal("the engine did not start within 1 s", engine.State.Error);
        Assert.True(HasExited(pid));
    }

    [Fact]
    public async Task Stop_sends_shutdown_and_the_engine_exits()
    {
        using var dir = new TempDir();
        await using var engine = new EngineProcess(job: null);
        EngineStartInfo info = FakeEngine.Info(dir);
        engine.Start(info);
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);
        int pid = engine.Pid!.Value;
        var seen = new List<string>();
        engine.StateChanged += state => { lock (seen) seen.Add(state.State); };

        var clock = Stopwatch.StartNew();
        await engine.StopAsync(TimeSpan.FromSeconds(10)).WaitAsync(TimeSpan.FromSeconds(15)); // fails, never hangs

        Assert.True(clock.Elapsed < TimeSpan.FromSeconds(5), $"stopping took {clock.Elapsed}");
        Assert.True(HasExited(pid));
        Assert.Equal("stopped", engine.State.State);
        lock (seen) Assert.Equal(["stopped"], seen);
        // The engine removed its own port file on the way out (shutdown, not a kill).
        Assert.False(File.Exists(Path.Combine(info.StateDir, "port.json")));
    }

    [Fact]
    public async Task Stop_sends_shutdown_then_kills_after_grace()
    {
        using var dir = new TempDir();
        await using var engine = new EngineProcess(job: null);
        engine.Start(FakeEngine.Info(dir, new Dictionary<string, string> { ["FAKE_ENGINE_IGNORE_SHUTDOWN"] = "1" }));
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);
        int pid = engine.Pid!.Value;

        var clock = Stopwatch.StartNew();
        await engine.StopAsync(TimeSpan.FromSeconds(1)).WaitAsync(TimeSpan.FromSeconds(5)); // fails, never hangs

        Assert.True(clock.Elapsed >= TimeSpan.FromSeconds(0.9), $"killed after {clock.Elapsed}, before the grace ran out");
        Assert.True(clock.Elapsed < TimeSpan.FromSeconds(2), $"stopping took {clock.Elapsed}");
        Assert.True(HasExited(pid));
        Assert.Equal("stopped", engine.State.State);
    }

    [Fact]
    public async Task Stop_without_an_engine_does_nothing()
    {
        await using var engine = new EngineProcess(job: null);
        await engine.StopAsync(TimeSpan.FromSeconds(1));
        Assert.Equal(EngineState.Stopped, engine.State);
    }

    [Fact]
    public async Task Job_object_kills_its_children_when_closed()
    {
        using var dir = new TempDir();
        var job = new JobObject();
        await using var engine = new EngineProcess(job);
        engine.Start(FakeEngine.Info(dir));
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);
        int pid = engine.Pid!.Value;

        job.Dispose();

        await FakeEngine.WaitForAsync(() => engine.State, "failed", TimeSpan.FromSeconds(2));
        Assert.True(HasExited(pid));
        job.Dispose(); // a second dispose is harmless
    }

    [Fact]
    public async Task Shutdown_order_stops_terminal_before_engine()
    {
        var calls = new List<string>();
        var order = new ShutdownOrder(
            gameRunning: () => { calls.Add("status"); return Task.FromResult(true); },
            ask: question => { calls.Add("ask: " + question); return true; },
            stopTerminal: () => { calls.Add("terminal stop"); return Task.CompletedTask; },
            stopEngine: () => { calls.Add("engine shutdown"); return Task.CompletedTask; });

        Assert.True(await order.RunAsync());

        Assert.Equal(["status", "ask: A game is running. End it and close RoN-RV-Debugger?", "terminal stop", "engine shutdown"], calls);

        // The stop steps run once, however often they are asked for (the window path and the program's end both ask).
        await order.StopAsync();
        Assert.Equal(4, calls.Count);
    }

    [Fact]
    public async Task Shutdown_order_no_cancels_and_no_game_asks_nothing()
    {
        var calls = new List<string>();
        ShutdownOrder Order(bool game, bool answer) => new(
            gameRunning: () => { calls.Add("status"); return Task.FromResult(game); },
            ask: _ => { calls.Add("ask"); return answer; },
            stopTerminal: () => { calls.Add("terminal stop"); return Task.CompletedTask; },
            stopEngine: () => { calls.Add("engine shutdown"); return Task.CompletedTask; });

        Assert.False(await Order(game: true, answer: false).RunAsync());
        Assert.Equal(["status", "ask"], calls);

        calls.Clear();
        Assert.True(await Order(game: false, answer: false).RunAsync());
        Assert.Equal(["status", "terminal stop", "engine shutdown"], calls);
    }

    [Fact]
    public async Task Shutdown_order_stops_the_engine_even_when_the_terminal_stop_fails()
    {
        var calls = new List<string>();
        var order = new ShutdownOrder(
            gameRunning: () => Task.FromResult(false),
            ask: _ => true,
            stopTerminal: () => throw new InvalidOperationException("terminal broke"),
            stopEngine: () => { calls.Add("engine shutdown"); return Task.CompletedTask; });

        await order.StopAsync();

        Assert.Equal(["engine shutdown"], calls);
    }

    [Fact]
    public async Task Session_end_stops_the_engine_quickly_before_the_terminal_and_once()
    {
        var calls = new List<string>();
        var order = new ShutdownOrder(
            gameRunning: () => Task.FromResult(true),
            ask: _ => throw new InvalidOperationException("nobody is asked when the session ends"),
            stopTerminal: () => { calls.Add("terminal stop"); return Task.CompletedTask; },
            stopEngine: () => { calls.Add("engine shutdown"); return Task.CompletedTask; },
            stopEngineQuick: () => { calls.Add("engine quick shutdown"); return Task.CompletedTask; });
        var session = new SessionEnd(() => Task.FromResult(true), order.EndSessionAsync);

        Assert.True(session.Query());
        session.End();

        Assert.Equal(["engine quick shutdown", "terminal stop"], calls);
        await order.StopAsync(); // the program's own end afterwards: nothing runs twice
        Assert.Equal(2, calls.Count);
    }

    [Fact]
    public void Session_end_query_says_no_game_when_the_engine_does_not_answer()
    {
        var never = new TaskCompletionSource<bool>();
        var session = new SessionEnd(() => never.Task, () => Task.CompletedTask);
        var clock = Stopwatch.StartNew();
        Assert.False(session.Query());
        Assert.True(clock.Elapsed < SessionEnd.QueryWait + TimeSpan.FromSeconds(2));
    }

    [Fact]
    public async Task Stop_for_session_end_sends_a_quick_shutdown()
    {
        using var dir = new TempDir();
        HostContext ctx = FakeEngine.Context(dir);
        await using EngineHost host = EngineHost.Owned(ctx, job: null, () => FakeEngine.Info(dir));
        host.Start();
        await FakeEngine.WaitForAsync(() => host.State, "running", StartWithin);

        await host.StopForSessionEndAsync();

        Assert.Equal("stopped", host.State.State);
        JsonElement args = TestJson.Parse(File.ReadAllText(Path.Combine(dir.Root, "state", "fake_shutdown.json")));
        Assert.True(args.GetProperty("quick").GetBoolean());
    }

    private static bool HasExited(int pid)
    {
        try
        {
            using Process process = Process.GetProcessById(pid);
            return process.WaitForExit(2000);
        }
        catch (ArgumentException)
        {
            return true; // no such process any more
        }
    }
}
