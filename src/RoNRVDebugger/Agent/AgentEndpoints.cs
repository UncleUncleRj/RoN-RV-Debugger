using System.ComponentModel;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// The agent routes: GET /host/agent, POST /host/agent/start {"resume":bool}, POST /host/agent/stop, and the
/// terminal WebSocket /host/term.
/// </summary>
internal static class AgentEndpoints
{
    private const int MaxBodyBytes = 64 * 1024;

    /// <summary>The largest message the page may send over the terminal WebSocket (a big paste).</summary>
    private const int MaxMessageBytes = 1024 * 1024;

    public static void MapAgentEndpoints(this WebApplication app, HostContext ctx, TerminalHub hub)
    {
        ctx.AgentStatus = hub.State;
        app.UseWebSockets(new WebSocketOptions { KeepAliveInterval = TimeSpan.FromSeconds(30) });

        app.MapGet("/host/agent", () => Results.Json(hub.State()));
        app.MapPost("/host/agent/start", async (HttpContext http) =>
        {
            JsonElement? body = await ReadBodyAsync(http);
            if (body is not { } json) return Results.Json(new { error = "The request body must be a JSON object of at most 64 KiB." }, statusCode: StatusCodes.Status400BadRequest);
            bool resume = json.TryGetProperty("resume", out JsonElement value) && value.ValueKind == JsonValueKind.True;
            (int status, object reply) = await StartAgentAsync(ctx, hub, resume, setting => ClaudeCode.Detect(DetectEnv.FromSystem(setting)));
            return Results.Json(reply, statusCode: status);
        });
        app.MapPost("/host/agent/stop", async () => Results.Json(await hub.StopAsync()));
        app.Map("/host/term", (HttpContext http) => TerminalAsync(http, hub, app.Lifetime.ApplicationStopping));
    }

    /// <summary>
    /// POST /host/agent/start: finds Claude Code (<paramref name="detect"/> gets the claudePath setting), renders the session
    /// files, builds the launch and starts it. Returns the status and the reply: 200 with the session's state; 404 with
    /// install:true when there is no Claude Code; 409 while a session runs or before setup made the workspace; 500 when
    /// the files or the program fail.
    /// </summary>
    internal static async Task<(int Status, object Body)> StartAgentAsync(HostContext ctx, TerminalHub hub, bool resume,
        Func<string?, ClaudeInfo?> detect)
    {
        if (hub.State().State == "running") return Busy();
        string? workspace = ctx.Settings.WorkspaceDir;
        if (workspace is null || !Directory.Exists(workspace))
            return (StatusCodes.Status409Conflict, new { error = "There is no workspace yet: finish setup first." });

        ClaudeInfo? claude = await Task.Run(() => detect(ctx.Settings.ClaudePath));
        if (claude is null) return (StatusCodes.Status404NotFound, new { error = "Claude Code not found", install = true });

        bool own = ctx.Settings.UseOwnClaudeSetup;
        string model = ctx.Settings.AgentModel;
        LaunchSpec spec;
        try
        {
            var values = new RenderValues(ctx.Runtime.Python, ctx.Runtime.Engine, ctx.StateDir, workspace, HostContext.Version,
                ctx.Settings.AgentTools, ClaudeLaunch.ModelAlias(model));
            SessionFiles.Render(ctx.Runtime.Agent, ctx.Home, values, resume);
            spec = ClaudeLaunch.Build(new LaunchOptions(claude.Path, ctx.Home, workspace, ctx.StateDir, HostContext.Version)
            {
                Model = model,
                Resume = resume,
                OwnSetup = own
            });
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            HostLog.Write($"The agent's session files could not be written: {e}");
            return (StatusCodes.Status500InternalServerError, new { error = $"The agent's session files could not be written: {e.Message}" });
        }

        try
        {
            return (StatusCodes.Status200OK, await hub.StartAsync(spec, "agent", new AgentClaude(claude.Path, claude.Version)));
        }
        catch (TerminalBusyException)
        {
            return Busy();
        }
        catch (Exception e) when (e is Win32Exception or InvalidOperationException)
        {
            HostLog.Write($"Starting Claude Code failed: {e}");
            return (StatusCodes.Status500InternalServerError, new { error = $"Claude Code did not start: {e.Message}" });
        }
    }

    private static (int, object) Busy() => (StatusCodes.Status409Conflict, new { error = new TerminalBusyException().Message });

