namespace RoNRVDebugger;

/// <summary>Where the program's parts are: the Python that runs the engine, and the engine, page, agent template and notices folders.</summary>
/// <param name="Build">"dev" for a source folder; otherwise the payload's build id.</param>
internal sealed record RuntimePaths(string Python, string Engine, string Ui, string Agent, string Notices, string Build);

/// <summary>Finds the runtime: a source folder with --dev, otherwise the payload this exe carries.</summary>
internal static class Runtime
{
    public const string DevBuild = "dev";

    /// <summary>Resolves the runtime folders. <paramref name="path"/> stands in for %PATH% (tests).</summary>
    public static RuntimePaths Resolve(Options o, string? path = null)
    {
        if (o.Dev is null)
            throw new InvalidOperationException(
                "This build of RoN-RV-Debugger carries no runtime yet. Start it with --dev REPO, " +
                "where REPO is the source folder that holds engine, ui and agent.");

        string engine = Path.Combine(o.Dev, "engine");
        string ui = Path.Combine(o.Dev, "ui");
        string agent = Path.Combine(o.Dev, "agent");
        string[] missing = [.. new[] { engine, ui, agent }.Where(folder => !Directory.Exists(folder))];
        if (missing.Length > 0)
            throw new ArgumentException($"--dev {o.Dev} lacks {string.Join(" and ", missing)}.");

        string python = FindPython(path ?? Environment.GetEnvironmentVariable("PATH") ?? "")
            ?? throw new InvalidOperationException(
                "--dev runs the engine with python.exe from PATH (Python 3.14 with Frida), and none was found. " +
                "The Microsoft Store's python.exe alias does not count.");
        return new RuntimePaths(python, engine, ui, agent, Path.Combine(o.Dev, "notices"), DevBuild);
    }

    /// <summary>The first python.exe on the search path, skipping the Microsoft Store's app execution alias.</summary>
    private static string? FindPython(string path)
    {
        foreach (string entry in path.Split(';'))
        {
            string folder = entry.Trim().Trim('"').Trim();
            if (folder.Length == 0 || !Path.IsPathFullyQualified(folder)) continue;
            if (Path.TrimEndingDirectorySeparator(folder).EndsWith(@"\Microsoft\WindowsApps", StringComparison.OrdinalIgnoreCase)) continue;
            string candidate = Path.Combine(folder, "python.exe");
            if (File.Exists(candidate)) return candidate;
        }
        return null;
    }
}
