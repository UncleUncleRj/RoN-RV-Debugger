using System.Text.Encodings.Web;
using System.Text.Json;
using System.Threading.Channels;

namespace RoNRVDebugger;

/// <summary>Starting a terminal session while one runs (C8 allows one at a time).</summary>
internal sealed class TerminalBusyException() : InvalidOperationException("a terminal session is running");

/// <summary>
/// The one terminal session (C8): the agent or the Claude Code installer. It keeps the state, the last 256 KiB of output,
/// and the WebSocket clients' frames, and publishes {"type":"agent", ...state} host events when the state changes.
/// </summary>
internal sealed class TerminalHub
{
    public const int ScrollbackBytes = 256 * 1024;

    /// <summary>Frames a client may fall behind by before it is dropped (it reconnects and gets the scrollback).</summary>
    private const int ClientBacklog = 4096;

    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    private readonly Lock gate = new();
    private readonly HostEvents events;
    private readonly Func<string> mode;
    private readonly Action<IntPtr>? onProcessStarted;
    private readonly ScrollbackRing scrollback = new(ScrollbackBytes);
    private readonly List<Client> clients = [];
    private TerminalSession? session;
    private Task ended = Task.CompletedTask;
    private AgentState? state;
    private bool starting;
    private int generation, cols = 120, rows = 30;

    /// <param name="mode">The mode a new session gets and "none" shows: isolated or own (from the settings).</param>
    /// <param name="onProcessStarted">Gets each session's process handle before it runs (the job object); null skips it.</param>
    public TerminalHub(HostEvents events, Func<string> mode, Action<IntPtr>? onProcessStarted = null)
    {
        this.events = events;
        this.mode = mode;
        this.onProcessStarted = onProcessStarted;
    }

    /// <summary>The C8 state.</summary>
    public AgentState State()
    {
        lock (gate) return CurrentState();
    }

    /// <summary>
    /// Starts <paramref name="spec"/> as the session of <paramref name="kind"/> (agent or installer). Another session that
    /// runs or starts: TerminalBusyException. A program that cannot start: Win32Exception; a failing job-object callback:
    /// its exception (the process is ended).
    /// </summary>
    public async Task<AgentState> StartAsync(LaunchSpec spec, string kind, AgentClaude? claude = null)
    {
        int id, startCols, startRows;
        lock (gate)
        {
            if (starting || session is not null) throw new TerminalBusyException();
            starting = true;
            id = ++generation;
            scrollback.Clear(); // a new session's output replaces the last one's
            startCols = cols;
            startRows = rows;
        }
        string sessionMode = mode();
        TerminalSession started;
        try
        {
            started = await Task.Run(() => TerminalSession.Start(spec, startCols, startRows, text => OnOutput(id, text), onProcessStarted));
        }
        catch
        {
            lock (gate) starting = false;
            throw;
        }
        AgentState running = new("running", started.Pid, DateTimeOffset.UtcNow.ToString("O"), null, kind, sessionMode, claude);
        lock (gate)
        {
            starting = false;
            session = started;
            state = running;
            ended = started.Completion.ContinueWith(done => OnExit(id, started, done.Result),
                CancellationToken.None, TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
        }
        HostLog.Write($"Terminal: started {kind} (pid {started.Pid}): {spec.CommandLine}");
        Publish(running);
        return running;
    }

    /// <summary>Stops the running session, if any, and returns the state once it has ended.</summary>
    public async Task<AgentState> StopAsync()
    {
        TerminalSession? running;
        Task done;
        lock (gate)
        {
            running = session;
            done = ended;
        }
        if (running is not null)
        {
            await running.StopAsync();
            await done;
        }
        return State();
    }

    /// <summary>Types into the running session; nothing happens without one.</summary>
    public void Input(string data)
    {
        TerminalSession? running;
        lock (gate) running = session;
        running?.Write(data);
    }

    /// <summary>The terminal's size from the page: the running session gets it, and the next session starts with it.</summary>
    public void Resize(int newCols, int newRows)
    {
        TerminalSession? running;
        lock (gate)
        {
            cols = Math.Clamp(newCols, 1, TerminalSession.MaxCols);
            rows = Math.Clamp(newRows, 1, TerminalSession.MaxRows);
            running = session;
        }
        running?.Resize(cols, rows);
    }

    /// <summary>A new WebSocket client: its first frames are hello with the state and the scrollback, then the live ones.</summary>
    public Client Connect()
    {
        var client = new Client(this);
        lock (gate)
        {
            client.Offer(Frame(new { type = "hello", state = CurrentState() }));
            string replay = scrollback.Text();
            if (replay.Length > 0) client.Offer(Frame(new { type = "output", data = replay }));
            clients.Add(client);
        }
        return client;
    }

    private AgentState CurrentState() => state ?? AgentState.None(mode());

    private void OnOutput(int id, string text)
    {
        lock (gate)
        {
            if (id != generation) return;
            scrollback.Append(text);
            Broadcast(Frame(new { type = "output", data = text }));
        }
    }

    private void OnExit(int id, TerminalSession finished, int code)
    {
        AgentState exited;
        lock (gate)
        {
            if (id != generation) return;
            exited = (state ?? AgentState.None(mode())) with { State = "exited", ExitCode = code };
            state = exited;
            session = null;
            Broadcast(Frame(new { type = "exit", code }));
        }
        HostLog.Write($"Terminal: {exited.Kind} (pid {exited.Pid}) ended with exit code {code}.");
        Publish(exited);
        _ = finished.DisposeAsync().AsTask();
    }

    private void Publish(AgentState s) => events.Publish(new
    {
        type = "agent",
        state = s.State,
        pid = s.Pid,
        startedAt = s.StartedAt,
        exitCode = s.ExitCode,
        kind = s.Kind,
        mode = s.Mode,
        claude = s.Claude
    });

    /// <summary>Sends a frame to every client; one that has fallen too far behind is dropped. Call under the gate.</summary>
    private void Broadcast(string frame)
    {
        for (int i = clients.Count - 1; i >= 0; i--)
        {
            if (clients[i].Offer(frame)) continue;
            clients[i].Close();
            clients.RemoveAt(i);
        }
    }

    private static string Frame(object value) => JsonSerializer.Serialize(value, value.GetType(), Json);

    private void Remove(Client client)
    {
        lock (gate) clients.Remove(client);
    }

    /// <summary>One WebSocket client's frames (JSON text), in order. Dispose it when the socket closes.</summary>
    public sealed class Client : IDisposable
    {
        private readonly TerminalHub hub;
        private readonly Channel<string> channel = Channel.CreateBounded<string>(new BoundedChannelOptions(ClientBacklog)
        {
            FullMode = BoundedChannelFullMode.Wait,
            SingleReader = true
        });

        internal Client(TerminalHub hub) => this.hub = hub;

        /// <summary>The frames; it completes when the client is dropped or disposed.</summary>
        public ChannelReader<string> Frames => channel.Reader;

        internal bool Offer(string frame) => channel.Writer.TryWrite(frame);

        internal void Close() => channel.Writer.TryComplete();

        public void Dispose()
        {
            hub.Remove(this);
            Close();
        }
    }
}