    /// <summary>The body as JSON (an empty body is {}); null when it is not JSON or over 64 KiB.</summary>
    private static async Task<JsonElement?> ReadBodyAsync(HttpContext http)
    {
        using var buffer = new MemoryStream();
        byte[] chunk = new byte[8 * 1024];
        int read;
        while ((read = await http.Request.Body.ReadAsync(chunk, http.RequestAborted)) > 0)
        {
            if (buffer.Length + read > MaxBodyBytes) return null;
            buffer.Write(chunk, 0, read);
        }
        if (buffer.Length == 0) return EmptyObject();
        try
        {
            using var document = JsonDocument.Parse(buffer.ToArray());
            return document.RootElement.ValueKind == JsonValueKind.Object ? document.RootElement.Clone() : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static JsonElement EmptyObject()
    {
        using var document = JsonDocument.Parse("{}");
        return document.RootElement.Clone();
    }

    /// <summary>
    /// WS /host/term: the hub's frames go out as text messages; the page's {"type":"input","data"} and
    /// {"type":"resize","cols","rows"} come in. Plain HTTP gets 400.
    /// </summary>
    private static async Task TerminalAsync(HttpContext http, TerminalHub hub, CancellationToken stopping)
    {
        if (!http.WebSockets.IsWebSocketRequest)
        {
            http.Response.StatusCode = StatusCodes.Status400BadRequest;
            await http.Response.WriteAsJsonAsync(new { error = "/host/term is a WebSocket." });
            return;
        }
        using WebSocket socket = await http.WebSockets.AcceptWebSocketAsync();
        using TerminalHub.Client client = hub.Connect();
        using var end = CancellationTokenSource.CreateLinkedTokenSource(http.RequestAborted, stopping);
        Task sending = SendAsync(socket, client, end.Token);
        Task receiving = ReceiveAsync(socket, hub, end.Token);
        await Task.WhenAny(sending, receiving);
        await end.CancelAsync();
        try { await Task.WhenAll(sending, receiving); }
        catch (Exception e) when (e is OperationCanceledException or WebSocketException or IOException) { }
        if (socket.State is WebSocketState.Open or WebSocketState.CloseReceived)
        {
            using var closing = new CancellationTokenSource(TimeSpan.FromSeconds(2));
            try { await socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, null, closing.Token); }
            catch (Exception e) when (e is OperationCanceledException or WebSocketException or IOException) { }
        }
    }

    private static async Task SendAsync(WebSocket socket, TerminalHub.Client client, CancellationToken cancel)
    {
        while (await client.Frames.WaitToReadAsync(cancel))
            while (client.Frames.TryRead(out string? frame))
                await socket.SendAsync(Encoding.UTF8.GetBytes(frame), WebSocketMessageType.Text, true, cancel);
    }

    private static async Task ReceiveAsync(WebSocket socket, TerminalHub hub, CancellationToken cancel)
    {
        byte[] buffer = new byte[16 * 1024];
        using var message = new MemoryStream();
        while (true)
        {
            WebSocketReceiveResult result = await socket.ReceiveAsync(buffer, cancel);
            if (result.MessageType == WebSocketMessageType.Close) return;
            if (message.Length + result.Count > MaxMessageBytes)
            {
                await socket.CloseOutputAsync(WebSocketCloseStatus.MessageTooBig, "A message is over 1 MiB.", cancel);
                return;
            }
            message.Write(buffer, 0, result.Count);
            if (!result.EndOfMessage) continue;
            if (result.MessageType == WebSocketMessageType.Text) Handle(message.ToArray(), hub);
            message.SetLength(0);
        }
    }

    /// <summary>One message from the page; anything else is ignored.</summary>
    private static void Handle(byte[] text, TerminalHub hub)
    {
        try
        {
            using var document = JsonDocument.Parse(text);
            JsonElement message = document.RootElement;
            if (message.ValueKind != JsonValueKind.Object || !message.TryGetProperty("type", out JsonElement type)) return;
            switch (type.GetString())
            {
                case "input" when message.TryGetProperty("data", out JsonElement data) && data.ValueKind == JsonValueKind.String:
                    hub.Input(data.GetString()!);
                    break;
                case "resize" when message.TryGetProperty("cols", out JsonElement cols) && cols.TryGetInt32(out int c) &&
                                   message.TryGetProperty("rows", out JsonElement rows) && rows.TryGetInt32(out int r):
                    hub.Resize(c, r);
                    break;
            }
        }
        catch (JsonException) { }
        catch (InvalidOperationException) { } // a property of the wrong kind
    }
}
