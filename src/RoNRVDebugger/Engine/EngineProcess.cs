using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;

namespace RoNRVDebugger;

/// <summary>Where the engine's HTTP server is, and the secret every request to it carries as X-Rvdbg-Secret (C2).</summary>
internal sealed record EngineHttpTarget(Uri BaseAddress, string? Secret);

/// <summary>Everything one start of the engine needs: the command (C2's daemon command) and its app-mode environment.</summary>
internal sealed record EngineStartInfo
{
    public required string Python { get; init; }

    /// <summary>The engine folder: the working folder, and where daemon.py is.</summary>
    public required string EngineDir { get; init; }

    /// <summary>The script Python runs; null means &lt;engine&gt;\daemon.py (tests put a stand-in here).</summary>
    public string? DaemonScript { get; init; }

    public required string StateDir { get; init; }
    public required string GameDir { get; init; }
    public required string UserShots { get; init; }

    /// <summary>RVDBG_HTTP_PORT: 0 lets the engine pick a free port.</summary>
    public int HttpPort { get; init; }

    /// <summary>RVDBG_HTTP_SECRET, new for every start: 32 hex characters.</summary>
    public string Secret { get; init; } = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(16));

    public bool AutoPlay { get; init; } = true;

    /// <summary>
    /// RVDBG_TAKE_OVER: the person pressed Restart engine, so the engine may stop a standalone rondbg that runs a game
    /// to take the engine slot; at program start it stops only an idle one (devtools\rondbg\slot.py).
    /// </summary>
    public bool TakeOver { get; init; }

    /// <summary>RVDBG_ATLAS: online or bundled.</summary>
    public string Atlas { get; init; } = "online";

    public string Version { get; init; } = HostContext.Version;

    /// <summary>
    /// RVDBG_PROGRAM_STARTED: when this program started, in Unix seconds; the same for every engine start, so the agent
    /// readout counts the agent's tokens from the program's start, across Restart engine (devtools\rondbg\agentuse.py).
    /// </summary>
    public long ProgramStarted { get; init; } = ProgramStartSeconds;

    private static readonly long ProgramStartSeconds = ReadProgramStart();

    private static long ReadProgramStart()
    {
        try
        {
            using Process self = Process.GetCurrentProcess();
            return new DateTimeOffset(self.StartTime).ToUnixTimeSeconds();
        }
        catch (Exception e) when (e is InvalidOperationException or NotSupportedException
                                       or System.ComponentModel.Win32Exception)
        {
            return DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        }
    }

    /// <summary>How long the engine may take to write its port file.</summary>
    public TimeSpan StartTimeout { get; init; } = TimeSpan.FromSeconds(60);

    /// <summary>More variables for the child (tests).</summary>
    public IReadOnlyDictionary<string, string>? ExtraEnvironment { get; init; }

    public string Script => DaemonScript ?? Path.Combine(EngineDir, "daemon.py");

    public string TempDir => Path.Combine(StateDir, "tmp");

    /// <summary>The saved settings' start: the runtime's Python and engine, the context's folders, the settings' game.</summary>
    public static EngineStartInfo FromSettings(HostContext ctx) => new()
    {
        Python = ctx.Runtime.Python,
        EngineDir = ctx.Runtime.Engine,
        StateDir = ctx.StateDir,
        GameDir = ctx.Settings.GameDir
            ?? throw new InvalidOperationException("The settings name no game folder: run setup again."),
        UserShots = ctx.ShotsDir,
        AutoPlay = ctx.Settings.AutoPlay
    };

    /// <summary>The app-mode variables (contract C2), set over the program's own environment.</summary>
    public IReadOnlyDictionary<string, string> Environment()
    {
        var env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["RVDBG_APP"] = "1",
            ["RVDBG_STATE"] = StateDir,
            ["RON_DIR"] = GameDir,
            ["RVDBG_HTTP_PORT"] = HttpPort.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["RVDBG_HTTP_SECRET"] = Secret,
            ["RVDBG_AUTO_PLAY"] = AutoPlay ? "1" : "0",
            ["RVDBG_TAKE_OVER"] = TakeOver ? "1" : "0",
            ["RVDBG_ATLAS"] = Atlas,
            ["RVDBG_USER_SHOTS"] = UserShots,
            ["RVDBG_VERSION"] = Version,
            ["RVDBG_PROGRAM_STARTED"] = ProgramStarted.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["TEMP"] = TempDir,
            ["TMP"] = TempDir
        };
        foreach (var (name, value) in ExtraEnvironment ?? new Dictionary<string, string>()) env[name] = value;
        return env;
    }
}

