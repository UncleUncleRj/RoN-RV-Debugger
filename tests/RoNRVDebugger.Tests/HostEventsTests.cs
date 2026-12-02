namespace RoNRVDebugger.Tests;

public sealed class HostEventsTests
{
    private static async Task<string> NextAsync(HostEvents.Subscription subscription)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        return await subscription.Reader.ReadAsync(timeout.Token);
    }

    private sealed record AgentEvent(string Type, string State, int? Pid);

    [Fact]
    public async Task Publish_reaches_every_subscriber_until_it_leaves()
    {
        var events = new HostEvents();
        events.Publish(new { type = "notice", message = "nobody listens yet" });
        using var first = events.Subscribe();
        var second = events.Subscribe();

        events.Publish(new AgentEvent("agent", "running", null));

        const string expected = """{"type":"agent","state":"running","pid":null}""";
        Assert.Equal(expected, await NextAsync(first));
        Assert.Equal(expected, await NextAsync(second));

        second.Dispose();
        events.Publish(new { type = "engine", state = "failed", error = "engine exited (code 3)" });

        Assert.Equal("""{"type":"engine","state":"failed","error":"engine exited (code 3)"}""", await NextAsync(first));
        Assert.False(await second.Reader.WaitToReadAsync());
    }

    [Fact]
    public async Task A_slow_subscriber_keeps_the_newest_events_and_publish_never_waits()
    {
        var events = new HostEvents();
        using var slow = events.Subscribe(capacity: 2);

        var publishing = Task.Run(() =>
        {
            for (int n = 1; n <= 5; n++) events.Publish(new { type = "notice", n });
        });
        await publishing.WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Equal("""{"type":"notice","n":4}""", await NextAsync(slow));
        Assert.Equal("""{"type":"notice","n":5}""", await NextAsync(slow));
        Assert.False(slow.Reader.TryRead(out _));
    }
}
