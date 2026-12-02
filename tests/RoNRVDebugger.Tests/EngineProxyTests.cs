using System.Diagnostics;
using System.Net;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

public sealed class EngineProxyTests
{
    private static readonly TimeSpan StartWithin = TimeSpan.FromSeconds(10);

    /// <summary>A host server whose engine is the stand-in, running.</summary>
    private static async Task<(TestHost Host, EngineHost Engine)> HostWithEngineAsync(TempDir dir)
    {
        var host = new TestHost();
        host.Context.Settings.SetupDone = true;
        EngineHost engine = EngineHost.Owned(host.Context, job: null, () => FakeEngine.Info(dir));
        engine.Start();
        await FakeEngine.WaitForAsync(() => host.Context.EngineStatus(), "running", StartWithin);
        return (host, engine);
    }

    /// <summary>Reads from <paramref name="stream"/> until <paramref name="marker"/> has come <paramref name="times"/> times.</summary>
    private static async Task ReadUntilAsync(Stream stream, string marker, int times, TimeSpan within)
    {
        using var timeout = new CancellationTokenSource(within);
        var seen = new StringBuilder();
        byte[] buffer = new byte[4096];
        while (CountOf(seen.ToString(), marker) < times)
        {
            int read = await stream.ReadAsync(buffer, timeout.Token);
            Assert.True(read > 0, "the stream ended");
            seen.Append(Encoding.Latin1.GetString(buffer, 0, read));
        }
    }

    private static int CountOf(string text, string marker)
    {
        int count = 0;
        for (int at = text.IndexOf(marker, StringComparison.Ordinal); at >= 0; at = text.IndexOf(marker, at + marker.Length, StringComparison.Ordinal))
            count++;
        return count;
    }

    [Fact]
    public async Task Streams_without_buffering()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/api/echo")); // warm the connections

        var clock = Stopwatch.StartNew();
        using HttpResponseMessage response = await host.SendAsync(HttpMethod.Get, "/stream.mjpg",
            completion: HttpCompletionOption.ResponseHeadersRead);
        // The stand-in answers 403 without X-Rvdbg-Secret, so a 200 means the proxy sent it.
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal("multipart/x-mixed-replace; boundary=frame", response.Content.Headers.ContentType!.ToString());
        await using Stream stream = await response.Content.ReadAsStreamAsync();