/// <summary>
/// The engine as a child process: started with the app-mode environment, put in the job object, "running" once its port
/// file names it, "failed" the moment it exits on its own, and stopped with its shutdown op and a kill after the grace.
/// </summary>
internal sealed class EngineProcess(JobObject? job) : IAsyncDisposable
{
    private const int LoggedOutputLines = 2000;

    /// <summary>The start of an engine's stderr line that says why it could not start (slot.py, appmode.py).</summary>
    private const string ErrorPrefix = "error: ";

    /// <summary>How long a failed start's stderr may lag behind its exit before the banner falls back to the exit code.</summary>
    private static readonly TimeSpan ErrorLineWait = TimeSpan.FromSeconds(1);

    private readonly object gate = new();
    private EngineState state = EngineState.Stopped;
    private Run? current;

    /// <summary>Raised on every change of <see cref="State"/>, outside any lock, on a pool thread or the caller's.</summary>
    public event Action<EngineState>? StateChanged;

    /// <summary>stopped, starting, running or failed (with the error).</summary>
    public EngineState State
    {
        get { lock (gate) return state; }
    }

    /// <summary>The engine's process id while one runs or starts.</summary>
    public int? Pid
    {
        get { lock (gate) return current?.Pid; }
    }

    /// <summary>The engine's port file while it runs, otherwise null.</summary>
    public EnginePortFile? PortFile
    {
        get { lock (gate) return state.State == "running" ? current?.PortFile : null; }
    }

    /// <summary>The engine's HTTP server while it runs, otherwise null.</summary>
    public EngineHttpTarget? HttpTarget
    {
        get
        {
            lock (gate)
                return state.State == "running" && current?.PortFile is { } port
                    ? new EngineHttpTarget(new Uri($"http://127.0.0.1:{port.HttpPort}/"), current.Info.Secret)
                    : null;
        }
    }

    /// <summary>A client for the engine this object runs (none: every request says the engine is not running).</summary>
    public EngineClient Client => new(() => PortFile);

    /// <summary>
    /// Starts the engine and returns at once; the state goes starting, then running or failed. InvalidOperationException
    /// while an engine starts or runs; Win32Exception and friends when Python cannot be started (the state is then failed).
    /// </summary>
    public void Start(EngineStartInfo info)
    {
        Run run;
        Exception? failed = null;
        lock (gate)
        {
            if (current is not null) throw new InvalidOperationException($"The engine is {state.State} already.");
            Process? process = null;
            try
            {
                Directory.CreateDirectory(info.StateDir);
                Directory.CreateDirectory(info.TempDir);
                process = Process.Start(StartInfo(info)) ?? throw new InvalidOperationException($"{info.Python} did not start.");
            }
            catch (Exception e) when (e is System.ComponentModel.Win32Exception or IOException or UnauthorizedAccessException
                                           or InvalidOperationException)
            {
                failed = e;
                Change(new EngineState("failed", $"the engine did not start: {e.Message}"));
            }
            if (process is null)
            {
                run = null!;
            }
            else
            {
                run = new Run(process, info);
                current = run;
                try { job?.Assign(process); }
                catch (Exception e) when (e is System.ComponentModel.Win32Exception or ObjectDisposedException)
                {
                    HostLog.Write($"The engine (pid {run.Pid}) is not in the job object: {e.Message}");
                }
                Change(new EngineState("starting", null));
            }
        }
        Flush();
        if (failed is not null)
        {
            HostLog.Write($"Starting the engine failed: {failed.Message}");
            System.Runtime.ExceptionServices.ExceptionDispatchInfo.Throw(failed);
        }
        HostLog.Write($"Engine started: pid {run.Pid}, {info.Python} -P -E {info.Script}, state {info.StateDir}.");
        int lines = 0;
        DataReceivedEventHandler log = (_, e) =>
        {
            if (e.Data is null) return;
            int n = Interlocked.Increment(ref lines);
            if (n <= LoggedOutputLines) HostLog.Write($"engine: {e.Data}");
            else if (n == LoggedOutputLines + 1) HostLog.Write("engine: (further output is not logged)");
        };
        run.Process.OutputDataReceived += log;
        run.Process.ErrorDataReceived += log;
        run.Process.ErrorDataReceived += (_, e) =>
        {
            if (e.Data is null) run.ErrorClosed.TrySetResult();
            else if (e.Data.StartsWith(ErrorPrefix, StringComparison.Ordinal))
                lock (gate) run.ErrorLine = e.Data[ErrorPrefix.Length..].Trim();
        };
        run.Process.BeginOutputReadLine();
        run.Process.BeginErrorReadLine();
        _ = WatchAsync(run);
    }

