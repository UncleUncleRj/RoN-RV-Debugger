using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// First-run setup before the engine runs: the game check and the cache warm-up through the engine's
/// setup_check.py, Claude Code's detection and installer, the workspace, and finish, which saves the settings
/// and starts the engine. Every change is published as a host event {"type":"setup", &lt;key&gt;: &lt;the value GET
/// /host/setup holds for it&gt;} with key game, warm, claude, workspace or done.
/// </summary>
internal sealed class SetupService
{
    public static readonly TimeSpan CheckTimeout = TimeSpan.FromSeconds(50);
    public static readonly TimeSpan WarmTimeout = TimeSpan.FromMinutes(10);

    /// <summary>How long GET /host/setup waits for the first Claude Code detection; a later answer comes as an event.</summary>
    private static readonly TimeSpan DetectWait = TimeSpan.FromSeconds(8);
    /// <summary>How long Finish waits for the engine to say whether a game runs.</summary>
    private static readonly TimeSpan GameCheckTimeout = TimeSpan.FromSeconds(3);

    private static readonly TimeSpan InstallerPoll = TimeSpan.FromMilliseconds(250);

    private readonly HostContext ctx;
    private readonly TerminalHub terminal;
    private readonly Lock gate = new();
    private JsonElement? game;
    private WarmState warm = WarmState.Idle;
    private Task warming = Task.CompletedTask;
    private ClaudeInfo? claude;
    private Task<ClaudeInfo?>? detecting;
    private string? workspaceDir; // chosen in this setup; finish saves it

    public SetupService(HostContext ctx, TerminalHub terminal)
    {
        this.ctx = ctx;
        this.terminal = terminal;
    }

    /// <summary>&lt;Documents&gt;\RoN-RV-Debugger (the profile's Documents folder when Windows names none).</summary>
    public static string DefaultWorkspace()
    {
        string documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        if (documents.Length == 0)
            documents = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Documents");
        return Path.Combine(documents, "RoN-RV-Debugger");
    }

    /// <summary>
    /// Updates the saved workspace from the template at program start, once setup is done. Problems are
    /// logged; the program starts anyway.
    /// </summary>
    public static void RefreshWorkspace(HostContext ctx)
    {
        if (!ctx.Settings.SetupDone || ctx.Settings.WorkspaceDir is not { } dir) return;
        try
        {
            WorkspaceReport report = WorkspaceWriter.Write(ctx.Runtime.Agent, dir, Values(ctx, dir));
            if (report.Written.Count + report.New.Count > 0) Log(dir, report);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            HostLog.Write($"The workspace {dir} was not updated: {e.Message}");
        }
    }

    /// <summary>GET /host/setup: {"game","warm","claude","workspace","done"}. The first call looks for Claude Code.</summary>
    public async Task<object> SnapshotAsync()
    {
        Task<ClaudeInfo?> detection;
        lock (gate) detection = detecting ?? StartDetection();
        await Task.WhenAny(detection, Task.Delay(DetectWait)).ConfigureAwait(false);
        WorkspaceInfo workspace = Workspace();
        lock (gate)
            return new { game, warm, claude, workspace, done = ctx.Settings.SetupDone };
    }

