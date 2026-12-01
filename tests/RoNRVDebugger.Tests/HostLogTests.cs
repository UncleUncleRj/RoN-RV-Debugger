namespace RoNRVDebugger.Tests;

public sealed class HostLogTests : IDisposable
{
    private readonly TempDir dir = new();

    public void Dispose() => dir.Dispose();

    [Fact]
    public void Each_start_takes_the_next_free_number_of_the_day()
    {
        string folder = dir.Folder("logs");
        File.WriteAllText(Path.Combine(folder, "2026-12-01-001-host.log"), "kept");
        File.WriteAllText(Path.Combine(folder, "2026-12-01-002-host.log"), "kept");
        File.WriteAllText(Path.Combine(folder, "2026-11-30-007-host.log"), "kept");
        var day = new DateTime(2026, 12, 1, 23, 59, 0);

        string first = HostLog.NextFree(folder, day);
        string second = HostLog.NextFree(folder, day);

        Assert.Equal(Path.Combine(folder, "2026-12-01-003-host.log"), first);
        Assert.Equal(Path.Combine(folder, "2026-12-01-004-host.log"), second);
        Assert.True(File.Exists(first));
        Assert.Equal("kept", File.ReadAllText(Path.Combine(folder, "2026-12-01-002-host.log")));
        Assert.Equal(Path.Combine(folder, "2026-12-02-001-host.log"), HostLog.NextFree(folder, day.AddMinutes(1)));
    }
}