    /// <summary>
    /// Stops the engine: sends shutdown (which ends a game and puts the person's settings back) as soon as it has a port
    /// file, waits for the process to exit until <paramref name="grace"/> has passed since the call, then kills it and what
    /// it started. Returns once the process is gone; nothing to do when no engine runs.
    /// </summary>
    public async Task StopAsync(TimeSpan grace)
    {
        Run? run;
        lock (gate)
        {
            run = current;
            if (run is null) return;
            run.Stopping = true;
        }
        var clock = Stopwatch.StartNew();
        TimeSpan Left() => grace - clock.Elapsed > TimeSpan.Zero ? grace - clock.Elapsed : TimeSpan.Zero;
        bool sent = false;
        // A starting engine gets its shutdown once its port file is there (the watcher still records it while stopping).
        while (!run.Exited.IsCompleted && Left() > TimeSpan.Zero)
        {
            if (!sent && run.PortFile is { } port)
            {
                sent = true;
                try
                {
                    await new EngineClient(() => port).RequestAsync("shutdown", new { }, Left()).ConfigureAwait(false);
                    HostLog.Write($"Engine (pid {run.Pid}): shutdown sent.");
                }
                catch (EngineException e)
                {
                    HostLog.Write($"Engine (pid {run.Pid}): shutdown failed: {e.Message}");
                }
                continue;
            }
            TimeSpan wait = sent ? Left() : TimeSpan.FromMilliseconds(Math.Min(50, Left().TotalMilliseconds));
            await Task.WhenAny(run.Exited, Task.Delay(wait)).ConfigureAwait(false);
        }
        if (!run.Exited.IsCompleted)
        {
            HostLog.Write($"Engine (pid {run.Pid}) still runs after {grace.TotalSeconds:0.#} s: killing it.");
            Kill(run);
        }
        await run.Ended.Task.ConfigureAwait(false);
    }

    /// <summary>Kills a running engine without asking it first (the program's last way out).</summary>
    public async ValueTask DisposeAsync()
    {
        Run? run;
        lock (gate)
        {
            run = current;
            if (run is null) return;
            run.Stopping = true;
        }
        Kill(run);
        await run.Ended.Task.ConfigureAwait(false);
    }

