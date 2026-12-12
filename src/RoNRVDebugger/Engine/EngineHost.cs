using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// The engine as the rest of the host sees it: an engine this program starts (from the saved settings) and stops, or
/// with --engine-http one that runs elsewhere and is only proxied to. It plugs itself into the context (<see
/// cref="HostContext.Engine"/>, <see cref="HostContext.EngineStatus"/>) and turns every state change into the host event
/// {"type":"engine","state","error"}.
/// </summary>
internal sealed class EngineHost : IAsyncDisposable
{
    /// <summary>How long the engine gets to end a game and put the settings back before it is killed.</summary>
    public static readonly TimeSpan StopGrace = TimeSpan.FromSeconds(30);

    /// <summary>The same when Windows ends the session: the engine end-tasks the game at once, so this is plenty.</summary>
    public static readonly TimeSpan SessionEndGrace = TimeSpan.FromSeconds(15);

    private static readonly EngineState ExternalState = new("running", null);

    private readonly HostContext ctx;
    private readonly EngineProcess? process;
    private readonly Func<EngineStartInfo>? startInfo;
    private readonly EngineHttpTarget? external;
    private readonly SemaphoreSlim lifecycle = new(1, 1);
    private volatile EngineState? startFailure;

    private EngineHost(HostContext ctx, EngineProcess? process, Func<EngineStartInfo>? startInfo, EngineHttpTarget? external,
        EngineClient client, string? stateDir)
    {
        this.ctx = ctx;
        StateDir = stateDir;
        this.process = process;
        this.startInfo = startInfo;
        this.external = external;
        Client = client;
        if (process is not null) process.StateChanged += OnStateChanged;
        ctx.Engine = this;
        ctx.EngineStatus = () => State;
    }

    /// <summary>The engine's state folder (RVDBG_STATE): the host's own, or --engine-state's; null when not known.</summary>
    public string? StateDir { get; }

    /// <summary>An engine this program starts: with <paramref name="startInfo"/>, or by default from the saved settings.</summary>
    public static EngineHost Owned(HostContext ctx, JobObject? job, Func<EngineStartInfo>? startInfo = null)
    {
        var process = new EngineProcess(job);
        return new EngineHost(ctx, process, startInfo ?? (() => EngineStartInfo.FromSettings(ctx)), null, process.Client, ctx.StateDir);
    }

    /// <summary>An engine that runs already: proxied to <paramref name="target"/>; its port file is in <paramref name="stateDir"/> when given.</summary>
    public static EngineHost External(HostContext ctx, EngineHttpTarget target, string? stateDir) =>
        new(ctx, null, null, target, stateDir is null ? new EngineClient(() => null) : EngineClient.ForStateDir(stateDir),
            stateDir);

    /// <summary>
    /// The program's engine: with --engine-http the running one at that URL, whose secret is --engine-secret, or the
    /// "secret" in the port file of --engine-state when there is one; otherwise one it starts itself, in <paramref name="job"/>.
    /// </summary>
    public static EngineHost ForProgram(HostContext ctx, Options options, JobObject? job)
    {
        if (options.EngineHttp is null) return Owned(ctx, job);
        string? secret = options.EngineSecret ?? (options.EngineState is { } state ? SecretFromPortFile(state) : null);
        HostLog.Write($"Using the engine at {options.EngineHttp} ({(secret is null ? "no secret" : "with a secret")}); none is started.");
        return External(ctx, new EngineHttpTarget(new Uri(options.EngineHttp), secret), options.EngineState);
    }

    /// <summary>True for an engine this program did not start (--engine-http).</summary>
    public bool IsExternal => external is not null;

    /// <summary>stopped|starting|running|failed; an engine elsewhere always counts as running.</summary>
    public EngineState State => external is not null ? ExternalState : startFailure ?? process!.State;

    /// <summary>Where to proxy the engine's routes; null while no engine runs.</summary>
    public EngineHttpTarget? HttpTarget => external ?? process!.HttpTarget;

    /// <summary>A client for the engine's TCP port.</summary>
    public EngineClient Client { get; }

