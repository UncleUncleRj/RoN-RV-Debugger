using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace RoNRVDebugger;

/// <summary>The engine's port file, &lt;state&gt;\port.json (contract C3).</summary>
internal sealed record EnginePortFile(int Port, int HttpPort, int Pid, string? Version, string Token)
{
    public const string FileName = "port.json";

    /// <summary>The port file, or null when it is missing, half written or not in the C3 shape.</summary>
    public static EnginePortFile? TryRead(string path)
    {
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllBytes(path));
            JsonElement root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return null;
            int? Number(string name) =>
                root.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.Number &&
                value.TryGetInt32(out int number) ? number : null;
            string? Text(string name) =>
                root.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
            if (Number("port") is not { } port || Number("http_port") is not { } http || Number("pid") is not { } pid ||
                Text("token") is not { Length: > 0 } token)
                return null;
            return new EnginePortFile(port, http, pid, Text("version"), token);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
        {
            return null;
        }
    }
}

/// <summary>The engine refused a request, gave an error, or could not be reached; the message says which.</summary>
internal sealed class EngineException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>
/// Sends one request to the engine's TCP port (contract C3): a JSON line {"id","op","args","token"} out, a JSON line back.
/// The args carry "_source": "host", so the engine never treats the host as the agent (it hands an agent the person's
/// unread Talk messages); a request that passes "_source": "viewer" (the person's own mark key) keeps it.
/// </summary>
internal sealed class EngineClient(Func<EnginePortFile?> portFile)
{
    /// <summary>What a request says when no engine answers (the words the engine's own clients use, C3).</summary>
    public const string NotRunning =
        "RoN-RV-Debugger's engine is not running. Open RoN-RV-Debugger (or press Restart engine), then try again.";

    private const int MaxReplyBytes = 16 * 1024 * 1024;
    private int lastId;

    /// <summary>A client that reads &lt;stateDir&gt;\port.json before every request.</summary>
    public static EngineClient ForStateDir(string stateDir) =>
        new(() => EnginePortFile.TryRead(Path.Combine(stateDir, EnginePortFile.FileName)));

    /// <summary>
    /// Sends <paramref name="op"/> with <paramref name="args"/> (an object serialised as is: name the properties as the
    /// engine does) and returns the reply's "data" (an empty object when it has none). EngineException when there is no
    /// engine, no reply within <paramref name="timeout"/>, or the engine answers ok: false (the message is its error).
    /// </summary>
    public async Task<JsonElement> RequestAsync(string op, object args, TimeSpan timeout)
    {
        EnginePortFile port = portFile() ?? throw new EngineException(NotRunning);
        JsonObject arguments = JsonSerializer.SerializeToNode(args) as JsonObject
            ?? throw new ArgumentException("The arguments must serialise to a JSON object.", nameof(args));
        // Only the person's own action (the mark key) may say "viewer"; anything else is the host.
        bool viewer = arguments["_source"] is JsonValue given && given.TryGetValue(out string? source) && source == "viewer";
        arguments["_source"] = viewer ? "viewer" : "host";
        var request = new JsonObject
        {
            ["id"] = Interlocked.Increment(ref lastId),
            ["op"] = op,
            ["args"] = arguments,
            ["token"] = port.Token
        };
        byte[] line = Encoding.UTF8.GetBytes(request.ToJsonString() + "\n");

        using var deadline = new CancellationTokenSource(timeout);
        using var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
        try
        {
            await socket.ConnectAsync(new IPEndPoint(IPAddress.Loopback, port.Port), deadline.Token);
        }
        catch (SocketException e)
        {
            throw new EngineException(NotRunning, e);
        }
        catch (OperationCanceledException e)
        {
            throw new EngineException(NotRunning, e);
        }

        byte[] reply;
        try
        {
            await socket.SendAsync(line, SocketFlags.None, deadline.Token);
            reply = await ReadLineAsync(socket, deadline.Token);
        }
        catch (OperationCanceledException e)
        {
            throw new EngineException($"The engine gave no answer to {op} within {timeout.TotalSeconds:0.#} s.", e);
        }
        catch (SocketException e)
        {
            throw new EngineException($"The engine closed the connection during {op}: {e.Message}", e);
        }
        return Parse(op, reply);
    }

    private static async Task<byte[]> ReadLineAsync(Socket socket, CancellationToken cancel)
    {
        using var received = new MemoryStream();
        byte[] buffer = new byte[64 * 1024];
        while (true)
        {
            int read = await socket.ReceiveAsync(buffer, SocketFlags.None, cancel);
            if (read == 0) break;
            int newline = Array.IndexOf(buffer, (byte)'\n', 0, read);
            received.Write(buffer, 0, newline >= 0 ? newline : read);
            if (newline >= 0) break;
            if (received.Length > MaxReplyBytes) throw new EngineException("The engine's reply is over 16 MiB.");
        }
        return received.ToArray();
    }

    private static JsonElement Parse(string op, byte[] reply)
    {
        if (reply.Length == 0) throw new EngineException($"The engine closed the connection without an answer to {op}.");
        JsonElement root;
        try
        {
            using var document = JsonDocument.Parse(reply);
            root = document.RootElement.Clone();
        }
        catch (JsonException e)
        {
            throw new EngineException($"The engine's answer to {op} is not JSON.", e);
        }
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("ok", out JsonElement ok))
            throw new EngineException($"The engine's answer to {op} has no \"ok\".");
        if (ok.ValueKind != JsonValueKind.True)
        {
            string error = root.TryGetProperty("error", out JsonElement text) && text.ValueKind == JsonValueKind.String
                ? text.GetString()! : $"{op} failed";
            throw new EngineException(error);
        }
        return root.TryGetProperty("data", out JsonElement data) && data.ValueKind != JsonValueKind.Null ? data : EmptyObject;
    }

    private static readonly JsonElement EmptyObject = JsonDocument.Parse("{}").RootElement.Clone();
}
