namespace RoNRVDebugger.Tests;

public sealed class AppDownloaderTests : IDisposable
{
    private readonly TempDir dir = new();

    public void Dispose() => dir.Dispose();

    private string Root => dir.PathOf("app-update");

    private Task<string> Get(FakeRelease release, AppAsset? asset = null, TimeSpan? stall = null, List<long>? progress = null) =>
        new AppDownloader(new HttpClient(release), Root, stall)
            .DownloadAsync("1.4.0", asset ?? release.Asset, n => progress?.Add(n), CancellationToken.None);

    private string[] Left() => Directory.Exists(Root) ? Directory.GetFiles(Root, "*", SearchOption.AllDirectories) : [];

    [Fact]
    public async Task A_good_download_lands_in_the_versions_folder()
    {
        var release = new FakeRelease();
        var progress = new List<long>();

        string file = await Get(release, progress: progress);

        Assert.Equal(Path.Combine(Root, "v1.4.0", "RoN-Debugger.exe"), file);
        Assert.Equal(release.Body, File.ReadAllBytes(file));
        Assert.Equal([file], Left());
        Assert.Equal(release.Body.Length, progress[^1]);
        Assert.Contains("RoN-RV-Debugger", release.Asked!.Headers.UserAgent.ToString());
    }

    [Fact]
    public async Task A_checked_file_is_used_again_and_a_changed_one_is_fetched_again()
    {
        var release = new FakeRelease();
        string file = await Get(release);
        Assert.Equal(file, await Get(release));
        Assert.Equal(1, release.Requests);

        File.WriteAllText(file, "damaged");
        await Get(release);
        Assert.Equal(2, release.Requests);
        Assert.Equal(release.Body, File.ReadAllBytes(file));
    }

    [Theory]
    [InlineData("cut")]
    [InlineData("stall")]
    public async Task A_download_that_breaks_off_leaves_nothing(string how)
    {
        var release = new FakeRelease { SendOnly = 1000, Then = how };
        await Assert.ThrowsAsync<AppUpdateException>(() => Get(release, stall: TimeSpan.FromMilliseconds(200)));
        Assert.Empty(Left());
    }

    [Fact]
    public async Task A_wrong_size_or_digest_or_status_leaves_nothing()
    {
        var release = new FakeRelease();
        foreach (AppAsset wrong in new[]
        {
            release.Asset with { Size = release.Body.Length + 1 },
            release.Asset with { Size = release.Body.Length - 1 },
            release.Asset with { Sha256 = new string('0', 64) }
        })
        {
            await Assert.ThrowsAsync<AppUpdateException>(() => Get(release, wrong));
            Assert.Empty(Left());
        }
        await Assert.ThrowsAsync<AppUpdateException>(() => Get(new FakeRelease { Status = System.Net.HttpStatusCode.NotFound }));
        Assert.Empty(Left());
    }

    [Fact]
    public void Clean_up_keeps_only_newer_downloads()
    {
        foreach (string name in new[] { "v1.3.0", "v1.2.0", "junk", "v1.4.0" })
        {
            string folder = dir.Folder(Path.Combine("app-update", name));
            File.WriteAllText(Path.Combine(folder, "RoN-Debugger.exe"), name);
        }
        File.WriteAllText(Path.Combine(Root, "v1.4.0", "RoN-Debugger.exe.part"), "half");

        AppDownloader.CleanUp(Root, "1.3.0");

        Assert.Equal([Path.Combine(Root, "v1.4.0", "RoN-Debugger.exe")], Left());
        Assert.Equal([Path.Combine(Root, "v1.4.0")], Directory.GetDirectories(Root));
        AppDownloader.CleanUp(dir.PathOf("no such folder"), "1.3.0");
    }
}
