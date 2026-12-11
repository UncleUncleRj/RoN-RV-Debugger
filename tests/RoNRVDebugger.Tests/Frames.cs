using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>Reads terminal and host-event frames (JSON text) in tests.</summary>
internal static class Frames
{
    /// <summary>Reads frames until one matches (it is the last in the list); TimeoutException with what came when none does.</summary>
    public static async Task<List<JsonElement>> ReadUntilAsync(System.Threading.Channels.ChannelReader<string> reader,
        Func<JsonElement, bool> match, TimeSpan timeout)
    {
        var frames = new List<JsonElement>();
        using var cancel = new CancellationTokenSource(timeout);
        try
        {
            while (true)
            {
                JsonElement frame = TestJson.Parse(await reader.ReadAsync(cancel.Token));
                frames.Add(frame);
                if (match(frame)) return frames;
            }
        }
        catch (OperationCanceledException)
        {
            throw new TimeoutException($"No matching frame within {timeout}; got: {string.Join(" ", frames)}");
        }
    }

    /// <summary>The text of the "output" frames, in order.</summary>
    public static string Output(IEnumerable<JsonElement> frames) =>
        string.Concat(frames.Where(f => f.GetProperty("type").GetString() == "output").Select(f => f.GetProperty("data").GetString()));

    /// <summary>The text without VT escape sequences.</summary>
    public static string Plain(string terminal) =>
        System.Text.RegularExpressions.Regex.Replace(terminal, @"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-Z\\-_])", "");

    /// <summary>The rest of the first line that contains <paramref name="marker"/>, after it.</summary>
    public static string LineAfter(string text, string marker)
    {
        int at = text.IndexOf(marker, StringComparison.Ordinal);
        Assert.True(at >= 0, $"No {marker} in: {text}");
        int start = at + marker.Length;
        int end = text.IndexOfAny(['\r', '\n'], start);
        return (end < 0 ? text[start..] : text[start..end]).TrimEnd();
    }
}
