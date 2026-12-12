using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>The engine's port file, &lt;state&gt;\port.json: port, http_port, pid, token, optional version.</summary>
internal sealed record EnginePortFile(int Port, int HttpPort, int Pid, string? Version, string Token)
{
    public const string FileName = "port.json";

    /// <summary>The port file, or null when it is missing, half written or not in that shape.</summary>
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
