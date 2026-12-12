using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>The engine stand-in (fixtures\fake_engine.py) and what the engine tests share.</summary>
internal static class FakeEngine
{
    /// <summary>fixtures\fake_engine.py in the source tree.</summary>
    public static string Script { get; } = Path.Combine(SourceTree.Root, "tests", "RoNRVDebugger.Tests", "fixtures", "fake_engine.py");

    /// <summary>The python.exe the program itself would pick in --dev mode.</summary>
    public static string Python { get; } = FindPython();

    /// <summary>A start for the stand-in: a game folder and the settings' values, with the script swapped in.</summary>
    public static EngineStartInfo Info(TempDir dir, IReadOnlyDictionary<string, string>? extra = null) => new()
    {
        Python = Python,
        EngineDir = Path.GetDirectoryName(Script)!,
        DaemonScript = Script,
        StateDir = dir.Folder("state"),
        GameDir = dir.Folder("game"),
        UserShots = dir.PathOf("shots"),
        ExtraEnvironment = extra,
        StartTimeout = TimeSpan.FromSeconds(10)
    };

    /// <summary>A host context whose runtime runs the stand-in's Python, with a game folder set up.</summary>
    public static HostContext Context(TempDir dir)
    {
        string home = dir.Folder("home");
        var runtime = new RuntimePaths(Python, Path.GetDirectoryName(Script)!, dir.Folder("ui"), dir.Folder("agent"),
            dir.PathOf("notices"), "dev");
        var settings = AppSettings.Load(home);
        settings.GameDir = dir.Folder("game");
        settings.SetupDone = true;
        return new HostContext(home, settings, new HostEvents(), runtime) { ShotsDir = dir.PathOf("shots") };
    }

    /// <summary>Waits until <paramref name="state"/> reports <paramref name="expected"/>; fails with the last state seen.</summary>
    public static async Task WaitForAsync(Func<EngineState> state, string expected, TimeSpan within)
    {
        var deadline = DateTime.UtcNow + within;
        EngineState last;
        while ((last = state()).State != expected)
        {
            if (DateTime.UtcNow > deadline)
                Assert.Fail($"The engine is {last.State} ({last.Error}), not {expected}, after {within.TotalSeconds:0.#} s.");
            await Task.Delay(25);
        }
    }

    /// <summary>The stand-in's record of its environment and Python flags.</summary>
    public static JsonElement RecordedEnvironment(string stateDir) =>
        TestJson.Parse(File.ReadAllText(Path.Combine(stateDir, "fake_env.json")));

    private static string FindPython()
    {
        using var dir = new TempDir();
        string repo = dir.Folder("repo");
        foreach (string name in new[] { Path.Combine("devtools", "rondbg"), "ui", "agent" })
            Directory.CreateDirectory(Path.Combine(repo, name));
        return Runtime.Resolve(new Options { Home = dir.PathOf("home"), Dev = repo }).Python;
    }
}
