namespace RoNRVDebugger;

/// <summary>
/// An update from the offer to the restart. It downloads at once; a press applies it, once the download is checked:
/// the copy beside the exe, the question closing asks, the two renames, then the window's close. The program starts the
/// new copy when <see cref="RestartWanted"/>. <paramref name="changed"/> gets <see cref="View"/> after every change, one
/// call at a time and never an older view after a newer one. <paramref name="copy"/> and <paramref name="move"/> replace
/// the swap's file calls.
/// </summary>
internal sealed class AppUpdater(UpdateInfo update, AppDownloader downloader, string exe, Func<IUpdateWindow?> window,
    Action<Dictionary<string, object?>> changed, Action<string, string>? copy = null, Action<string, string>? move = null)
{
    private readonly AppAsset asset = update.Asset ?? throw new ArgumentException("This release has no program file.");
    private readonly Lock gate = new();
    private readonly Lock announcing = new(); // held around view and call together, so calls keep the changes' order
    private readonly CancellationTokenSource closing = new();
    private Task download = Task.CompletedTask, apply = Task.CompletedTask;
    private bool applying;
    private string? file;

    /// <summary>
    /// downloading, waiting (pressed, not yet asked), ready, restarting, download-failed, apply-failed, apply-stuck
    /// (the old version could not be put back: no further press).
    /// </summary>
    public string State { get; private set; } = "downloading";

    /// <summary>The download's share done, 0 to 100.</summary>
    public int Percent { get; private set; }

    /// <summary>Why the last apply failed.</summary>
    public string? Error { get; private set; }

    /// <summary>The exe was replaced and the window closed for it.</summary>
    public bool RestartWanted { get; private set; }

    public string ExePath => exe;

    /// <summary>
    /// Whether this copy can install the release itself: it has a program file, and the copy is the published single
    /// exe (not --dev, not a build folder, where the program's DLL lies beside the exe).
    /// </summary>
    public static bool CanUpdate(UpdateInfo update, string? dev, string? exePath) =>
        update.Asset is not null && dev is null && IsPublishedExe(exePath);

    /// <summary>Whether the path is the single published exe.</summary>
    public static bool IsPublishedExe(string? exePath) =>
        exePath is not null && Path.GetDirectoryName(exePath) is { } folder &&
        !Path.GetFileName(exePath).Equals("dotnet.exe", StringComparison.OrdinalIgnoreCase) &&
        !File.Exists(Path.Combine(folder, typeof(AppUpdater).Assembly.GetName().Name + ".dll"));

    /// <summary>What the page shows (/host/info update, and the host event of type update).</summary>
    public Dictionary<string, object?> View()
    {
        lock (gate)
            return new()
            {
                ["version"] = update.Version, ["url"] = update.Url, ["state"] = State, ["progress"] = Percent,
                ["error"] = Error
            };
    }

    public void Start() => download = Task.Run(DownloadAsync);

    /// <summary>Tells <paramref name="changed"/> where the update stands.</summary>
    public void Announce()
    {
        lock (announcing) changed(View());
    }

    /// <summary>
    /// Apply &amp; Restart. False when there is nothing to apply: no window, the download failed, or a swap left the exe's
    /// path without the program.
    /// </summary>
    public bool Press()
    {
        lock (gate)
        {
            if (window() is null || State is "download-failed" or "apply-stuck") return false;
            if (applying || State is "waiting" or "restarting") return true;
            if (State == "downloading") State = "waiting";
            else BeginApply();
        }
        Announce();
        return true;
    }

    /// <summary>The program closes: stops the download, and waits for a swap under way, which must not be cut off.</summary>
    public async Task FinishAsync()
    {
        closing.Cancel();
        await download.ConfigureAwait(false);
        Task last;
        lock (gate) last = apply;
        await last.ConfigureAwait(false);
    }

    private void BeginApply() // under the gate
    {
        applying = true;
        (State, Error) = ("waiting", null);
        apply = Task.Run(ApplyAsync);
    }

    private async Task DownloadAsync()
    {
        try
        {
            string path = await downloader.DownloadAsync(update.Version, asset, Progress, closing.Token).ConfigureAwait(false);
            HostLog.Write($"The update {update.Version} is downloaded.");
            lock (gate)
            {
                file = path;
                Percent = 100;
                if (State == "waiting") BeginApply();
                else State = "ready";
            }
        }
        catch (OperationCanceledException) when (closing.IsCancellationRequested) { return; }
        catch (Exception e)
        {
            HostLog.Write($"The update {update.Version} did not download: {e.Message}");
            lock (gate) State = "download-failed";
        }
        Announce();
    }

    private void Progress(long bytes)
    {
        int percent = (int)Math.Min(100, bytes * 100 / asset.Size);
        lock (gate)
        {
            if (percent == Percent) return;
            Percent = percent;
        }
        Announce();
    }

    private async Task ApplyAsync()
    {
        try
        {
            // All that takes time comes before the question, so that no game starts between the answer and the close.
            await ExeSwapper.StageAsync(file!, asset, exe, copy).ConfigureAwait(false);
            BundledAssemblies.Load();
            if (window() is not { } on || !await on.ConfirmCloseAsync().ConfigureAwait(false))
            {
                ExeSwapper.Discard(exe);
                Settle("ready", null);
                return;
            }
            Settle("restarting", null, done: false);
            ExeSwapper.Commit(exe, move);
            HostLog.Write($"{exe} is now version {update.Version}; closing to restart.");
            RestartWanted = await on.CloseAsync().ConfigureAwait(false);
        }
        catch (Exception e)
        {
            HostLog.Write($"Applying the update failed: {e}");
            Settle(e is AppUpdateException { Final: true } ? "apply-stuck" : "apply-failed",
                e is AppUpdateException ? e.Message : AppUpdateException.Prefix + e.Message);
        }
    }

    private void Settle(string state, string? error, bool done = true)
    {
        lock (gate)
        {
            State = state;
            Error = error;
            if (done) applying = false;
        }
        Announce();
    }
}