    private static ProcessStartInfo StartInfo(EngineStartInfo info)
    {
        var start = new ProcessStartInfo(info.Python)
        {
            WorkingDirectory = info.EngineDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (string arg in new[] { "-P", "-E", info.Script }) start.ArgumentList.Add(arg);
        foreach (string name in start.Environment.Keys.Where(k => k.StartsWith("RVDBG_", StringComparison.OrdinalIgnoreCase)).ToList())
            start.Environment.Remove(name); // only this start's values reach the engine
        foreach (var (name, value) in info.Environment()) start.Environment[name] = value;
        return start;
    }

    /// <summary>Waits for the port file that names this process, or its exit, or the start timeout; then for the exit.</summary>
    private async Task WatchAsync(Run run)
    {
        string file = Path.Combine(run.Info.StateDir, EnginePortFile.FileName);
        var clock = Stopwatch.StartNew();
        while (!run.Exited.IsCompleted)
        {
            if (EnginePortFile.TryRead(file) is { } port && port.Pid == run.Pid)
            {
                lock (gate)
                {
                    run.PortFile = port;
                    if (!run.Stopping) Change(new EngineState("running", null));
                }
                Flush();
                HostLog.Write($"Engine running: pid {port.Pid}, TCP {port.Port}, HTTP {port.HttpPort}, version {port.Version}.");
                break;
            }
            if (clock.Elapsed > run.Info.StartTimeout && !run.Stopping)
            {
                string error = $"the engine did not start within {run.Info.StartTimeout.TotalSeconds:0.#} s";
                lock (gate) run.Failure = error;
                HostLog.Write($"Engine (pid {run.Pid}): {error}; killing it.");
                Kill(run);
                break;
            }
            await Task.WhenAny(run.Exited, Task.Delay(50)).ConfigureAwait(false);
        }

        int code = await run.Exited.ConfigureAwait(false);
        // An engine that never ran says why on stderr (another engine holds the slot); the handle can signal before
        // that line is read, so it gets a moment, not the whole stream, which a game the engine started may hold open.
        if (!run.Stopping && run.PortFile is null)
            await Task.WhenAny(run.ErrorClosed.Task, Task.Delay(ErrorLineWait)).ConfigureAwait(false);
        RemovePortFile(file, run.Pid);
        lock (gate)
        {
            current = null;
            string? said = run.PortFile is null ? run.ErrorLine : null; // a running engine's old line is no reason
            Change(run.Stopping ? EngineState.Stopped
                : new EngineState("failed", run.Failure ?? said ?? $"engine exited (code {code})"));
        }
        HostLog.Write($"Engine (pid {run.Pid}) exited with code {code}{(run.Stopping ? "" : " on its own")}.");
        run.Process.Dispose();
        Flush();
        run.Ended.TrySetResult();
    }

    /// <summary>A port file left by an engine that died names a dead pid; clients then say the engine is not running.</summary>
    private static void RemovePortFile(string file, int pid)
    {
        if (EnginePortFile.TryRead(file)?.Pid != pid) return;
        try { File.Delete(file); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            HostLog.Write($"The dead engine's port file stays: {e.Message}");
        }
    }

    private static void Kill(Run run)
    {
        try { run.Process.Kill(entireProcessTree: true); }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception or AggregateException)
        {
            HostLog.Write($"Killing the engine (pid {run.Pid}): {e.Message}");
        }
    }

    // State changes are queued under the lock and raised after it, in order.
    private readonly Queue<EngineState> pending = new();
    private readonly object raising = new();

    private void Change(EngineState next)
    {
        if (next == state) return;
        state = next;
        pending.Enqueue(next);
    }

    private void Flush()
    {
        lock (raising)
        {
            while (true)
            {
                EngineState next;
                lock (gate)
                {
                    if (!pending.TryDequeue(out next!)) return;
                }
                StateChanged?.Invoke(next);
            }
        }
    }

    /// <summary>One start of the engine.</summary>
    private sealed class Run
    {
        public Run(Process process, EngineStartInfo info)
        {
            Process = process;
            Pid = process.Id;
            Info = info;
            Exited = WaitForExitAsync(process);
        }

        public Process Process { get; }

        /// <summary>The process id, also after the Process object is disposed.</summary>
        public int Pid { get; }

        public EngineStartInfo Info { get; }

        /// <summary>Completes with the exit code when the process ends (its handle signals; redirected output is not waited for).</summary>
        public Task<int> Exited { get; }

        /// <summary>Completes once the watcher has recorded the end.</summary>
        public TaskCompletionSource Ended { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public EnginePortFile? PortFile { get; set; }
        public bool Stopping { get; set; }
        public string? Failure { get; set; }

        /// <summary>The last "error: " line on the engine's stderr, without the prefix.</summary>
        public string? ErrorLine { get; set; }

        /// <summary>Completes when the engine's stderr has ended.</summary>
        public TaskCompletionSource ErrorClosed { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        /// <summary>
        /// Waits on the process handle itself: Process.WaitForExitAsync also waits for the end of the redirected output,
        /// which a child of the engine that inherited the pipes (the game) can hold open long after the engine is gone.
        /// </summary>
        private static Task<int> WaitForExitAsync(Process process)
        {
            var done = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
            var handle = new ProcessWait(process);
            RegisteredWaitHandle? registration = null;
            registration = ThreadPool.RegisterWaitForSingleObject(handle, (_, _) =>
            {
                registration?.Unregister(null);
                int code;
                try { code = process.ExitCode; }
                catch (InvalidOperationException) { code = -1; }
                handle.Dispose();
                done.TrySetResult(code);
            }, null, Timeout.Infinite, executeOnlyOnce: true);
            return done.Task;
        }

        /// <summary>The process handle as a wait handle (not owned: the Process object closes it).</summary>
        private sealed class ProcessWait : WaitHandle
        {
            public ProcessWait(Process process) =>
                SafeWaitHandle = new Microsoft.Win32.SafeHandles.SafeWaitHandle(process.Handle, ownsHandle: false);
        }
    }
}