        await ReadUntilAsync(stream, "FAKE-JPEG-PART", 1, TimeSpan.FromSeconds(5));
        Assert.True(clock.Elapsed < TimeSpan.FromMilliseconds(500), $"the first part took {clock.ElapsedMilliseconds} ms");
        // Every part as it comes: two more, 200 ms apart.
        await ReadUntilAsync(stream, "FAKE-JPEG-PART", 2, TimeSpan.FromSeconds(5));
        Assert.True(clock.Elapsed < TimeSpan.FromMilliseconds(1200), $"three parts took {clock.ElapsedMilliseconds} ms");
    }

    [Fact]
    public async Task Sse_passes_through()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/api/echo"));

        var clock = Stopwatch.StartNew();
        using HttpResponseMessage response = await host.SendAsync(HttpMethod.Get, "/events",
            completion: HttpCompletionOption.ResponseHeadersRead);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal("text/event-stream", response.Content.Headers.ContentType!.MediaType);
        await using Stream stream = await response.Content.ReadAsStreamAsync();

        await ReadUntilAsync(stream, "data: {\"type\": \"hello\"}\n\n", 1, TimeSpan.FromSeconds(5));
        Assert.True(clock.Elapsed < TimeSpan.FromMilliseconds(500), $"the first event took {clock.ElapsedMilliseconds} ms");
    }

    [Fact]
    public async Task Api_requests_carry_the_secret_and_the_body_but_not_the_host_cookie()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;

        using HttpResponseMessage response = await host.SendAsync(HttpMethod.Post, "/api/echo/talk?n=3", """{"text":"hi"}""",
            edit: request => request.Headers.Add("X-Rvdbg-Secret", "forged"));
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal("yes", response.Headers.GetValues("X-Fake-Engine").Single());
        JsonElement echo = TestJson.Parse(await response.Content.ReadAsStringAsync());

        Assert.Equal("POST", echo.GetProperty("method").GetString());
        Assert.Equal("/api/echo/talk?n=3", echo.GetProperty("path").GetString());
        Assert.Equal("""{"text":"hi"}""", echo.GetProperty("body").GetString());
        JsonElement headers = echo.GetProperty("headers");
        Assert.Equal(engine.HttpTarget!.Secret, headers.GetProperty("x-rvdbg-secret").GetString());
        Assert.StartsWith("application/json", headers.GetProperty("content-type").GetString());
        Assert.Equal($"127.0.0.1:{new Uri(engine.HttpTarget.BaseAddress, "/").Port}", headers.GetProperty("host").GetString());
        Assert.False(headers.TryGetProperty("cookie", out JsonElement _), "the host's cookie reached the engine");
    }

    [Fact]
    public async Task Engine_down_gives_503_json()
    {
        using var host = new TestHost();
        // No engine at all, then an engine that is stopped.
        foreach (bool attach in new[] { false, true })
        {
            if (attach) EngineHost.Owned(host.Context, job: null, () => throw new InvalidOperationException("never started"));
            foreach (string path in new[] { "/api/status", "/stream.mjpg", "/audio.pcm", "/events" })
            {
                using HttpResponseMessage response = await host.SendAsync(HttpMethod.Get, path);
                Assert.Equal(HttpStatusCode.ServiceUnavailable, response.StatusCode);
                Assert.Equal("application/json", response.Content.Headers.ContentType!.MediaType);
                Assert.Equal("""{"error":"engine not running"}""", await response.Content.ReadAsStringAsync());
            }
        }
    }

    [Fact]
    public async Task Proxy_needs_the_host_cookie()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;

        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/api/echo", cookie: false));
    }

    [Fact]
    public async Task Client_disconnect_cancels_the_upstream()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;

        async Task<int> OpenStreamsAsync() =>
            (await host.JsonAsync(HttpMethod.Get, "/api/streams")).GetProperty("open").GetInt32();

        HttpResponseMessage response = await host.SendAsync(HttpMethod.Get, "/stream.mjpg",
            completion: HttpCompletionOption.ResponseHeadersRead);
        Stream stream = await response.Content.ReadAsStreamAsync();
        await ReadUntilAsync(stream, "FAKE-JPEG-PART", 1, TimeSpan.FromSeconds(5));
        Assert.Equal(1, await OpenStreamsAsync());

        await stream.DisposeAsync();
        response.Dispose();

        var deadline = DateTime.UtcNow + TimeSpan.FromSeconds(3);
        while (await OpenStreamsAsync() != 0)
        {
            Assert.True(DateTime.UtcNow < deadline, "the engine still streams to a client that left");
            await Task.Delay(50);
        }
    }

    [Fact]
    public async Task Stop_ends_proxied_streams_at_once()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        try
        {
            using HttpResponseMessage response = await host.SendAsync(HttpMethod.Get, "/events",
                completion: HttpCompletionOption.ResponseHeadersRead);
            Assert.Equal(HttpStatusCode.OK, response.StatusCode);

            var clock = Stopwatch.StartNew();
            host.Server.Stop();
            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(2), $"stopping took {clock.Elapsed}");
        }
        finally
        {
            host.Dispose();
        }
    }

    [Fact]
    public async Task Restart_route_starts_a_new_engine_and_publishes_its_states()
    {
        using var dir = new TempDir();
        var (host, engine) = await HostWithEngineAsync(dir);
        await using var _ = engine;
        using var __ = host;
        int first = EnginePortFile.TryRead(Path.Combine(dir.Root, "state", "port.json"))!.Pid;
        using HostEvents.Subscription events = host.Context.Events.Subscribe();

        using HttpResponseMessage response = await host.SendAsync(HttpMethod.Post, "/host/engine/restart", "{}");
        Assert.Equal(HttpStatusCode.Accepted, response.StatusCode);

        using var timeout = new CancellationTokenSource(StartWithin);
        var states = new List<string>();
        while (!states.Contains("""{"type":"engine","state":"running","error":null}"""))
            states.Add(await events.Reader.ReadAsync(timeout.Token));
        Assert.Equal(
            [
                """{"type":"engine","state":"stopped","error":null}""",
                """{"type":"engine","state":"starting","error":null}""",
                """{"type":"engine","state":"running","error":null}"""
            ], states);
        Assert.NotEqual(first, EnginePortFile.TryRead(Path.Combine(dir.Root, "state", "port.json"))!.Pid);
        JsonElement info = await host.JsonAsync(HttpMethod.Get, "/host/info");
        Assert.Equal("running", info.GetProperty("engine").GetProperty("state").GetString());
    }

    [Fact]
    public async Task Restart_is_refused_for_an_engine_the_program_did_not_start()
    {
        using var host = new TestHost();
        EngineHost.External(host.Context, new EngineHttpTarget(new Uri("http://127.0.0.1:9/"), null), stateDir: null);

        using HttpResponseMessage response = await host.SendAsync(HttpMethod.Post, "/host/engine/restart", "{}");

        Assert.Equal(HttpStatusCode.Conflict, response.StatusCode);
        Assert.Contains("--engine-http", await response.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task External_engine_is_proxied_without_starting_anything()
    {
        using var dir = new TempDir();
        await using var real = new EngineProcess(job: null);
        EngineStartInfo info = FakeEngine.Info(dir);
        real.Start(info);
        await FakeEngine.WaitForAsync(() => real.State, "running", StartWithin);
        using var host = new TestHost();
        EngineHost engine = EngineHost.External(host.Context, real.HttpTarget!, info.StateDir);

        Assert.Equal("running", host.Context.EngineStatus().State);
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/api/echo"));
        Assert.False(await engine.GameRunningAsync(TimeSpan.FromSeconds(5)));

        await engine.StopAsync(); // the program did not start it, so it keeps running
        Assert.Equal("running", real.State.State);
    }

    [Fact]
    public async Task Game_running_comes_from_status()
    {
        using var dir = new TempDir();
        using var host = new TestHost();
        await using EngineHost engine = EngineHost.Owned(host.Context, job: null,
            () => FakeEngine.Info(dir, new Dictionary<string, string> { ["FAKE_ENGINE_GAME"] = "1" }));
        Assert.False(await engine.GameRunningAsync(TimeSpan.FromSeconds(5))); // not started

        engine.Start();
        await FakeEngine.WaitForAsync(() => engine.State, "running", StartWithin);

        Assert.True(await engine.GameRunningAsync(TimeSpan.FromSeconds(5)));
    }
}
