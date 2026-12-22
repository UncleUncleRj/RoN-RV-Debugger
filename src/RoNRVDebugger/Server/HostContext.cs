using System.Diagnostics;

namespace RoNRVDebugger;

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

    /// <summary>&lt;home&gt;\state, the engine's RVDBG_STATE.</summary>
    public string StateDir => Path.Combine(Home, "state");

    /// <summary>The engine's run folders, &lt;its state&gt;\runs (engine common.runs_root): ours unless --engine-state names another.</summary>
    public string RunsDir => Path.Combine(Engine?.StateDir ?? StateDir, "runs");

    /// <summary>&lt;home&gt;\logs.</summary>
    public string LogsDir => Path.Combine(Home, "logs");

    /// <summary>&lt;home&gt;\claude, the session files.</summary>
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

    /// <summary>
    /// True until the person answers the model question (GET /host/info askModel, POST /host/model-asked): set when the
    /// program was opened by hand (no command line), never for the runs that tools and tests start with arguments.
    /// </summary>
    public bool AskModel { get; set; }

    /// <summary>A newer release found at start (<see cref="UpdateCheck"/>); null: none, or not looked for.</summary>
    public UpdateInfo? Update { get; set; }

    /// <summary>Downloads and applies <see cref="Update"/>; null: this copy only links to the release page.</summary>
    public AppUpdater? Updater { get; set; }

    /// <summary>The window as an update needs it; set by the window while it is open. Null: no window.</summary>
    public IUpdateWindow? UpdateWindow { get; set; }

    /// <summary>The update as the page shows it, or null when there is none.</summary>
    public Dictionary<string, object?>? UpdateView() => Updater?.View() ??
        (Update is { } update ? new() { ["version"] = update.Version, ["url"] = update.Url } : null);

    /// <summary>The host event {"type":"update"}: the updater's view, else the link to the release page.</summary>
    public void PublishUpdate()
    {
        if (Updater is { } updater) updater.Announce();
        else if (UpdateView() is { } view) PublishUpdateView(view);
    }

    /// <summary>Sends <paramref name="view"/> as the host event of type update.</summary>
    public void PublishUpdateView(Dictionary<string, object?> view)
    {
        view["type"] = "update";
        Events.Publish(view);
    }

    private int pageReached;

    /// <summary>Told once, when the page first calls the host (GET /host/info): this copy of the program runs.</summary>
    public Action? PageReached { get; set; }

    public void NotePageReached()
    {
        if (Interlocked.Exchange(ref pageReached, 1) == 0) PageReached?.Invoke();
    }

    /// <summary>Opens a web page in the person's browser (the update link).</summary>
    public Action<string> OpenUrl { get; init; } = OpenInBrowser;

    /// <summary>The mark key (POST /host/markkey, the window's WM_HOTKEY).</summary>
    public MarkKeyService MarkKey { get; }

    /// <summary>POST /host/foreground: lets any process take the foreground once (AllowSetForegroundWindow(ASFW_ANY)).</summary>
    public Func<bool> AllowForeground { get; set; } = Desk.AllowAnyForeground;

    /// <summary>The engine's state; set by the engine process.</summary>
    public Func<EngineState> EngineStatus { get; set; } = () => EngineState.Stopped;

    /// <summary>The engine (start, restart, proxy target, client); set by <see cref="EngineHost"/>. Null: no engine yet.</summary>
    public EngineHost? Engine { get; set; }

    /// <summary>The terminal session's state; set by the terminal hub.</summary>
    public Func<AgentState> AgentStatus { get; set; }

    private static void ShowInExplorer(string folder)
    {
        using var _ = Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true, Verb = "open" });
    }

    private static void OpenInBrowser(string url)
    {
        using var _ = Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
    }
}
