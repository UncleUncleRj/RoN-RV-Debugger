namespace RoNRVDebugger.Tests;

/// <summary>The window an update asks and closes: what the person answers, and what was done to it.</summary>
internal sealed class FakeUpdateWindow : IUpdateWindow
{
    public Func<Task<bool>> Answer { get; set; } = () => Task.FromResult(true);
    public int Asked, Closed;

    public Task<bool> ConfirmCloseAsync()
    {
        Interlocked.Increment(ref Asked);
        return Answer();
    }

    public Task<bool> CloseAsync()
    {
        Interlocked.Increment(ref Closed);
        return Task.FromResult(true);
    }
}
