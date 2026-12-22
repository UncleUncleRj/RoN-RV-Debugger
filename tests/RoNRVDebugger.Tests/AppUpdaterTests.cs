namespace RoNRVDebugger.Tests;

public sealed class AppUpdaterTests : IDisposable
{
    private readonly TempDir dir = new();
    private readonly FakeUpdateWindow window = new();
    private readonly string exe;

    public AppUpdaterTests()
    {
        exe = dir.PathOf("RoN-Debugger.exe");
        File.WriteAllText(exe, "old version");
    }

    public void Dispose() => dir.Dispose();

    private AppUpdater Updater(FakeRelease release, Action<string, string>? copy = null, Action<string, string>? move = null,
        Action<string>? announced = null)
    {
        AppUpdater? updater = null;
        updater = new AppUpdater(new UpdateInfo("1.4.0", UpdateCheck.ReleasesUrl + "tag/v1.4.0", release.Asset),
            new AppDownloader(new HttpClient(release), dir.PathOf("app-update")), exe, () => window,
            view => announced?.Invoke((string)view["state"]!), copy, move);
        return updater;
    }

    private static async Task Until(Func<bool> done)
    {
        for (int i = 0; i < 500 && !done(); i++) await Task.Delay(10);
        Assert.True(done(), "not reached in 5 s");
    }

    [Fact]
    public async Task A_download_gets_ready_and_apply_swaps_closes_and_wants_the_restart()
    {
        var release = new FakeRelease();
        AppUpdater updater = Updater(release);
        Assert.Equal("downloading", updater.State);
        updater.Start();
        await Until(() => updater.State == "ready");
        Assert.Equal(100, updater.Percent);
        Assert.Equal("old version", File.ReadAllText(exe)); // nothing happens unasked

        Assert.True(updater.Press());
        await Until(() => updater.RestartWanted);

        Assert.Equal("restarting", updater.State);
        Assert.Equal(release.Body, File.ReadAllBytes(exe));
        Assert.Equal((1, 1), (window.Asked, window.Closed));
        await updater.FinishAsync();
    }

    [Fact]
    public async Task A_press_during_the_download_waits_for_it()
    {
        var gate = new TaskCompletionSource();
        AppUpdater updater = Updater(new FakeRelease { Release = gate.Task });
        updater.Start();
        Assert.True(updater.Press());
        Assert.Equal("waiting", updater.State);
        Assert.True(updater.Press());
        Assert.Equal(0, window.Asked);

        gate.SetResult();
        await Until(() => updater.RestartWanted);
        Assert.Equal((1, 1), (window.Asked, window.Closed));
    }

