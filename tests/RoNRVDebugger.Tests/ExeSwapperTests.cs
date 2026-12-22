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

    [Fact]
    public async Task The_download_takes_the_exes_place_and_the_old_one_is_kept()
    {
        File.WriteAllText(Old, "older still");
        await ExeSwapper.SwapAsync(download, asset, exe);
        Assert.Equal("new version", File.ReadAllText(exe));
        Assert.Equal("old version", File.ReadAllText(Old));
    }

    [Fact]
    public async Task A_download_that_no_longer_matches_changes_nothing()
    {
        File.WriteAllText(download, "tampered!!!");
        var error = await Assert.ThrowsAsync<AppUpdateException>(() => ExeSwapper.SwapAsync(download, asset, exe));
        Assert.Contains("did not match", error.Message);
        File.Delete(download);
        await Assert.ThrowsAsync<AppUpdateException>(() => ExeSwapper.SwapAsync(download, asset, exe));
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(Old));
    }

    [Theory]
    [InlineData(false, "disk is full")]
    [InlineData(true, "folder cannot be written")]
    public async Task A_copy_that_fails_puts_the_old_exe_back(bool denied, string says)
    {
        var error = await Assert.ThrowsAsync<AppUpdateException>(() => ExeSwapper.SwapAsync(download, asset, exe, (_, target) =>
        {
            File.WriteAllText(target, "half");
            throw denied ? new UnauthorizedAccessException() : new IOException("The disk is full.");
        }));
        Assert.Contains(says, error.Message);
        Assert.Equal("old version", File.ReadAllText(exe));
        Assert.False(File.Exists(Old));
    }

    [Fact]
    public async Task When_the_old_exe_cannot_be_put_back_the_message_says_how()
    {
        FileStream? held = null;
        try
        {
            var error = await Assert.ThrowsAsync<AppUpdateException>(() => ExeSwapper.SwapAsync(download, asset, exe, (_, target) =>
            {
                held = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None); // an antivirus holds it
                throw new IOException("The file is in use.");
            }));
            Assert.Contains("rename RoN-Debugger.exe.old to RoN-Debugger.exe", error.Message);
            Assert.Equal("old version", File.ReadAllText(Old));
        }
        finally { held?.Dispose(); }
    }

    [Fact]
    public async Task A_locked_old_exe_stops_the_swap_before_anything_moves()
    {
        File.WriteAllText(Old, "older still");
        using (new FileStream(Old, FileMode.Open, FileAccess.Read, FileShare.None))
        {
            var error = await Assert.ThrowsAsync<AppUpdateException>(() => ExeSwapper.SwapAsync(download, asset, exe));
            Assert.Contains("RoN-Debugger.exe.old", error.Message);
            Assert.DoesNotContain("folder cannot be written", error.Message);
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
