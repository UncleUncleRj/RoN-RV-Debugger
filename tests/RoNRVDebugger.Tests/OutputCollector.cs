namespace RoNRVDebugger.Tests;

/// <summary>Collects a terminal session's output.</summary>
internal sealed class OutputCollector
{
    private readonly System.Text.StringBuilder text = new();

    public string Text
    {
        get { lock (text) return text.ToString(); }
    }

    public void Add(string chunk)
    {
        lock (text) text.Append(chunk);
    }

    public async Task WaitForAsync(string expected, TimeSpan timeout)
    {
        DateTime end = DateTime.UtcNow + timeout;
        while (!Text.Contains(expected))
        {
            if (DateTime.UtcNow > end) throw new TimeoutException($"No \"{expected}\" in the output: {Text}");
            await Task.Delay(20);
        }
    }
}
