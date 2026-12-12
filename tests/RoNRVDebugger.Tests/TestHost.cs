using System.Net;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>A real host server on loopback, over a dev folder with a stand-in UI.</summary>
internal sealed class TestHost : IDisposable
{
    private readonly HttpClient http;

    public TestHost(string index = "", IReadOnlyList<int>? ports = null)
    {
        Repo = Dir.Folder("repo");
        foreach (string name in new[] { Path.Combine("devtools", "rondbg"), "ui", "agent" })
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
            OpenUrl = url => { lock (Opened) Opened.Add(url); },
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
