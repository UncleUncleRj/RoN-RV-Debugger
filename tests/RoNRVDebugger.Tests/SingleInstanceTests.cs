namespace RoNRVDebugger.Tests;

public sealed class SingleInstanceTests
{
    [Fact]
    public void Second_acquire_fails_while_first_holds()
    {
        string name = "test-" + Guid.NewGuid().ToString("N");

        Assert.True(SingleInstance.TryAcquire(name, out SingleInstance? first));
        Assert.NotNull(first);
        Assert.False(SingleInstance.TryAcquire(name, out SingleInstance? second));
        Assert.Null(second);
        Assert.False(SingleInstance.TryAcquire(name, out _));

        first.Dispose();

        Assert.True(SingleInstance.TryAcquire(name, out SingleInstance? third));
        third!.Dispose();
    }
}
