using System.Diagnostics;
using System.Net;

namespace RoNRVDebugger.Tests;

public sealed class HostServerTests
{
    [Fact]
    public async Task Busy_port_is_skipped_for_the_next_candidate()
    {
        using var busy = Ports.Hold();
        int taken = Ports.PortOf(busy);
        int free = Ports.Free();

        using var host = new TestHost("<p>ok</p>", ports: [taken, free]);

        Assert.Equal(free, host.Server.Port);
        Assert.Equal($"http://127.0.0.1:{free}/", host.Server.Url);
        Assert.Equal(HttpStatusCode.OK, await host.StatusAsync(HttpMethod.Get, "/", cookie: false));
    }

    [Fact]
    public void No_free_candidate_names_the_ports_tried()
    {
        using var first = Ports.Hold();
        using var second = Ports.Hold();
        int[] ports = [Ports.PortOf(first), Ports.PortOf(second)];

        var error = Assert.Throws<IOException>(() => new TestHost("", ports: ports).Dispose());

        Assert.Contains(ports[0].ToString(), error.Message);
        Assert.Contains(ports[1].ToString(), error.Message);
    }

    [Fact]
    public async Task Stop_ends_open_event_streams_at_once()
    {
        var host = new TestHost();
        try
        {
            using var response = await host.SendAsync(HttpMethod.Get, "/host/events", completion: HttpCompletionOption.ResponseHeadersRead);
            using var reader = new StreamReader(await response.Content.ReadAsStreamAsync());
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            Assert.StartsWith(":", await reader.ReadLineAsync(timeout.Token));

            var clock = Stopwatch.StartNew();
            host.Server.Stop();
            clock.Stop();

            Assert.True(clock.Elapsed < TimeSpan.FromSeconds(2), $"stopping took {clock.Elapsed}");
            string? rest;
            try { rest = await reader.ReadToEndAsync(timeout.Token); }
            catch (IOException) { rest = null; }
            Assert.DoesNotContain("data:", rest ?? "");
        }
        finally
        {
            host.Dispose();
        }
    }
}
