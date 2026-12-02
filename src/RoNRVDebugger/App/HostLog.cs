namespace RoNRVDebugger;

/// <summary>
/// The host's diagnostics: one file per start, &lt;home&gt;\logs\yyyy-mm-dd-nnn-host.log, so no run overwrites another.
/// Nothing is written before <see cref="Start"/> (tests never start it).
/// </summary>
internal static class HostLog
{
    private static readonly Lock Gate = new();
    private static string? file;

    /// <summary>The current log file, or null before <see cref="Start"/>.</summary>
    public static string? FilePath => file;

    /// <summary>Opens a new numbered log in &lt;home&gt;\logs.</summary>
    public static void Start(string home)
    {
        string folder = Path.Combine(home, "logs");
        Directory.CreateDirectory(folder);
        string next = NextFree(folder, DateTime.Now);
        lock (Gate) file = next;
    }

    /// <summary>Appends a line; a failure to log never stops the program.</summary>
    public static void Write(string message)
    {
        lock (Gate)
        {
            if (file is null) return;
            try { File.AppendAllText(file, $"{DateTimeOffset.Now:O} [{Environment.ProcessId}] {message}\r\n"); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    /// <summary>Creates and returns the day's next unused yyyy-mm-dd-nnn-host.log in <paramref name="folder"/>.</summary>
    internal static string NextFree(string folder, DateTime now)
    {
        string day = now.ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture);
        for (int n = 1; ; n++)
        {
            string path = Path.Combine(folder, $"{day}-{n:000}-host.log");
            try
            {
                using (new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.ReadWrite)) { }
                return path;
            }
            catch (IOException) when (File.Exists(path)) { }
        }
    }
}