    [Fact]
    public async Task No_to_the_question_leaves_everything_as_it_was()
    {
        window.Answer = () => Task.FromResult(false); // a game runs and the person keeps it
        AppUpdater updater = Updater(new FakeRelease());
        updater.Start();
        await Until(() => updater.State == "ready");

        updater.Press();
        await Until(() => window.Asked == 1 && updater.State == "ready");

        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(exe + ".old"));
        Assert.Equal(0, window.Closed);
        Assert.False(updater.RestartWanted);
        window.Answer = () => Task.FromResult(true);
        updater.Press();
        await Until(() => updater.RestartWanted);
    }

    [Fact]
    public async Task Presses_while_the_question_is_up_ask_once()
    {
        var answer = new TaskCompletionSource<bool>();
        window.Answer = () => answer.Task;
        AppUpdater updater = Updater(new FakeRelease());
        updater.Start();
        await Until(() => updater.State == "ready");

        updater.Press();
        await Until(() => window.Asked == 1);
        updater.Press();
        updater.Press();
        answer.SetResult(true);
        await Until(() => updater.RestartWanted);

        Assert.Equal((1, 1), (window.Asked, window.Closed));
    }

    [Fact]
    public async Task A_failed_swap_says_why_and_may_be_pressed_again()
    {
        bool full = true;
        AppUpdater updater = Updater(new FakeRelease(), (source, target) =>
        {
            if (full) throw new IOException("The disk is full.");
            File.Copy(source, target);
        });
        updater.Start();
        await Until(() => updater.State == "ready");

        updater.Press();
        await Until(() => updater.State == "apply-failed");
        Assert.Contains("The disk is full.", updater.Error);
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.Equal(0, window.Closed);

        full = false;
        updater.Press();
        await Until(() => updater.RestartWanted);
        Assert.Null(updater.Error);
    }

    [Fact]
    public async Task After_a_restore_that_failed_no_press_touches_the_old_exe()
    {
        int renames = 0;
        AppUpdater updater = Updater(new FakeRelease(), move: (source, target) =>
        {
            renames++;
            if (!source.EndsWith("RoN-Debugger.exe", StringComparison.Ordinal)) throw new IOException("The file is in use.");
            File.Move(source, target);
        });
        updater.Start();
        await Until(() => updater.State == "ready");
        updater.Press();
        await Until(() => updater.State == "apply-stuck");
        Assert.Contains("rename RoN-Debugger.exe.old", updater.Error);
        int done = renames;

        Assert.False(updater.Press());
        Assert.False(updater.Press());
        await updater.FinishAsync();

        Assert.Equal(done, renames);
        Assert.Equal("apply-stuck", updater.State);
        Assert.Equal("old version", File.ReadAllText(exe + ".old"));
        Assert.False(File.Exists(exe + ".new"));
        Assert.False(updater.RestartWanted);
    }

    [Fact]
    public async Task The_question_comes_after_the_copy_and_right_before_the_renames()
    {
        var release = new FakeRelease();
        (string Exe, bool Copy, string State)? then = null;
        AppUpdater? updater = null;
        window.Answer = () =>
        {
            then = (File.ReadAllText(exe), File.Exists(exe + ".new"), updater!.State);
            return Task.FromResult(false);
        };
        updater = Updater(release);
        updater.Start();
        await Until(() => updater.State == "ready");

        updater.Press();
        await Until(() => window.Asked == 1 && updater.State == "ready");

        Assert.Equal(("old version", true, "waiting"), then);
        Assert.False(File.Exists(exe + ".new")); // no: the copy goes again
        Assert.False(File.Exists(exe + ".old"));
    }

    [Fact]
    public async Task No_after_a_failed_apply_returns_to_ready()
    {
        bool full = true;
        AppUpdater updater = Updater(new FakeRelease(), (source, target) =>
        {
            if (full) throw new IOException("The disk is full.");
            File.Copy(source, target);
        });
        updater.Start();
        await Until(() => updater.State == "ready");
        updater.Press();
        await Until(() => updater.State == "apply-failed");
        Assert.Equal(0, window.Asked); // nothing to ask about when the copy failed

        full = false;
        window.Answer = () => Task.FromResult(false);
        updater.Press();
        await Until(() => window.Asked == 1 && updater.State == "ready");
        Assert.Null(updater.Error);
    }

    [Fact]
    public async Task A_state_never_arrives_after_a_newer_one()
    {
        var announced = new List<string>();
        using var held = new ManualResetEventSlim();
        using var holding = new ManualResetEventSlim();
        var answer = new TaskCompletionSource<bool>();
        window.Answer = () => answer.Task;
        AppUpdater updater = Updater(new FakeRelease(), announced: state =>
        {
            if (state == "waiting" && !holding.IsSet)
            {
                holding.Set();
                held.Wait(TimeSpan.FromSeconds(10)); // a slow publisher of the older state
            }
            lock (announced) announced.Add(state);
        });
        updater.Start();
        await Until(() => updater.State == "ready");
        Task press = Task.Run(updater.Press);
        Assert.True(holding.Wait(TimeSpan.FromSeconds(5)));
        answer.SetResult(true); // the apply goes on and changes the state meanwhile
        await Until(() => updater.State == "restarting");
        held.Set();
        await press;
        await Until(() => updater.RestartWanted);
        await updater.FinishAsync();

        lock (announced)
        {
            Assert.Equal("restarting", announced[^1]);
            Assert.True(announced.LastIndexOf("waiting") < announced.IndexOf("restarting"));
        }
    }

    [Fact]
    public async Task A_failed_download_cannot_be_applied()
    {
        AppUpdater updater = Updater(new FakeRelease { SendOnly = 10 });
        updater.Start();
        await Until(() => updater.State == "download-failed");
        Assert.False(updater.Press());
        Assert.Equal(0, window.Asked);
    }

    [Fact]
    public async Task Closing_during_the_download_stops_it_and_leaves_no_part_file()
    {
        var release = new FakeRelease { SendOnly = 1000, Then = "stall" };
        AppUpdater updater = Updater(release);
        updater.Start();
        updater.Press();
        await Until(() => Directory.Exists(dir.PathOf("app-update")) &&
            Directory.GetFiles(dir.PathOf("app-update"), "*.part", SearchOption.AllDirectories).Length == 1);

        await updater.FinishAsync().WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Empty(Directory.GetFiles(dir.PathOf("app-update"), "*", SearchOption.AllDirectories));
        Assert.False(updater.RestartWanted);
        Assert.Equal(0, window.Asked);
    }
}
