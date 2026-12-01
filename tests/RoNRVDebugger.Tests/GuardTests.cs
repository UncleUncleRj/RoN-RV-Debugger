using System.Net;

namespace RoNRVDebugger.Tests;

public sealed class GuardTests : IDisposable
{
    private readonly TestHost host = new("<!doctype html><html><head><title>t</title></head><body></body></html>");

    public void Dispose() => host.Dispose();

    [Fact]
    public async Task Host_header_must_be_loopback_port()
    {
        int port = host.Server.Port;
        async Task<HttpStatusCode> WithHost(string value) =>
            await host.StatusAsync(HttpMethod.Get, "/host/info", edit: r => r.Headers.Host = value);

        Assert.Equal(HttpStatusCode.Forbidden, await WithHost("evil.example"));
        Assert.Equal(HttpStatusCode.Forbidden, await WithHost($"evil.example:{port}"));
        Assert.Equal(HttpStatusCode.Forbidden, await WithHost($"127.0.0.1:{port + 1}"));
        Assert.Equal(HttpStatusCode.Forbidden, await WithHost("127.0.0.1"));
        Assert.Equal(HttpStatusCode.Forbidden, await WithHost($"127.0.0.2:{port}"));
        Assert.Equal(HttpStatusCode.OK, await WithHost($"127.0.0.1:{port}"));
        Assert.Equal(HttpStatusCode.OK, await WithHost($"localhost:{port}"));
        Assert.Equal(HttpStatusCode.OK, await WithHost($"LocalHost:{port}"));

        // The index is no exception, and a refusal says why in JSON.
        using var refused = await host.SendAsync(HttpMethod.Get, "/", cookie: false, edit: r => r.Headers.Host = "evil.example");
        Assert.Equal(HttpStatusCode.Forbidden, refused.StatusCode);
        Assert.Equal("application/json", refused.Content.Headers.ContentType?.MediaType);
        Assert.False(string.IsNullOrEmpty(TestJson.Parse(await refused.Content.ReadAsStringAsync()).GetProperty("error").GetString()));
        Assert.False(refused.Headers.Contains("Set-Cookie"));
    }

    [Fact]
    public async Task Cookie_required_except_index()
    {
        using var index = await host.SendAsync(HttpMethod.Get, "/", cookie: false);
        Assert.Equal(HttpStatusCode.OK, index.StatusCode);
        string setCookie = Assert.Single(index.Headers.GetValues("Set-Cookie"));
        string pair = setCookie.Split(';')[0];
        Assert.Equal($"rvdbg_host={host.Server.Token}", pair);
        Assert.Matches("^[0-9a-f]{32}$", host.Server.Token);
        string[] attributes = setCookie.Split(';').Skip(1).Select(a => a.Trim().ToLowerInvariant()).ToArray();
        Assert.Contains("httponly", attributes);
        Assert.Contains("samesite=strict", attributes);
        Assert.Contains("path=/", attributes);

        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/index.html", cookie: false));

        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/host/info", cookie: false));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/app.js", cookie: false));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/", "{}", cookie: false));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/host/info", cookie: false,
            edit: r => r.Headers.Add("Cookie", "rvdbg_host=0123456789abcdef0123456789abcdef")));
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/host/info", cookie: false,
            edit: r => r.Headers.Add("Cookie", pair)));
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/host/info", cookie: false,
            edit: r => r.Headers.Add("Cookie", $"theme=dark; {pair}")));
    }

    [Fact]
    public async Task Cross_origin_post_refused()
    {
        const string prefs = """{"muted":true}""";
        int port = host.Server.Port;

        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs,
            edit: r => r.Headers.Add("Origin", "http://evil.example")));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs,
            edit: r => r.Headers.Add("Origin", "null")));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"logs"}""",
            edit: r => r.Headers.Add("Origin", "http://127.0.0.1:1")));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs,
            edit: r => { r.Headers.Host = $"localhost:{port}"; r.Headers.Add("Origin", host.Origin); }));
        Assert.Empty(host.Opened);
        Assert.Empty(AppSettings.Load(host.Home).Prefs.EnumerateObject());

        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs,
            edit: r => r.Headers.Add("Origin", host.Origin)));
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs,
            edit: r => { r.Headers.Host = $"localhost:{port}"; r.Headers.Add("Origin", $"http://localhost:{port}"); }));
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Put, "/host/prefs", prefs));

        // A read with a foreign Origin (a cross-site WebSocket or fetch) is refused the same way.
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/host/events",
            edit: r => r.Headers.Add("Origin", "http://evil.example")));
    }

    [Theory]
    [InlineData("cross-site", HttpStatusCode.Forbidden)]
    [InlineData("same-site", HttpStatusCode.Forbidden)]
    [InlineData("same-origin", HttpStatusCode.OK)]
    [InlineData("none", HttpStatusCode.OK)]
    public async Task Requests_from_other_sites_are_refused(string site, HttpStatusCode expected)
    {
        Assert.Equal(expected, await host.StatusAsync(HttpMethod.Get, "/host/info",
            edit: r => r.Headers.Add("Sec-Fetch-Site", site)));
        Assert.Equal(expected, await host.StatusAsync(HttpMethod.Get, "/", cookie: false,
            edit: r => r.Headers.Add("Sec-Fetch-Site", site)));
    }
}