    /// <summary>
    /// Starts the engine with the saved settings unless it starts or runs already; returns once the process is launched.
    /// A start that cannot happen (no game folder, no Python) shows as the failed state. Nothing for an engine elsewhere.
    /// </summary>
    public void Start()
    {
        if (process is null) return;
        lifecycle.Wait();
        try { StartLocked(takeOver: false); }
        finally { lifecycle.Release(); }
    }

    /// <summary>
    /// Stops the engine (as on close), then starts it again with the saved settings. With <paramref name="takeOver"/> (the
    /// person's Restart engine) the new engine may stop a standalone rondbg that holds the engine slot even while it runs a
    /// game (RVDBG_TAKE_OVER).
    /// </summary>
    public async Task RestartAsync(bool takeOver = true)
    {
        if (process is null) throw new InvalidOperationException("The engine runs outside RoN-RV-Debugger.");
        await lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            HostLog.Write("Restarting the engine.");
            await process.StopAsync(StopGrace).ConfigureAwait(false);
            StartLocked(takeOver);
        }
        finally { lifecycle.Release(); }
    }

    /// <summary>Stops an engine this program started (its shutdown ends the game and puts the settings back).</summary>
    public async Task StopAsync()
    {
        if (process is null) return;
        await lifecycle.WaitAsync().ConfigureAwait(false);
        try { await process.StopAsync(StopGrace).ConfigureAwait(false); }
        finally { lifecycle.Release(); }
    }

    /// <summary>
    /// The stop for a logoff or shutdown: the engine end-tasks its game at once and puts the settings back, so it fits the
    /// few seconds Windows allows.
    /// </summary>
    public async Task StopForSessionEndAsync()
    {
        if (process is null) return;
        await lifecycle.WaitAsync().ConfigureAwait(false);
        try { await process.StopAsync(SessionEndGrace, quick: true).ConfigureAwait(false); }
        finally { lifecycle.Release(); }
    }

    /// <summary>Whether the engine's status names a game; false when no engine runs or it does not answer in time.</summary>
    public async Task<bool> GameRunningAsync(TimeSpan timeout)
    {
        if (State.State != "running") return false;
        try
        {
            JsonElement status = await Client.RequestAsync("status", new { }, timeout).ConfigureAwait(false);
            return status.ValueKind == JsonValueKind.Object && status.TryGetProperty("game", out JsonElement game) &&
                game.ValueKind == JsonValueKind.Object;
        }
        catch (EngineException e)
        {
            HostLog.Write($"Asking the engine whether a game runs failed: {e.Message}");
            return false;
        }
    }

    /// <summary>Kills an engine this program started without asking it (the last way out; StopAsync is the orderly one).</summary>
    public ValueTask DisposeAsync() => process?.DisposeAsync() ?? ValueTask.CompletedTask;

    /// <summary>Starts the engine unless it starts or runs already.</summary>
    /// <param name="takeOver">True for the person's Restart engine: the engine may stop a standalone rondbg's game.</param>
    private void StartLocked(bool takeOver)
    {
        EngineState now = process!.State;
        if (now.State is "starting" or "running") return;
        EngineStartInfo info;
        try
        {
            info = startInfo!();
        }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException or IOException)
        {
            HostLog.Write($"The engine cannot start: {e.Message}");
            startFailure = new EngineState("failed", e.Message);
            Publish(startFailure);
            return;
        }
        if (takeOver) info = info with { TakeOver = true };
        startFailure = null;
        try { process.Start(info); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException or IOException
                                       or UnauthorizedAccessException)
        {
            // The process reported the failed state itself.
        }
    }

    private void OnStateChanged(EngineState state)
    {
        startFailure = null;
        HostLog.Write($"Engine state: {state.State}{(state.Error is null ? "" : $" ({state.Error})")}.");
        Publish(state);
    }

    private void Publish(EngineState state) => ctx.Events.Publish(new { type = "engine", state = state.State, error = state.Error });

    private static string? SecretFromPortFile(string stateDir)
    {
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(stateDir, EnginePortFile.FileName)));
            return document.RootElement.ValueKind == JsonValueKind.Object &&
                document.RootElement.TryGetProperty("secret", out JsonElement secret) && secret.ValueKind == JsonValueKind.String
                ? secret.GetString() : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
        {
            HostLog.Write($"No secret from {stateDir}: {e.Message}");
            return null;
        }
    }
}
