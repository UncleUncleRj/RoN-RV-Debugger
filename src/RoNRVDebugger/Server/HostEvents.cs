using System.Text.Json;
using System.Threading.Channels;

namespace RoNRVDebugger;

/// <summary>
/// The host's events for GET /host/events: every subscriber gets each event published after it subscribed, as one JSON line.
/// Publish never waits: a subscriber that falls behind loses its oldest events.
/// </summary>
internal sealed class HostEvents
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    private readonly Lock gate = new();
    private readonly List<Subscription> subscribers = [];

    /// <summary>Sends an event, for example new { type = "engine", state = "failed", error = "..." }, to every subscriber.</summary>
    public void Publish(object evt)
    {
        string json = JsonSerializer.Serialize(evt, evt.GetType(), Json);
        lock (gate)
            foreach (Subscription subscriber in subscribers)
                subscriber.Offer(json);
    }

    /// <summary>Starts receiving events; dispose the subscription to stop.</summary>
    public Subscription Subscribe(int capacity = 256)
    {
        var subscription = new Subscription(this, capacity);
        lock (gate) subscribers.Add(subscription);
        return subscription;
    }

    private void Remove(Subscription subscription)
    {
        lock (gate) subscribers.Remove(subscription);
    }

    /// <summary>One listener's queue of events.</summary>
    public sealed class Subscription : IDisposable
    {
        private readonly HostEvents owner;
        private readonly Channel<string> channel;

        internal Subscription(HostEvents owner, int capacity)
        {
            this.owner = owner;
            channel = Channel.CreateBounded<string>(new BoundedChannelOptions(capacity)
            {
                FullMode = BoundedChannelFullMode.DropOldest,
                SingleReader = true
            });
        }

        /// <summary>The events as JSON text; it completes once the subscription is disposed.</summary>
        public ChannelReader<string> Reader => channel.Reader;

        internal void Offer(string json) => channel.Writer.TryWrite(json);

        public void Dispose()
        {
            owner.Remove(this);
            channel.Writer.TryComplete();
        }
    }
}
