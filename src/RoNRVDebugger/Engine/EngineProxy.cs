using System.Buffers;
using Microsoft.AspNetCore.Http.Features;

namespace RoNRVDebugger;

/// <summary>
/// The engine's routes on the host's origin (C7): /api/*, /stream.mjpg, /audio.pcm and /events go to the engine's HTTP
/// port with X-Rvdbg-Secret, streamed as they come (no buffering, a flush after every read), and end when the page
/// leaves or the server stops. Also POST /host/engine/restart.
/// </summary>
internal static class EngineProxy
{
    public const string SecretHeader = "X-Rvdbg-Secret";

    /// <summary>Headers that belong to one connection, plus those the host keeps for itself (its cookie stays here).</summary>
    private static readonly HashSet<string> NotForwarded = new(StringComparer.OrdinalIgnoreCase)
    {
        "Connection", "Keep-Alive", "Proxy-Authenticate", "Proxy-Authorization", "Proxy-Connection", "TE", "Trailer",
        "Transfer-Encoding", "Upgrade", "Host", "Cookie", SecretHeader
    };

    private static readonly HashSet<string> NotReturned = new(StringComparer.OrdinalIgnoreCase)
    {
        "Connection", "Keep-Alive", "Proxy-Authenticate", "Proxy-Connection", "TE", "Trailer", "Transfer-Encoding",
        "Upgrade", "Set-Cookie", "Server"
    };

    /// <summary>One client for every proxied request: no cookies, no redirects, no system proxy, no time limit (streams).</summary>
    private static readonly HttpClient Upstream = new(new SocketsHttpHandler
    {
        UseCookies = false,
        AllowAutoRedirect = false,
        UseProxy = false,
        AutomaticDecompression = System.Net.DecompressionMethods.None,
        ConnectTimeout = TimeSpan.FromSeconds(5),
        PooledConnectionIdleTimeout = TimeSpan.FromSeconds(30)
    })
    {
        Timeout = Timeout.InfiniteTimeSpan
    };

    /// <summary>Maps the proxied routes and the restart; the engine is <see cref="HostContext.Engine"/>, read per request.</summary>
    public static void MapEngineProxy(this WebApplication app, HostContext ctx)
    {
        CancellationToken stopping = app.Lifetime.ApplicationStopping;
        RequestDelegate proxy = http => ForwardAsync(http, ctx.Engine?.HttpTarget, stopping);
        foreach (string pattern in new[] { "/api/{**rest}", "/stream.mjpg", "/audio.pcm", "/events" })
            app.Map(pattern, proxy);
        app.MapPost("/host/engine/restart", (HttpContext http) => RestartAsync(http, ctx));
    }

    /// <summary>POST /host/engine/restart: 202, then the engine stops and starts in the background; its states come as events.</summary>
    private static Task RestartAsync(HttpContext http, HostContext ctx)
    {
        EngineHost? engine = ctx.Engine;
        (int status, string? error) = engine switch
        {
            null => (StatusCodes.Status503ServiceUnavailable, "engine not running"),
            { IsExternal: true } => (StatusCodes.Status409Conflict,
                "The engine runs outside RoN-RV-Debugger (--engine-http): restart it there."),
            _ when !ctx.Settings.SetupDone => (StatusCodes.Status409Conflict, "Finish setup first; then the engine starts."),
            _ => (StatusCodes.Status202Accepted, null)
        };
        if (error is null)
        {
            _ = Task.Run(async () =>
            {
                try { await engine!.RestartAsync(); }
                catch (Exception e) { HostLog.Write($"Restarting the engine failed: {e}"); }
            });
        }
        http.Response.StatusCode = status;
        return error is null ? http.Response.WriteAsJsonAsync(new { ok = true }) : http.Response.WriteAsJsonAsync(new { error });
    }

    /// <summary>Sends the request on to the engine and streams the answer back; 503 JSON when no engine runs.</summary>
    internal static async Task ForwardAsync(HttpContext http, EngineHttpTarget? target, CancellationToken stopping)
    {
        if (target is null)
        {
            await WriteErrorAsync(http, StatusCodes.Status503ServiceUnavailable, "engine not running");
            return;
        }
        using var end = CancellationTokenSource.CreateLinkedTokenSource(http.RequestAborted, stopping);
        HttpRequest request = http.Request;
        var uri = new Uri(target.BaseAddress, request.PathBase.Add(request.Path).ToUriComponent() + request.QueryString.ToUriComponent());
        using var message = new HttpRequestMessage(new HttpMethod(request.Method), uri);
        if (http.Features.Get<IHttpRequestBodyDetectionFeature>()?.CanHaveBody == true)
            message.Content = new StreamContent(request.Body);
        foreach (var (name, values) in request.Headers)
        {
            if (NotForwarded.Contains(name)) continue;
            if (!message.Headers.TryAddWithoutValidation(name, (IEnumerable<string?>)values))
                message.Content?.Headers.TryAddWithoutValidation(name, (IEnumerable<string?>)values);
        }
        if (target.Secret is not null) message.Headers.TryAddWithoutValidation(SecretHeader, target.Secret);

        HttpResponseMessage response;
        try
        {
            response = await Upstream.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, end.Token);
        }
        catch (OperationCanceledException)
        {
            return; // the page left, or the server stops
        }
        catch (HttpRequestException e)
        {
            await WriteErrorAsync(http, StatusCodes.Status502BadGateway, $"The engine did not answer: {e.Message}");
            return;
        }

        using (response)
        {
            http.Response.StatusCode = (int)response.StatusCode;
            foreach (var (name, values) in response.Headers.Concat(response.Content.Headers))
                if (!NotReturned.Contains(name)) http.Response.Headers[name] = values.ToArray();
            http.Features.Get<IHttpResponseBodyFeature>()?.DisableBuffering();
            byte[] buffer = ArrayPool<byte>.Shared.Rent(64 * 1024);
            try
            {
                await http.Response.StartAsync(end.Token);
                await using Stream body = await response.Content.ReadAsStreamAsync(end.Token);
                int read;
                while ((read = await body.ReadAsync(buffer, end.Token)) > 0)
                {
                    await http.Response.Body.WriteAsync(buffer.AsMemory(0, read), end.Token);
                    await http.Response.Body.FlushAsync(end.Token);
                }
            }
            catch (Exception e) when (e is OperationCanceledException or IOException or HttpRequestException)
            {
                // The page left, the server stops, or the engine went away mid-stream: the answer just ends.
                if (!http.RequestAborted.IsCancellationRequested && !stopping.IsCancellationRequested) http.Abort();
            }
            finally
            {
                ArrayPool<byte>.Shared.Return(buffer);
            }
        }
    }

    private static Task WriteErrorAsync(HttpContext http, int status, string error)
    {
        http.Response.StatusCode = status;
        return http.Response.WriteAsJsonAsync(new { error }, http.RequestAborted);
    }
}
