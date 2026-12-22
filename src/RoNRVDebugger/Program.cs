using System.Diagnostics;
using System.Runtime.InteropServices;

namespace RoNRVDebugger;

/// <summary>
/// Starts the program in this order: one copy at a time, the host log, the settings, the runtime, the server, and then the
/// window (or, with --browser, the address for a browser until Ctrl+C).
/// </summary>
internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        SetProcessDpiAwarenessContext(-4); // per-monitor v2, before any window: sizes are physical pixels
        bool browser = args.Contains("--browser"), verify = args.Contains("--verify-host");
        bool quiet = browser || verify; // these report on the console, never in a message box
        if (quiet) UseConsole(allowNew: browser && !verify);
        Options options;
        try { options = Options.Parse(args); }
        catch (ArgumentException error) { return Report($"{error.Message}\n\n{Options.Usage}", quiet, 1); }

        if (!SingleInstance.TryAcquire(SingleInstance.ProgramName, out SingleInstance? instance))
        {
            if (options.VerifyHost)
            {
                Console.Error.WriteLine("RoN-RV-Debugger is already running; close it before --verify-host.");
                return 1;
            }
            bool shown = DesktopWindow.BringExistingForward();
            Console.Error.WriteLine(shown ? "RoN-RV-Debugger is already running; its window is now in front." : "RoN-RV-Debugger is already running.");
            return 0;
        }
        int code;
        string? updated = null; // the exe to start once everything, the single-instance name included, is let go
        using (instance)
        {
            try
            {
                HostLog.Start(options.Home);
                HostLog.Write($"Starting RoN-RV-Debugger {HostContext.Version} from {Environment.ProcessPath} ({string.Join(' ', args)}).");
                AppSettings settings = AppSettings.Load(options.Home);
                RuntimePaths runtime = Runtime.Resolve(options);
                // Opened by hand (no command line): ask which model the agent runs on; tools and tests pass arguments.
                var context = new HostContext(options.Home, settings, new HostEvents(), runtime) { AskModel = args.Length == 0 };
                SetupService.RefreshWorkspace(context); // a new version's template reaches the saved workspace
                using JobObject? job = CreateJob();
                // The job holds the engine (and the game it starts), not the terminal: what Claude Code opens must outlive us.
                HostServer server = HostServer.Start(options, context);
                HostLog.Write($"Serving {server.Url} (build {runtime.Build}; page {runtime.Ui}).");
                EngineHost engine = EngineHost.ForProgram(context, options, job);
                nint owner = 0; // the window that owns the question box (none with --browser)
                var shutdown = new ShutdownOrder(
                    gameRunning: () => engine.GameRunningAsync(TimeSpan.FromSeconds(3)),
                    ask: question => MessageBoxW(owner, question, "RoN-RV-Debugger",
                        MbYesNo | MbIconWarning | MbDefButton2 | (owner == 0 ? MbTopMost | MbSetForeground : 0)) == IdYes,
                    stopTerminal: () => server.Terminal.StopAsync(),
                    stopEngine: engine.StopAsync,
                    stopEngineQuick: engine.StopForSessionEndAsync);
                var sessionEnd = new SessionEnd(() => engine.GameRunningAsync(TimeSpan.FromSeconds(2)), shutdown.EndSessionAsync);
                try
                {
                    if (settings.SetupDone) engine.Start(); // with the saved settings; setup starts it otherwise
                    if (!options.Browser && !options.VerifyHost) StartUpdating(context, options);
                    code = options.Browser
                        ? ServeBrowser(server, shutdown)
                        : RunWindow(server, context, options, window => { owner = window; return shutdown.Confirm(); }, sessionEnd);
                }
                finally
                {
                    // The close was confirmed (or the program fails). A swap of the exe under way ends first; then the
                    // terminal session, then the engine, then the server.
                    if (context.Updater is { } updater)
                    {
                        updater.FinishAsync().GetAwaiter().GetResult();
                        if (updater.RestartWanted) updated = updater.ExePath;
                    }
                    shutdown.StopAsync().GetAwaiter().GetResult();
                    server.Stop();
                    HostLog.Write("Stopped.");
                }
            }
            catch (Exception error)
            {
                HostLog.Write(error.ToString());
                string log = HostLog.FilePath is { } path ? $"\n\nHost log: {path}" : "";
                code = Report($"RoN-RV-Debugger stopped: {error.Message}{log}", quiet, 1);
            }
        }
        if (updated is not null) Restart(updated, args);
        return code;
    }

    /// <summary>Removes what an earlier update left, then looks for a newer version.</summary>
    private static void StartUpdating(HostContext context, Options options)
    {
        string? exe = Environment.ProcessPath;
        if (options.Dev is null && AppUpdater.IsPublishedExe(exe))
        {
            AppDownloader.CleanUp(Path.Combine(context.Home, UpdateCheck.DownloadFolder), HostContext.Version);
            ExeSwapper.Discard(exe!);
            // The version before stays beside the exe until this one has shown that it runs: its page reached the host.
            context.PageReached = () => _ = ExeSwapper.CleanUpOldAsync(exe!, TimeSpan.FromSeconds(15));
        }
        UpdateCheck.Start(context, options.Dev, exe);
    }

    /// <summary>Starts the updated exe with this run's arguments.</summary>
    private static void Restart(string exe, string[] args)
    {
        try { using var _ = Process.Start(Relaunch.StartInfo(exe, args)); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or IOException or InvalidOperationException)
        {
            HostLog.Write($"The updated program did not start: {e.Message}");
            Report(Relaunch.FailureText(exe, e.Message), quiet: false, 1);
        }
    }

    /// <summary>The job object for the engine and the game; without one (Windows refused) they are only stopped in order.</summary>
    private static JobObject? CreateJob()
    {
        try { return new JobObject(); }
        catch (System.ComponentModel.Win32Exception e)
        {
            HostLog.Write($"No job object for the children: {e.Message}");
            return null;
        }
    }

    /// <summary>The window; 2 when the WebView2 Runtime is missing. --verify-host: 0 once the page reached the host.</summary>
    private static int RunWindow(HostServer server, HostContext context, Options options, Func<nint, bool> confirmClose,
        SessionEnd sessionEnd)
    {
        if (DesktopWindow.RuntimeVersion(out string? problem) is null)
        {
            HostLog.Write($"The WebView2 Runtime is missing: {problem}");
            string text = "RoN-RV-Debugger's window needs the Microsoft Edge WebView2 Runtime, which this PC does not have.\n\n" +
                $"Get it from {DesktopWindow.RuntimeDownloadUrl}";
            Console.Error.WriteLine(text);
            if (!options.VerifyHost && MessageBoxW(0, text + "\n\nOpen that page now?", "RoN-RV-Debugger", MbYesNo | MbIconError) == IdYes)
            {
                try { using var _ = Process.Start(new ProcessStartInfo(DesktopWindow.RuntimeDownloadUrl) { UseShellExecute = true }); }
                catch (System.ComponentModel.Win32Exception e) { HostLog.Write($"Opening the download page failed: {e.Message}"); }
            }
            return 2;
        }
        new DesktopWindow(server, context, options) { ConfirmClose = confirmClose, SessionEnd = sessionEnd }.Run();
        if (options.VerifyHost)
        {
            HostLog.Write("Check passed: the window's page reached the host.");
            Console.WriteLine($"RoN-RV-Debugger {HostContext.Version}: the window's page reached the host.");
        }
        return 0;
    }

    /// <summary>--browser: prints the token link and serves until Ctrl+C (and a Yes when a game runs).</summary>
    private static int ServeBrowser(HostServer server, ShutdownOrder shutdown)
    {
        using var stop = new ManualResetEventSlim();
        ConsoleCancelEventHandler onCancel = (_, e) =>
        {
            e.Cancel = true;
            stop.Set();
        };
        Console.CancelKeyPress += onCancel;
        try
        {
            // The token link, not the plain address: only who reads this console can open the page (it sets the cookie).
            Console.WriteLine($"RoN-RV-Debugger {HostContext.Version}: {server.LaunchUrl}");
            Console.WriteLine("Open that address in a browser; it carries this session's key, so keep it to yourself. Ctrl+C stops.");
            while (true)
            {
                stop.Wait();
                stop.Reset();
                if (shutdown.Confirm()) break;
                Console.WriteLine("Not stopped: the game goes on. Ctrl+C stops.");
            }
        }
        finally
        {
            Console.CancelKeyPress -= onCancel;
        }
        HostLog.Write("Ctrl+C: stopping.");
        return 0;
    }

    /// <summary>
    /// A WinExe starts without a console. Use the one it was started from (so Ctrl+C reaches it), or with
    /// <paramref name="allowNew"/> open one; output that is redirected to a file or pipe stays there.
    /// </summary>
    private static void UseConsole(bool allowNew)
    {
        nint output = GetStdHandle(StdOutputHandle), error = GetStdHandle(StdErrorHandle);
        bool redirected = IsUsable(output);
        if (AttachConsole(AttachParentProcess))
        {
            if (IsUsable(output)) SetStdHandle(StdOutputHandle, output);
            if (IsUsable(error)) SetStdHandle(StdErrorHandle, error);
        }
        else if (allowNew && !redirected)
        {
            AllocConsole();
        }
    }

    private static bool IsUsable(nint handle) => handle != 0 && handle != -1 && GetFileType(handle) != FileTypeUnknown;

    /// <summary>Tells the person: on the error output, and in a message box unless the run is a quiet one.</summary>
    private static int Report(string text, bool quiet, int code)
    {
        Console.Error.WriteLine(text);
        if (!quiet) MessageBoxW(0, text, "RoN-RV-Debugger", MbIconError);
        return code;
    }

    private const uint MbYesNo = 0x4, MbIconError = 0x10, MbIconWarning = 0x30, MbDefButton2 = 0x100, MbSetForeground = 0x10000,
        MbTopMost = 0x40000;
    private const int IdYes = 6, StdOutputHandle = -11, StdErrorHandle = -12, AttachParentProcess = -1;
    private const uint FileTypeUnknown = 0;

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(nint owner, string text, string caption, uint type);
    [DllImport("user32.dll")] private static extern bool SetProcessDpiAwarenessContext(nint context);
    [DllImport("kernel32.dll")] private static extern bool AttachConsole(int processId);
    [DllImport("kernel32.dll")] private static extern bool AllocConsole();
    [DllImport("kernel32.dll")] private static extern nint GetStdHandle(int which);
    [DllImport("kernel32.dll")] private static extern bool SetStdHandle(int which, nint handle);
    [DllImport("kernel32.dll")] private static extern uint GetFileType(nint handle);
}
