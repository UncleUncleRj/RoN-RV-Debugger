using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>
/// A setup over temporary folders: an engine folder whose setup_check.py is fixtures\fake_setup_check.py, the real agent
/// template, a stand-in Documents folder and a Claude Code that the test finds or not. Nothing touches the person's folders.
/// </summary>
internal sealed class SetupRig : IDisposable
{
    public static string FakeCheck { get; } = Path.Combine(SourceTree.Root, "tests", "RoNRVDebugger.Tests", "fixtures", "fake_setup_check.py");

    public static readonly ClaudeInfo FoundClaude = new(@"C:\Users\Zoë\.local\bin\claude.exe", "2.1.333", "local-bin");

    public SetupRig(object? fakeConfig = null, Func<LaunchSpec>? installer = null)
    {
        Engine = Dir.Folder("engine");
        File.Copy(FakeCheck, Path.Combine(Engine, "setup_check.py"));
        if (fakeConfig is not null) Configure(fakeConfig);
        Home = Dir.Folder("home");
        var runtime = new RuntimePaths(FakeEngine.Python, Engine, Dir.Folder("ui"), Path.Combine(SourceTree.Root, "agent"),
            Dir.PathOf("notices"), "dev");
        File.WriteAllText(Path.Combine(runtime.Ui, "index.html"), "<!doctype html><title>t</title>");
        Context = new HostContext(Home, AppSettings.Load(Home), new HostEvents(), runtime)
        {
            ShotsDir = Dir.PathOf("shots"),
            DefaultWorkspaceDir = Path.Combine(Dir.Root, "Documents", "RoN-RV-Debugger"),
            DetectClaude = setting =>
            {
                Interlocked.Increment(ref detections);
                return Claude;
            },
            ClaudeInstaller = installer ?? (() => TestSpecs.Cmd("/c", "exit 0"))
        };
        Terminal = new TerminalHub(Context.Events, () => "isolated");
        Service = new SetupService(Context, Terminal);
    }

    public TempDir Dir { get; } = new();
    public string Engine { get; }
    public string Home { get; }
    public HostContext Context { get; }
    public TerminalHub Terminal { get; }
    public SetupService Service { get; }

    /// <summary>What the Claude Code detection finds; tests change it.</summary>
    public ClaudeInfo? Claude { get; set; } = FoundClaude;

    private int detections;
    public int Detections => Volatile.Read(ref detections);

    /// <summary>A game folder that passes the fake check, with the problem codes it should report.</summary>
    public string Game(string name = "Rise of Nations", params string[] problems)
    {
        string game = Dir.Folder(Path.Combine("Steam Zoë", name));
        if (problems.Length > 0) File.WriteAllLines(Path.Combine(game, "fake_problems.txt"), problems);
        return game;
    }

    /// <summary>Sets the fake check's fake_setup.json (default_game, warm_fail, warm_step_ms).</summary>
    public void Configure(object fakeConfig) =>
        File.WriteAllText(Path.Combine(Engine, "fake_setup.json"), JsonSerializer.Serialize(fakeConfig));

    /// <summary>The fake check's record of each call.</summary>
    public List<JsonElement> Calls()
    {
        string file = Path.Combine(Context.StateDir, "fake_setup_calls.jsonl");
        return File.Exists(file) ? [.. File.ReadAllLines(file).Where(l => l.Length > 0).Select(TestJson.Parse)] : [];
    }

    public void Dispose()
    {
        Terminal.StopAsync().GetAwaiter().GetResult();
        Dir.Dispose();
    }
}
