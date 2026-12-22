using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>When a newer release is one the program can install itself, and when it stays a link to its page.</summary>
public sealed class AppOfferTests
{
    private static readonly string Digest = "sha256:" + new string('a', 64);

    private static UpdateInfo? Read(string tag = "v1.4.0", string name = "RoN-Debugger.exe", long size = 10,
        string? digest = "default", string url = FakeRelease.Url)
    {
        var asset = new Dictionary<string, object?> { ["name"] = name, ["size"] = size, ["browser_download_url"] = url };
        if (digest is not null) asset["digest"] = digest == "default" ? Digest : digest;
        string json = JsonSerializer.Serialize(new
        {
            tag_name = tag,
            html_url = UpdateCheck.ReleasesUrl + "tag/" + tag,
            assets = new[] { new Dictionary<string, object?> { ["name"] = "notes.txt" }, asset }
        });
        using JsonDocument document = JsonDocument.Parse(json);
        return UpdateCheck.FromRelease(document.RootElement, "1.3.0");
    }

    [Fact]
    public void A_newer_release_with_the_exe_carries_it()
    {
        UpdateInfo update = Read()!;
        Assert.Equal("1.4.0", update.Version);
        Assert.Equal(new AppAsset(FakeRelease.Url, 10, new string('a', 64)), update.Asset);
    }

    [Theory]
    [InlineData("v1.3.0")]
    [InlineData("v1.2.9")]
    public void A_release_that_is_not_newer_is_nothing(string tag) => Assert.Null(Read(tag: tag));

    [Theory]
    [InlineData("RoN-RV-Debugger.exe", 10, "default", FakeRelease.Url)]
    [InlineData("ron-debugger.exe", 10, "default", FakeRelease.Url)]
    [InlineData("RoN-Debugger.exe", 0, "default", FakeRelease.Url)]
    [InlineData("RoN-Debugger.exe", 10, null, FakeRelease.Url)]
    [InlineData("RoN-Debugger.exe", 10, "md5:aaaa", FakeRelease.Url)]
    [InlineData("RoN-Debugger.exe", 10, "sha256:abc", FakeRelease.Url)]
    [InlineData("RoN-Debugger.exe", 10, "default", "https://example.com/RoN-Debugger.exe")]
    [InlineData("RoN-Debugger.exe", 10, "default", "http://github.com/UncleUncleRj/RoN-RV-Debugger/releases/download/v1.4.0/RoN-Debugger.exe")]
    [InlineData("RoN-Debugger.exe", 10, "default", "https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/download/../../../../other/repo/x.exe")]
    public void Without_a_usable_asset_the_release_is_only_a_link(string name, long size, string? digest, string url)
    {
        UpdateInfo update = Read(name: name, size: size, digest: digest, url: url)!;
        Assert.Null(update.Asset);
        Assert.Equal(UpdateCheck.ReleasesUrl + "tag/v1.4.0", update.Url);
    }

    [Fact]
    public void Only_the_published_single_exe_updates_itself()
    {
        using var dir = new TempDir();
        string exe = Path.Combine(dir.Folder("published"), "RoN-Debugger.exe");
        string built = Path.Combine(dir.Folder("built"), "RoN-Debugger.exe");
        File.WriteAllText(Path.Combine(Path.GetDirectoryName(built)!, "RoN-Debugger.dll"), "");
        var update = new UpdateInfo("1.4.0", UpdateCheck.ReleasesUrl + "latest", new AppAsset(FakeRelease.Url, 1, new string('a', 64)));

        Assert.True(AppUpdater.CanUpdate(update, dev: null, exe));
        Assert.False(AppUpdater.CanUpdate(update with { Asset = null }, dev: null, exe));
        Assert.False(AppUpdater.CanUpdate(update, dev: @"C:\repo", exe));
        Assert.False(AppUpdater.CanUpdate(update, dev: null, built));
        Assert.False(AppUpdater.CanUpdate(update, dev: null, @"C:\Program Files\dotnet\dotnet.exe"));
        Assert.False(AppUpdater.CanUpdate(update, dev: null, null));
    }

    [Fact]
    public void A_start_that_fails_says_what_to_do()
    {
        using var dir = new TempDir();
        string exe = dir.PathOf("RoN-Debugger.exe");

        string gone = Relaunch.FailureText(exe, "not found");
        Assert.Contains("rename RoN-Debugger.exe.old to RoN-Debugger.exe", gone);
        Assert.DoesNotContain("yourself", gone);

        File.WriteAllText(exe, "new");
        string there = Relaunch.FailureText(exe, "denied");
        Assert.Contains($"Open {exe} yourself", there);
        Assert.Contains(ExeSwapper.OldPath(exe), there);
    }

    [Fact]
    public void The_new_copy_starts_at_the_same_path_with_the_same_arguments()
    {
        string[] args = ["--home", @"C:\Zoë folder\home", "--port", "0"];
        var start = Relaunch.StartInfo(@"C:\apps\RoN-Debugger.exe", args);
        Assert.Equal(@"C:\apps\RoN-Debugger.exe", start.FileName);
        Assert.Equal(args, start.ArgumentList);
        Assert.False(start.UseShellExecute);
    }
}