    /// <summary>
    /// Runs setup_check.py --json on <paramref name="dir"/>; without one, on the saved game folder unless RON_DIR names
    /// one (then setup_check finds it: RON_DIR, then Steam). Returns its report (SetupCheckException when there is none).
    /// </summary>
    public async Task<JsonElement> CheckGameAsync(string? dir)
    {
        string? target = dir ?? (Environment.GetEnvironmentVariable("RON_DIR") is { Length: > 0 } ? null : ctx.Settings.GameDir);
        List<string> args = target is null ? ["--json"] : ["--json", "--game", target];
        var output = new StringBuilder();
        (int code, string error) = await RunCheckAsync(args, CheckTimeout, line => output.AppendLine(line)).ConfigureAwait(false);
        JsonElement report = LastObject(output.ToString())
            ?? throw new SetupCheckException($"setup_check.py gave no report (exit {code}){Detail(error)}");
        if (code is not (0 or 1) || !report.TryGetProperty("ok", out JsonElement ok) || ok.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
            throw new SetupCheckException($"setup_check.py gave no usable report (exit {code}){Detail(error)}");
        lock (gate)
        {
            bool sameGame = game is { } before && GameDir(before) is { } old &&
                string.Equals(old, GameDir(report), StringComparison.OrdinalIgnoreCase);
            game = report;
            Publish(new { type = "setup", game = report });
            if (!sameGame && warm.State != "running" && warm != WarmState.Idle)
            {
                warm = WarmState.Idle; // the caches belong to the game they were built for
                Publish(new { type = "setup", warm });
            }
        }
        return report;
    }

    /// <summary>
    /// Starts the warm-up (or joins the one that runs) and returns it; it ends done or failed, never with an exception.
    /// Throws SetupConflictException at once when the game check has not passed.
    /// </summary>
    public Task WarmAsync()
    {
        lock (gate)
        {
            if (warm.State == "running") return warming;
            if (game is not { } report || !IsOk(report) || GameDir(report) is not { } dir)
                throw new SetupConflictException("Check the game first: the warm-up needs a game folder that passed the check.");
            warm = new WarmState("running", null);
            Publish(new { type = "setup", warm });
            warming = Task.Run(() => RunWarmAsync(dir));
            return warming;
        }
    }

    /// <summary>Looks for Claude Code again (the claudePath setting first) and publishes what it finds.</summary>
    public Task<ClaudeInfo?> DetectClaudeAsync()
    {
        lock (gate)
            return detecting is { IsCompleted: false } running ? running : StartDetection();
    }

    /// <summary>
    /// Starts Anthropic's installer in the terminal pane; once it ends, looks for Claude Code again. TerminalBusyException
    /// while a session runs; Win32Exception when it cannot start.
    /// </summary>
    public async Task InstallClaudeAsync()
    {
        AgentState started = await terminal.StartAsync(ctx.ClaudeInstaller(), "installer").ConfigureAwait(false);
        _ = Task.Run(() => DetectAfterInstallerAsync(started.Pid));
    }

    /// <summary>The workspace this setup writes: the one chosen here, else the saved one, else the default.</summary>
    public WorkspaceInfo Workspace()
    {
        string dir;
        lock (gate) dir = workspaceDir ?? ctx.Settings.WorkspaceDir ?? ctx.DefaultWorkspaceDir;
        try
        {
            return new WorkspaceInfo(dir, WorkspaceWriter.Inspect(ctx.Runtime.Agent, dir, Values(ctx, dir)));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            HostLog.Write($"The workspace {dir} could not be checked: {e.Message}");
            return new WorkspaceInfo(dir, "missing");
        }
    }

    /// <summary>Writes or updates the workspace in <paramref name="dir"/> (null: <see cref="Workspace"/>'s folder) and makes it the chosen one.</summary>
    public WorkspaceInfo WriteWorkspace(string? dir)
    {
        string target = dir ?? Workspace().Dir;
        WorkspaceReport report = WorkspaceWriter.Write(ctx.Runtime.Agent, target, Values(ctx, target));
        Log(target, report);
        lock (gate) workspaceDir = target;
        WorkspaceInfo info = Workspace();
        Publish(new { type = "setup", workspace = info });
        return info;
    }

    /// <summary>
    /// Saves the game folder and the workspace, marks setup done and starts the engine (again, when it runs with another
    /// game folder). SetupConflictException before the game check passed and the workspace is written;
    /// SetupGameRunningException, with nothing saved, when another game folder would restart an engine that runs a game
    /// and <paramref name="endGame"/> is false (the person has not said to end it); IOException or
    /// UnauthorizedAccessException when the settings cannot be saved.
    /// </summary>
    public async Task FinishAsync(bool endGame = false)
    {
        string? gameDir;
        lock (gate) gameDir = game is { } report && IsOk(report) ? GameDir(report) : null;
        if (gameDir is null) throw new SetupConflictException("The game check has to pass first.");
        WorkspaceInfo workspace = Workspace();
        if (workspace.State != "ok") throw new SetupConflictException("The workspace has to be written first.");

        AppSettings settings = ctx.Settings;
        bool otherGame = !string.Equals(settings.GameDir, gameDir, StringComparison.OrdinalIgnoreCase);
        if (otherGame && ctx.Engine is { IsExternal: false } running && running.State.State == "running")
        {
            if (!endGame && await running.GameRunningAsync(GameCheckTimeout).ConfigureAwait(false))
            {
                HostLog.Write("Setup done held: a game runs and the new game folder restarts the engine; asking first.");
                throw new SetupGameRunningException();
            }
            if (endGame) HostLog.Write("Setup done: the person chose to end the running game for the new game folder.");
        }
        settings.GameDir = gameDir;
        settings.WorkspaceDir = workspace.Dir;
        settings.SetupDone = true;
        settings.Save();
        HostLog.Write($"Setup done: game {gameDir}, workspace {workspace.Dir}.");
        Publish(new { type = "setup", done = true });
        StartEngine(otherGame);
    }

    private void StartEngine(bool otherGame)
    {
        if (ctx.Engine is not { IsExternal: false } engine) return;
        _ = Task.Run(async () =>
        {
            try
            {
                // Not the person's Restart engine: the new engine does not take the slot from a standalone rondbg's game.
                if (otherGame && engine.State.State is "running" or "starting") await engine.RestartAsync(takeOver: false).ConfigureAwait(false);
                else engine.Start();
            }
            catch (Exception e)
            {
                HostLog.Write($"Starting the engine after setup failed: {e}");
            }
        });
    }

    private Task<ClaudeInfo?> StartDetection() => detecting = Task.Run(() =>
    {
        ClaudeInfo? found;
        try { found = ctx.DetectClaude(ctx.Settings.ClaudePath); }
        catch (Exception e)
        {
            HostLog.Write($"Looking for Claude Code failed: {e}");
            found = null;
        }
        lock (gate)
        {
            claude = found;
            Publish(new { type = "setup", claude = found });
        }
        return found;
    });

    /// <summary>Waits until the installer session <paramref name="pid"/> has ended, then looks for Claude Code again.</summary>
    private async Task DetectAfterInstallerAsync(int? pid)
    {
        while (terminal.State() is { Kind: "installer", State: "starting" or "running" } now && now.Pid == pid)
            await Task.Delay(InstallerPoll).ConfigureAwait(false);
        await DetectClaudeAsync().ConfigureAwait(false);
    }

    /// <summary>setup_check.py --warm: its JSON lines become warm states; the end is done or failed.</summary>
    private async Task RunWarmAsync(string gameDir)
    {
        string? failure = null;
        bool finished = false;
        try
        {
            (int code, string error) = await RunCheckAsync(["--warm", "--game", gameDir], WarmTimeout, line =>
            {
                if (ParseObject(line) is not { } step) return;
                if (step.TryGetProperty("done", out JsonElement done) && done.ValueKind == JsonValueKind.True)
                {
                    finished = true;
                    return;
                }
                string? name = Text(step, "step"), state = Text(step, "state");
                if (state == "start") SetWarm(new WarmState("running", name));
                else if (state == "failed") failure ??= $"{name}: {Text(step, "error") ?? "failed"}";
            }).ConfigureAwait(false);
            if (!finished) failure ??= $"setup_check.py stopped before the end (exit {code}){Detail(error)}";
        }
        catch (Exception e)
        {
            failure = e is SetupCheckException ? e.Message : $"{e.GetType().Name}: {e.Message}";
        }
        HostLog.Write(failure is null ? $"Warm-up done for {gameDir}." : $"Warm-up failed for {gameDir}: {failure}");
        SetWarm(failure is null ? new WarmState("done", null) : new WarmState("failed", null, failure));
    }

    private void SetWarm(WarmState next)
    {
        lock (gate)
        {
            warm = next;
            Publish(new { type = "setup", warm = next });
        }
    }

    /// <summary>
    /// &lt;python&gt; -P -E &lt;engine&gt;\setup_check.py ARGS in the engine folder, with the app-mode environment (without the
    /// engine's ports and secret). Each stdout line goes to <paramref name="onLine"/>; returns the exit code and the end
    /// of stderr. SetupCheckException when Python does not start or the time runs out (the process is killed).
    /// </summary>
    private async Task<(int Code, string Error)> RunCheckAsync(IReadOnlyList<string> args, TimeSpan timeout, Action<string> onLine)
    {
        string engine = ctx.Runtime.Engine, temp = Path.Combine(ctx.StateDir, "tmp");
        Directory.CreateDirectory(temp);
        var start = new ProcessStartInfo(ctx.Runtime.Python)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = engine
        };
        foreach (string arg in (string[])["-P", "-E", Path.Combine(engine, "setup_check.py"), .. args]) start.ArgumentList.Add(arg);
        start.Environment["RVDBG_APP"] = "1";
        start.Environment["RVDBG_STATE"] = ctx.StateDir;
        start.Environment["RVDBG_VERSION"] = HostContext.Version;
        start.Environment["TEMP"] = temp;
        start.Environment["TMP"] = temp;

        using var process = new Process { StartInfo = start };
        try { process.Start(); }
        catch (Exception e) when (e is Win32Exception or InvalidOperationException)
        {
            throw new SetupCheckException($"{ctx.Runtime.Python} did not start: {e.Message}");
        }
        process.StandardInput.Close();
        Task<string> stderr = process.StandardError.ReadToEndAsync();
        using var cancel = new CancellationTokenSource(timeout);
        try
        {
            while (await process.StandardOutput.ReadLineAsync(cancel.Token).ConfigureAwait(false) is { } line)
                onLine(line);
            await process.WaitForExitAsync(cancel.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            try { process.Kill(entireProcessTree: true); }
            catch (Exception e) when (e is InvalidOperationException or Win32Exception) { }
            throw new SetupCheckException($"setup_check.py did not finish within {timeout.TotalSeconds:0} s.");
        }
        string error = await stderr.ConfigureAwait(false);
        return (process.ExitCode, error.Length > 600 ? error[^600..] : error);
    }

    private void Publish(object evt) => ctx.Events.Publish(evt);

    private static RenderValues Values(HostContext ctx, string workspace) =>
        new(ctx.Runtime.Python, ctx.Runtime.Engine, ctx.StateDir, workspace, HostContext.Version,
            ClaudeLaunch.ModelAlias(ctx.Settings.AgentModel), ctx.Settings.AgentTools);

    private static void Log(string dir, WorkspaceReport report) => HostLog.Write(
        $"Workspace {dir}: {report.Written.Count} written, {report.Unchanged.Count} unchanged, {report.Kept.Count} kept" +
        (report.New.Count > 0 ? $" ({string.Join(", ", report.New)} beside them)" : "") + ".");

    private static bool IsOk(JsonElement report) =>
        report.TryGetProperty("ok", out JsonElement ok) && ok.ValueKind == JsonValueKind.True;

    private static string? GameDir(JsonElement report) => Text(report, "game_dir");

    private static string? Text(JsonElement obj, string name) =>
        obj.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static string Detail(string error) => error.Trim() is { Length: > 0 } text ? ": " + text : "";

    /// <summary>The last line of <paramref name="output"/> that is a JSON object.</summary>
    private static JsonElement? LastObject(string output) =>
        output.Split('\n').Reverse().Select(ParseObject).FirstOrDefault(o => o is not null);

    private static JsonElement? ParseObject(string line)
    {
        line = line.Trim();
        if (!line.StartsWith('{')) return null;
        try
        {
            using var document = JsonDocument.Parse(line);
            return document.RootElement.ValueKind == JsonValueKind.Object ? document.RootElement.Clone() : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }
}
