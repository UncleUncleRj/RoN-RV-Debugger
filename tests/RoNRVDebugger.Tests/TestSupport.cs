using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Xml.Linq;

namespace RoNRVDebugger.Tests;

/// <summary>A fresh folder under %TEMP%, deleted afterwards.</summary>
internal sealed class TempDir : IDisposable
{
    public TempDir()
    {
        Root = Path.Combine(Path.GetTempPath(), "rvdbg-host-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Root);
    }

    public string Root { get; }

    /// <summary>A path inside the folder; nothing is created.</summary>
    public string PathOf(string name) => Path.Combine(Root, name);

    /// <summary>Creates a sub-folder and returns its path.</summary>
    public string Folder(string name) => Directory.CreateDirectory(PathOf(name)).FullName;

    public void Dispose()
    {
        try { Directory.Delete(Root, recursive: true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}

internal static class TestJson
{
    public static JsonElement Parse(string text)
    {
        using var document = JsonDocument.Parse(text);
        return document.RootElement.Clone();
    }
}

/// <summary>Facts read from the source tree, independently of the code under test.</summary>
internal static class SourceTree
{
    /// <summary>The repository root: the first folder above the test assembly that holds src\RoNRVDebugger.</summary>
    public static string Root { get; } = Find();

    /// <summary>The program's version as the project file sets it.</summary>
    public static string ProjectVersion() =>
        XDocument.Load(Path.Combine(Root, "src", "RoNRVDebugger", "RoNRVDebugger.csproj")).Descendants("Version").Single().Value;

    private static string Find()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir is not null; dir = dir.Parent)
            if (File.Exists(Path.Combine(dir.FullName, "src", "RoNRVDebugger", "RoNRVDebugger.csproj")))
                return dir.FullName;
        throw new InvalidOperationException("The source tree is not above " + AppContext.BaseDirectory);
    }
}

internal static class Ports
{
    /// <summary>A loopback port that was free a moment ago.</summary>
    public static int Free()
    {
        using var probe = new TcpListener(IPAddress.Loopback, 0);
        probe.Start();
        return ((IPEndPoint)probe.LocalEndpoint).Port;
    }

    /// <summary>Holds a loopback port so that nothing else can bind it.</summary>
    public static TcpListener Hold()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0) { ExclusiveAddressUse = true };
        listener.Start();
        return listener;
    }

    public static int PortOf(TcpListener listener) => ((IPEndPoint)listener.LocalEndpoint).Port;
}

/// <summary>A real host server on loopback, over a dev folder with a stand-in UI.</summary>
internal sealed class TestHost : IDisposable
{
    private readonly HttpClient http;

    public TestHost(string index = "", IReadOnlyList<int>? ports = null)
    {
        Repo = Dir.Folder("repo");
        foreach (string name in new[] { "engine", "ui", "agent" })
            Directory.CreateDirectory(Path.Combine(Repo, name));
        File.WriteAllText(Path.Combine(Repo, "ui", "index.html"), index);
        File.WriteAllText(Path.Combine(Repo, "ui", "app.js"), "export const ready = 1;\n");
        Home = Dir.PathOf("home");
        var options = new Options { Home = Home, Browser = true, Port = 0, Dev = Repo };
        var runtime = new RuntimePaths("python.exe", Path.Combine(Repo, "engine"), Path.Combine(Repo, "ui"),
            Path.Combine(Repo, "agent"), Path.Combine(Repo, "notices"), "dev");
        Context = new HostContext(Home, AppSettings.Load(Home), new HostEvents(), runtime)
        {
            OpenFolder = folder => { lock (Opened) Opened.Add(folder); },
            ShotsDir = Dir.PathOf("shots")
        };
        try { Server = ports is null ? HostServer.Start(options, Context) : HostServer.Start(options, Context, ports); }
        catch
        {
            Dir.Dispose();
            throw;
        }
        http = new HttpClient(new SocketsHttpHandler { UseCookies = false, AllowAutoRedirect = false })
        {
            BaseAddress = new Uri($"http://127.0.0.1:{Server.Port}"),
            Timeout = TimeSpan.FromSeconds(30)
        };
    }

    public TempDir Dir { get; } = new();
    public string Repo { get; }
    public string Home { get; }
    public HostContext Context { get; }
    public HostServer Server { get; }
    public List<string> Opened { get; } = [];
    public string Origin => $"http://127.0.0.1:{Server.Port}";

    /// <summary>Sends a request with the host cookie unless told otherwise.</summary>
    public Task<HttpResponseMessage> SendAsync(HttpMethod method, string path, string? json = null, bool cookie = true,
        Action<HttpRequestMessage>? edit = null, HttpCompletionOption completion = HttpCompletionOption.ResponseContentRead)
    {
        var request = new HttpRequestMessage(method, path);
        if (cookie) request.Headers.Add("Cookie", $"rvdbg_host={Server.Token}");
        if (json is not null) request.Content = new StringContent(json, Encoding.UTF8, "application/json");
        edit?.Invoke(request);
        return http.SendAsync(request, completion);
    }

    public async Task<HttpStatusCode> StatusAsync(HttpMethod method, string path, string? json = null, bool cookie = true,
        Action<HttpRequestMessage>? edit = null)
    {
        using var response = await SendAsync(method, path, json, cookie, edit);
        return response.StatusCode;
    }

    public async Task<JsonElement> JsonAsync(HttpMethod method, string path, string? json = null)
    {
        using var response = await SendAsync(method, path, json);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        return TestJson.Parse(await response.Content.ReadAsStringAsync());
    }

    public void Dispose()
    {
        http.Dispose();
        Server.Stop();
        Dir.Dispose();
    }
}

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
        foreach (string name in new[] { "engine", "ui", "agent" })
            Directory.CreateDirectory(Path.Combine(repo, name));
        return Runtime.Resolve(new Options { Home = dir.PathOf("home"), Dev = repo }).Python;
    }
}
