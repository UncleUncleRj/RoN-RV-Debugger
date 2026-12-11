using System.Text.Json;

namespace RoNRVDebugger.Tests;

internal static class TestJson
{
    public static JsonElement Parse(string text)
    {
        using var document = JsonDocument.Parse(text);
        return document.RootElement.Clone();
    }
}
