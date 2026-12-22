using System.Security.Cryptography;

namespace RoNRVDebugger.Tests;

public sealed class ExeSwapperTests : IDisposable
{
    private readonly TempDir dir = new();
    private readonly string exe, download;
    private readonly AppAsset asset;

    public ExeSwapperTests()
    {
        exe = dir.PathOf("RoN-Debugger.exe");
        download = dir.PathOf("download.exe");
        File.WriteAllText(exe, "old version");
        File.WriteAllText(download, "new version");
        asset = new AppAsset(FakeRelease.Url, 11, Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(download))));
    }

    public void Dispose() => dir.Dispose();

    private string Old => exe + ".old";
    private string New => exe + ".new";

    private Task Stage(Action<string, string>? copy = null) => ExeSwapper.StageAsync(download, asset, exe, copy);

    /// <summary>A rename that fails for the renames named by their source's ending.</summary>
    private static Action<string, string> Failing(params string[] sources) => (source, target) =>
    {
        if (sources.Any(end => source.EndsWith(end, StringComparison.Ordinal))) throw new IOException("The file is in use.");
        File.Move(source, target);
    };

    [Fact]
    public async Task The_checked_copy_takes_the_exes_place_and_the_old_one_is_kept()
    {
        File.WriteAllText(Old, "older still"); // a program that runs from the exe may replace it
        File.WriteAllText(New, "left by an interrupted run");
        await Stage();
        Assert.Equal("old version", File.ReadAllText(exe)); // nothing renamed yet
        Assert.Equal("new version", File.ReadAllText(New));
        Assert.Equal("older still", File.ReadAllText(Old));

        ExeSwapper.Commit(exe);

        Assert.Equal("new version", File.ReadAllText(exe));
        Assert.Equal("old version", File.ReadAllText(Old));
        Assert.False(File.Exists(New));
    }

    [Fact]
    public async Task A_download_that_does_not_match_leaves_the_exe_and_no_copy()
    {
        File.WriteAllText(download, "tampered!!!");
        var error = await Assert.ThrowsAsync<AppUpdateException>(() => Stage());
        Assert.Contains("did not match", error.Message);
        File.Delete(download);
        await Assert.ThrowsAsync<AppUpdateException>(() => Stage());
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(New));
        Assert.False(File.Exists(Old));
    }

    [Theory]
    [InlineData(false, "disk is full")]
    [InlineData(true, "folder cannot be written")]
    public async Task A_copy_that_fails_leaves_the_exe_and_no_copy(bool denied, string says)
    {
        File.WriteAllText(Old, "older still");
        var error = await Assert.ThrowsAsync<AppUpdateException>(() => Stage((_, target) =>
        {
            File.WriteAllText(target, "half");
            throw denied ? new UnauthorizedAccessException() : new IOException("The disk is full.");
        }));
        Assert.Contains(says, error.Message);
        Assert.False(error.Final);
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.Equal("older still", File.ReadAllText(Old));
        Assert.False(File.Exists(New));
    }

    [Fact]
    public async Task When_the_new_file_cannot_take_the_name_the_old_exe_is_put_back()
    {
        await Stage();
        var error = Assert.Throws<AppUpdateException>(() => ExeSwapper.Commit(exe, Failing(".new")));
        Assert.False(error.Final);
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(Old));
        Assert.False(File.Exists(New));
    }

    [Fact]
    public async Task When_the_old_exe_cannot_be_put_back_it_stays_and_the_message_says_what_to_do()
    {
        await Stage();
        var error = Assert.Throws<AppUpdateException>(() => ExeSwapper.Commit(exe, Failing(".new", ".old")));
        Assert.True(error.Final);
        Assert.Contains("delete RoN-Debugger.exe", error.Message);
        Assert.Contains("rename RoN-Debugger.exe.old to RoN-Debugger.exe", error.Message);
        Assert.Equal("old version", File.ReadAllText(Old));

        // Without an exe at its path nothing is removed, whoever asks again.
        await Stage();
        Assert.Throws<AppUpdateException>(() => ExeSwapper.Commit(exe));
        Assert.Equal("old version", File.ReadAllText(Old));
    }

    [Fact]
    public async Task A_locked_old_exe_stops_the_swap_before_anything_moves()
    {
        File.WriteAllText(Old, "older still");
        await Stage();
        using (new FileStream(Old, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            var error = Assert.Throws<AppUpdateException>(() => ExeSwapper.Commit(exe));
            Assert.Contains("RoN-Debugger.exe.old", error.Message);
            Assert.DoesNotContain("folder cannot be written", error.Message);
        }
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(New));
    }

    [Fact]
    public async Task A_copy_left_by_an_interrupted_run_is_removed()
    {
        File.WriteAllText(New, "half");
        ExeSwapper.Discard(exe);
        Assert.False(File.Exists(New));
        ExeSwapper.Discard(exe); // nothing to remove

        File.WriteAllText(New, "half");
        using (new FileStream(New, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            await Assert.ThrowsAsync<AppUpdateException>(() => Stage());
        }
        Assert.Equal("old version", File.ReadAllText(exe));
    }

    [Fact]
    public async Task Clean_up_waits_for_the_old_process_to_let_go()
    {
        File.WriteAllText(Old, "old");
        var held = new FileStream(Old, FileMode.Open, FileAccess.Read, FileShare.None);
        Assert.False(await ExeSwapper.CleanUpOldAsync(exe, TimeSpan.FromMilliseconds(300)));
        Task<bool> cleaning = ExeSwapper.CleanUpOldAsync(exe, TimeSpan.FromSeconds(10));
        await Task.Delay(300);
        held.Dispose();
        Assert.True(await cleaning);
        Assert.False(File.Exists(Old));
        Assert.True(await ExeSwapper.CleanUpOldAsync(exe, TimeSpan.Zero)); // nothing to remove
    }
}
