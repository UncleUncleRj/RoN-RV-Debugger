using System.Net;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>A real host server (--browser, no window) over a <see cref="SetupRig"/>'s context.</summary>
internal sealed class SetupHost : IDisposable
{
    private readonly HttpClient http;

    public SetupHost(object? fakeConfig = null)
    {
        Rig = new SetupRig(fakeConfig);
        try { Server = HostServer.Start(new Options { Home = Rig.Home, Browser = true, Port = 0 }, Rig.Context); }
        catch
        {
            Rig.Dispose();
            throw;
        }
        http = new HttpClient(new SocketsHttpHandler { UseCookies = false, AllowAutoRedirect = false })
        {
            BaseAddress = new Uri($"http://127.0.0.1:{Server.Port}"),
            Timeout = TimeSpan.FromSeconds(60)
        };
    }

    public SetupRig Rig { get; }
    public HostServer Server { get; }

    public Task<HttpResponseMessage> SendAsync(HttpMethod method, string path, string? json = null, bool cookie = true)
    {
        var request = new HttpRequestMessage(method, path);
        if (cookie) request.Headers.Add("Cookie", $"{HostServer.CookieName}={Server.Token}");
        if (json is not null) request.Content = new StringContent(json, Encoding.UTF8, "application/json");
        return http.SendAsync(request);
    }

    /// <summary>The status and the JSON reply (JSON null for an empty body).</summary>
    public async Task<(HttpStatusCode Status, JsonElement Body)> CallAsync(HttpMethod method, string path, string? json = null)
    {
        using HttpResponseMessage response = await SendAsync(method, path, json);
        string text = await response.Content.ReadAsStringAsync();
        if (text.Length > 0) Assert.Equal("application/json", response.Content.Headers.ContentType?.MediaType);
        return (response.StatusCode, TestJson.Parse(text.Length == 0 ? "null" : text));
    }

    public void Dispose()
    {
        http.Dispose();
        Server.Terminal.StopAsync().GetAwaiter().GetResult();
        Server.Stop();
        Rig.Dispose();
    }
}
