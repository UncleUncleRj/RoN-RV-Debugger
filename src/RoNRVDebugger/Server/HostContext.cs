using System.Diagnostics;

namespace RoNRVDebugger;

/// <summary>The engine as GET /host/info reports it: state stopped|starting|running|failed, and the error when failed.</summary>
internal sealed record EngineState(string State, string? Error)
{
    public static readonly EngineState Stopped = new("stopped", null);
}

/// <summary>The Claude Code a terminal session runs (part of C8).</summary>
internal sealed record AgentClaude(string Path, string? Version);

/// <summary>The terminal session (C8): state none|starting|running|exited, kind agent|installer, mode isolated|own.</summary>
internal sealed record AgentState(string State, int? Pid, string? StartedAt, int? ExitCode, string? Kind, string Mode, AgentClaude? Claude)
{
    public static AgentState None(string mode) => new("none", null, null, null, null, mode, null);
}

/// <summary>
/// What every part of the host shares: the home folder, the settings, the host events and the runtime folders.
/// The engine and the agent plug their states in through <see cref="EngineStatus"/> and <see cref="AgentStatus"/>.
/// </summary>
internal sealed class HostContext
{
    public HostContext(string home, AppSettings settings, HostEvents events, RuntimePaths runtime)
    {
        Home = home;
        Settings = settings;
        Events = events;
        Runtime = runtime;
        AgentStatus = () => AgentState.None(Settings.UseOwnClaudeSetup ? "own" : "isolated");
        MarkKey = new MarkKeyService(() => HotKeys, () => Engine?.Client, Desk.Beep);
    }

    /// <summary>The program's version (the project's Version), as /host/info and the engine (RVDBG_VERSION) show it.</summary>
    public static string Version { get; } = typeof(HostContext).Assembly.GetName().Version!.ToString(3);

    public string Home { get; }
    public AppSettings Settings { get; }
    public HostEvents Events { get; }
    public RuntimePaths Runtime { get; }

    /// <summary>&lt;home&gt;\state, the engine's RVDBG_STATE (C1).</summary>
    public string StateDir => Path.Combine(Home, "state");

    /// <summary>The engine's run folders, &lt;its state&gt;\runs (engine common.runs_root): ours unless --engine-state names another.</summary>
    public string RunsDir => Path.Combine(Engine?.StateDir ?? StateDir, "runs");

    /// <summary>&lt;home&gt;\logs.</summary>
    public string LogsDir => Path.Combine(Home, "logs");

    /// <summary>&lt;home&gt;\claude, the session files (C9).</summary>
    public string ClaudeDir => Path.Combine(Home, "claude");

    /// <summary>Where saved screenshots go (the engine's RVDBG_USER_SHOTS).</summary>
    public string ShotsDir { get; init; } =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyPictures), "RoN-RV-Debugger");

    /// <summary>Shows a folder in Explorer.</summary>
    public Action<string> OpenFolder { get; init; } = ShowInExplorer;

    /// <summary>The workspace setup offers first: &lt;Documents&gt;\RoN-RV-Debugger.</summary>
    public string DefaultWorkspaceDir { get; init; } = SetupService.DefaultWorkspace();

    /// <summary>Finds Claude Code for setup; gets the claudePath setting.</summary>
    public Func<string?, ClaudeInfo?> DetectClaude { get; init; } = setting => ClaudeCode.Detect(DetectEnv.FromSystem(setting));

    /// <summary>The Claude Code installer setup runs in the terminal pane.</summary>
    public Func<LaunchSpec> ClaudeInstaller { get; init; } = ClaudeCode.InstallCommand;

    /// <summary>
    /// The window's folder dialog (title, start folder or null) → the chosen folder, or null when cancelled; set by the
    /// window while it is open. Null: no window (--browser).
    /// </summary>
    public Func<string, string?, Task<string?>>? PickFolder { get; set; }

    /// <summary>The window's hotkeys (RegisterHotKey on its thread); set by the window while it is open. Null: no window (--browser).</summary>
    public IHotKeys? HotKeys { get; set; }

    /// <summary>The mark key (POST /host/markkey, the window's WM_HOTKEY).</summary>
    public MarkKeyService MarkKey { get; }

    /// <summary>POST /host/foreground: lets any process take the foreground once (AllowSetForegroundWindow(ASFW_ANY)).</summary>
    public Func<bool> AllowForeground { get; set; } = Desk.AllowAnyForeground;

    /// <summary>The engine's state; set by the engine process.</summary>
    public Func<EngineState> EngineStatus { get; set; } = () => EngineState.Stopped;

    /// <summary>The engine (start, restart, proxy target, client); set by <see cref="EngineHost"/>. Null: no engine yet.</summary>
    public EngineHost? Engine { get; set; }

    /// <summary>The terminal session's state (C8); set by the terminal hub.</summary>
    public Func<AgentState> AgentStatus { get; set; }

    private static void ShowInExplorer(string folder)
    {
        using var _ = Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true, Verb = "open" });
    }
}
