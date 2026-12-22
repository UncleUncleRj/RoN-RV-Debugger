using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.AspNetCore.StaticFiles;
using Microsoft.Extensions.FileProviders;

namespace RoNRVDebugger;

/// <summary>
/// The loopback server: the page from <see cref="RuntimePaths.Ui"/>, the host API under /host, and the
/// extension points the engine proxy, the agent and setup fill in. Every request passes the guard first.
/// </summary>
internal sealed partial class HostServer : IAsyncDisposable
{
    public const int FirstPort = 5280, LastPort = 5299;
    public const string CookieName = "rvdbg_host";

    /// <summary>The query parameter of <see cref="LaunchUrl"/> that carries the token.</summary>
    private const string TokenParameter = "t";

    /// <summary>The largest JSON body the host routes read.</summary>
    private const int MaxBodyBytes = 1024 * 1024;

    private readonly WebApplication app;
    private readonly PhysicalFileProvider files;
    private int stopped;

    private HostServer(WebApplication app, PhysicalFileProvider files, int port, string token, TerminalHub terminal)
    {
        this.app = app;
        this.files = files;
        Port = port;
        Token = token;
        Terminal = terminal;
    }

    public int Port { get; }

    /// <summary>The terminal session (the agent or the installer); stop it when the program closes.</summary>
    public TerminalHub Terminal { get; }

    /// <summary>
    /// This start's secret: the page gets it as the rvdbg_host cookie through <see cref="LaunchUrl"/> only, and every other
    /// request must bring it.
    /// </summary>
    public string Token { get; }

    public string Url => $"http://127.0.0.1:{Port}/";

    /// <summary>
    /// The address that hands the page its cookie (<see cref="Url"/> with ?t=<see cref="Token"/>): the window opens it, and
    /// --browser prints it. The plain address without the cookie gets only a page that says where to open the program.
    /// </summary>
    public string LaunchUrl => $"{Url}?{TokenParameter}={Token}";

    /// <summary>Starts the server on the port --port names (0 = any free one), otherwise on the first free one of 5280 to 5299.</summary>
    public static HostServer Start(Options options, HostContext ctx) =>
        Start(options, ctx, options.Port is { } chosen ? [chosen] : [.. Enumerable.Range(FirstPort, LastPort - FirstPort + 1)]);

    /// <summary>Starts the server on the first of <paramref name="ports"/> that is free (IOException when none is).</summary>
    internal static HostServer Start(Options options, HostContext ctx, IReadOnlyList<int> ports)
    {
        string mode = options.Browser ? "browser" : "window";
        // Off the caller's thread: the window's thread (and a test runner) has a synchronization context of its own.
        return Task.Run(async () =>
        {
            var refused = new List<string>();
            foreach (int port in ports)
            {
                HostServer? server = await TryStartAsync(port, mode, ctx, refused);
                if (server is not null) return server;
            }
            throw new IOException($"No free local port to listen on (tried {string.Join(", ", ports)}): {string.Join("; ", refused)}. " +
                "Close the program that uses them, or start with --port N.");
        }).GetAwaiter().GetResult();
    }

    /// <summary>Stops the server; open streams end at once. Safe to call more than once.</summary>
    public void Stop() => Task.Run(() => DisposeAsync().AsTask()).GetAwaiter().GetResult();

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref stopped, 1) == 1) return;
        try { await app.StopAsync(); }
        finally
        {
            await app.DisposeAsync();
            files.Dispose();
        }
    }

    private static async Task<HostServer?> TryStartAsync(int port, string mode, HostContext ctx, List<string> refused)
    {
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions
        {
            Args = [],
            ContentRootPath = AppContext.BaseDirectory
        });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(kestrel =>
        {
            kestrel.AddServerHeader = false;
            kestrel.Listen(IPAddress.Loopback, port);
        });
        // The program decides when to stop (window close, Ctrl+C in --browser), not the console lifetime.
        builder.Services.AddSingleton<IHostLifetime, ProgramLifetime>();
        builder.Services.Configure<HostOptions>(host => host.ShutdownTimeout = TimeSpan.FromSeconds(5));
        WebApplication app = builder.Build();
        var files = new PhysicalFileProvider(ctx.Runtime.Ui);
        string token = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(16));
        var terminal = new TerminalHub(ctx.Events, () => ctx.Settings.UseOwnClaudeSetup ? "own" : "isolated");
        Configure(app, ctx, files, token, mode, terminal);
        try
        {
            await app.StartAsync();
        }
        catch (Exception e) when (e is IOException or SocketException) // in use, or reserved for another program (Hyper-V)
        {
            refused.Add($"{port}: {e.Message.TrimEnd('.')}");
            await app.DisposeAsync();
            files.Dispose();
            return null;
        }
        string address = app.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
        return new HostServer(app, files, new Uri(address).Port, token, terminal);
    }

    private static void Configure(WebApplication app, HostContext ctx, PhysicalFileProvider files, string token, string mode,
        TerminalHub terminal)
    {
        var guard = new Guard(token);
        app.Use(async (http, next) =>
        {
            if (guard.Refusal(http) is { } refusal)
            {
                guard.Log(http, refusal);
                await WriteJsonAsync(http, StatusCodes.Status403Forbidden, new { error = refusal });
                return;
            }
            IHeaderDictionary headers = http.Response.Headers;
            headers.CacheControl = "no-store";
            headers.XContentTypeOptions = "nosniff";
            headers.XFrameOptions = "SAMEORIGIN";
            headers["Referrer-Policy"] = "no-referrer";
            await next(http);
        });

        RequestDelegate index = http => ServeIndexAsync(http, ctx, guard, token, mode);
        app.MapGet("/", index);
        app.MapGet("/index.html", index);

        app.MapGet("/host/info", () =>
        {
            ctx.NotePageReached(); // the page's first call, with its cookie
            return Results.Json(new
            {
                version = HostContext.Version,
                build = ctx.Runtime.Build,
                mode,
                engine = ctx.EngineStatus(),
                setupDone = ctx.Settings.SetupDone,
                agent = ctx.AgentStatus(),
                markKey = MarkKey.Default,
                severeKey = MarkKey.SevereDefault,
                askModel = ctx.AskModel,
                update = ctx.UpdateView()
            });
        });
        app.MapGet("/host/settings", () => Results.Json(ctx.Settings.PublicView()));
        app.MapPut("/host/settings", (HttpContext http) => ChangeSettingsAsync(http, ctx, settings =>
        {
            settings.Update(Body(http));
            return settings.PublicView();
        }));
        app.MapGet("/host/prefs", () => Results.Json(ctx.Settings.Prefs));
        app.MapPut("/host/prefs", (HttpContext http) => ChangeSettingsAsync(http, ctx, settings =>
        {
            settings.SetPrefs(Body(http));
            return settings.Prefs;
        }));
        app.MapGet("/host/events", (HttpContext http) => StreamEventsAsync(http, ctx, app.Lifetime.ApplicationStopping));
        app.MapPost("/host/open", (HttpContext http) => OpenAsync(http, ctx));
        // Apply & Restart: the person's press in the page. The guard asks for the page's cookie, and nothing else
        // (engine, agent, terminal) is given it.
        app.MapPost("/host/update/apply", () => ctx.Updater is not { } updater
            ? Results.Json(new { error = "There is no update to install." }, statusCode: StatusCodes.Status404NotFound)
            : updater.Press()
                ? Results.Json(new { ok = true })
                : Results.Json(new { error = "The update cannot be applied." }, statusCode: StatusCodes.Status409Conflict));
        app.MapPost("/host/foreground", () => ctx.AllowForeground()
            ? Results.Json(new { ok = true })
            : Results.Json(new { ok = false, error = "Windows did not let this program pass on the foreground." }));
        app.MapPost("/host/markkey", (HttpContext http) => MarkKeyAsync(http, ctx));
        // The model question was answered (the page saved agentModel through PUT /host/settings) or closed: not asked again.
        app.MapPost("/host/model-asked", () =>
        {
            ctx.AskModel = false;
            return Results.Json(new { ok = true });
        });

        app.MapEngineProxy(ctx);
        app.MapAgentEndpoints(ctx, terminal);
        app.MapSetupEndpoints(ctx, terminal);

        // Paths that do not look like files: a JSON 404. File-like paths fall through to the page's files.
        app.MapFallback(() => Results.Json(new { error = "not found" }, statusCode: StatusCodes.Status404NotFound));

        var types = new FileExtensionContentTypeProvider();
        types.Mappings[".js"] = "text/javascript";
        types.Mappings[".mjs"] = "text/javascript";
        types.Mappings[".woff2"] = "font/woff2";
        types.Mappings[".wasm"] = "application/wasm";
        app.UseStaticFiles(new StaticFileOptions { FileProvider = files, ContentTypeProvider = types });
    }

    /// <summary>
    /// GET / and /index.html. The token link (?t=, <see cref="LaunchUrl"/>) sets the session cookie and sends the page on to
    /// the plain address, so the token leaves the address bar. With the cookie: the page, read on every request, with the
    /// mode meta. Without either: a short page that says to open the program from its own window, and no cookie, so a
    /// program that only asks for the page never gets the token.
    /// </summary>
    private static async Task ServeIndexAsync(HttpContext http, HostContext ctx, Guard guard, string token, string mode)
    {
        if (guard.HasToken(http.Request.Query[TokenParameter].ToString()))
        {
            http.Response.Cookies.Append(CookieName, token, new CookieOptions
            {
                HttpOnly = true,
                SameSite = SameSiteMode.Strict,
                Path = "/",
                IsEssential = true
            });
            http.Response.StatusCode = StatusCodes.Status303SeeOther;
            http.Response.Headers.Location = "/";
            return;
        }
        if (!guard.HasToken(http.Request.Cookies[CookieName]))
        {
            guard.Log(http, "The page without the token link or the session cookie.");
            http.Response.StatusCode = StatusCodes.Status403Forbidden;
            http.Response.ContentType = "text/html; charset=utf-8";
            await http.Response.WriteAsync(NoSessionPage, Encoding.UTF8, http.RequestAborted);
            return;
        }
        string file = Path.Combine(ctx.Runtime.Ui, "index.html");
        string html;
        try { html = await File.ReadAllTextAsync(file, http.RequestAborted); }
        catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException)
        {
            await WriteJsonAsync(http, StatusCodes.Status404NotFound, new { error = $"index.html is missing from {ctx.Runtime.Ui}" });
            return;
        }
        http.Response.ContentType = "text/html; charset=utf-8";
        await http.Response.WriteAsync(InjectMode(html, mode), Encoding.UTF8, http.RequestAborted);
    }

    /// <summary>What the plain address shows without the session cookie (a stale tab, another program, another account).</summary>
    private const string NoSessionPage = """
        <!doctype html>
        <html lang="en"><head><meta charset="utf-8"><title>RoN-RV-Debugger</title></head>
        <body style="font-family: system-ui, sans-serif; max-width: 36em; margin: 3em auto; padding: 0 1em">
        <h1 style="font-size: 1.3em">Open RoN-RV-Debugger from its own window.</h1>
        <p>This address works only in the window the program opens. Started with --browser? Open the address it printed,
        which carries the key for this session.</p>
        </body></html>
        """;

    /// <summary>
    /// Sets &lt;meta name="rvdbg-mode" content="window|browser"&gt;: replaces the page's own tag, or puts one right after
    /// &lt;head&gt; (else after &lt;html&gt;, else after the doctype, else first).
    /// </summary>
    internal static string InjectMode(string html, string mode)
    {
        string meta = $"<meta name=\"rvdbg-mode\" content=\"{mode}\">";
        Match existing = ModeMeta().Match(html);
        if (existing.Success)
            return string.Concat(html.AsSpan(0, existing.Index), meta, html.AsSpan(existing.Index + existing.Length));
        foreach (Regex opening in new[] { HeadTag(), HtmlTag(), Doctype() })
        {
            Match tag = opening.Match(html);
            if (tag.Success) return html.Insert(tag.Index + tag.Length, meta);
        }
        return meta + html;
    }

    [GeneratedRegex("""<meta\b[^>]*?\sname\s*=\s*(?:"rvdbg-mode"|'rvdbg-mode'|rvdbg-mode(?=[\s/>]))[^>]*>""", RegexOptions.IgnoreCase)]
    private static partial Regex ModeMeta();

    [GeneratedRegex(@"<head\b[^>]*>", RegexOptions.IgnoreCase)]
    private static partial Regex HeadTag();

    [GeneratedRegex(@"<html\b[^>]*>", RegexOptions.IgnoreCase)]
    private static partial Regex HtmlTag();

    [GeneratedRegex(@"<!doctype\b[^>]*>", RegexOptions.IgnoreCase)]
    private static partial Regex Doctype();

    /// <summary>
    /// Reads the JSON body (400 when it is not JSON, 413 over 1 MiB), applies the change, saves the settings file and
    /// answers with what <paramref name="change"/> returns; ArgumentException from the change is a 400.
    /// </summary>
    private static async Task ChangeSettingsAsync(HttpContext http, HostContext ctx, Func<AppSettings, object> change)
    {
        if (!await ReadBodyAsync(http)) return;
        object result;
        try { result = change(ctx.Settings); }
        catch (ArgumentException e)
        {
            await WriteJsonAsync(http, StatusCodes.Status400BadRequest, new { error = e.Message });
            return;
        }
        try { ctx.Settings.Save(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            HostLog.Write($"Saving the settings failed: {e.Message}");
            await WriteJsonAsync(http, StatusCodes.Status500InternalServerError, new { error = $"The settings could not be saved: {e.Message}" });
            return;
        }
        await WriteJsonAsync(http, StatusCodes.Status200OK, result);
    }

    /// <summary>
    /// POST /host/open {"what": workspace|reports|logs|shots|notices}: shows that folder in Explorer; {"what": "run",
    /// "path"} shows a run folder (see <see cref="RunFolderProblem"/>); {"what": "incident", "path"} a severe problem's
    /// folder in a run (see <see cref="IncidentFolderProblem"/>).
    /// </summary>
    private static async Task OpenAsync(HttpContext http, HostContext ctx)
    {
        if (!await ReadBodyAsync(http)) return;
        JsonElement body = Body(http);
        string? what = body.ValueKind == JsonValueKind.Object && body.TryGetProperty("what", out JsonElement value)
            && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
        if (what is "run" or "incident")
        {
            await OpenRunAsync(http, ctx, body, incident: what == "incident");
            return;
        }
        if (what == "update")
        {
            await OpenUpdateAsync(http, ctx);
            return;
        }
        string? workspace = ctx.Settings.WorkspaceDir;
        // Our own folders are made on demand; the workspace and the notices come from setup and the runtime.
        (string? Folder, bool Create)? target = what switch
        {
            "logs" => (ctx.LogsDir, true),
            "shots" => (ctx.ShotsDir, true),
            "workspace" => (workspace, false),
            "reports" => (workspace is null ? null : Path.Combine(workspace, "reports"), false),
            "notices" => (ctx.Runtime.Notices, false),
            _ => null
        };
        if (target is null)
        {
            await WriteJsonAsync(http, StatusCodes.Status400BadRequest, new { error = "what must be workspace, reports, logs, shots, notices, run or update." });
            return;
        }
        (string? folder, bool create) = target.Value;
        if (folder is not null && create) Directory.CreateDirectory(folder);
        if (folder is null || !Directory.Exists(folder))
        {
            await WriteJsonAsync(http, StatusCodes.Status404NotFound,
                new { error = folder is null ? $"There is no {what} folder yet: finish setup first." : $"{folder} does not exist yet." });
            return;
        }
        try { ctx.OpenFolder(folder); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            await WriteJsonAsync(http, StatusCodes.Status500InternalServerError, new { error = $"Explorer did not open {folder}: {e.Message}" });
            return;
        }
        http.Response.StatusCode = StatusCodes.Status204NoContent;
    }

    /// <summary>
    /// POST /host/open {"what":"update"}: the new release's page in the browser; 404 when no newer release was found. Only
    /// an address under <see cref="UpdateCheck.ReleasesUrl"/> is opened.
    /// </summary>
    private static async Task OpenUpdateAsync(HttpContext http, HostContext ctx)
    {
        if (ctx.Update is not { } update || !update.Url.StartsWith(UpdateCheck.ReleasesUrl, StringComparison.Ordinal))
        {
            await WriteJsonAsync(http, StatusCodes.Status404NotFound, new { error = "No newer version was found." });
            return;
        }
        try { ctx.OpenUrl(update.Url); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            await WriteJsonAsync(http, StatusCodes.Status500InternalServerError, new { error = $"The browser did not open: {e.Message}" });
            return;
        }
        HostLog.Write($"Opened the release page {update.Url}.");
        http.Response.StatusCode = StatusCodes.Status204NoContent;
    }

    /// <summary>
    /// POST /host/markkey {"on": bool, "key"?: "Ctrl+Shift+F9", "severeKey"?: "Ctrl+Shift+F10", "sound"?: bool} →
    /// {"ok", "key", "error"?, "severeKey", "severeError"?}: registers the mark key and the severe mark key on the window
    /// (on) or lets them go (off). Ok false when there is no window or Windows refuses the mark key; severeError when it
    /// refuses the severe mark key; 400 with {"ok": false, "error"} for a body that is not that shape, a key that does not
    /// parse, or the same chord for both. Keys and sound default to the last ones (at first <see cref="MarkKey.Default"/>,
    /// <see cref="MarkKey.SevereDefault"/> and sound on).
    /// </summary>
    private static async Task MarkKeyAsync(HttpContext http, HostContext ctx)
    {
        if (!await ReadBodyAsync(http)) return;
        JsonElement body = Body(http);
        JsonElement value;
        bool? on = null, sound = ctx.MarkKey.Sound;
        string? key = null, severeKey = null;
        string? problem = null;
        if (body.ValueKind != JsonValueKind.Object) problem = "The body must be a JSON object.";
        else
        {
            if (body.TryGetProperty("on", out value) && value.ValueKind is JsonValueKind.True or JsonValueKind.False)
                on = value.GetBoolean();
            else problem = "on must be true or false.";
            if (body.TryGetProperty("key", out value) && value.ValueKind != JsonValueKind.Null)
            {
                if (value.ValueKind == JsonValueKind.String) key = value.GetString();
                else problem = "key must be text such as \"Ctrl+Shift+F9\".";
            }
            if (body.TryGetProperty("severeKey", out value) && value.ValueKind != JsonValueKind.Null)
            {
                if (value.ValueKind == JsonValueKind.String) severeKey = value.GetString();
                else problem = "severeKey must be text such as \"Ctrl+Shift+F10\".";
            }
            if (body.TryGetProperty("sound", out value) && value.ValueKind != JsonValueKind.Null)
            {
                if (value.ValueKind is JsonValueKind.True or JsonValueKind.False) sound = value.GetBoolean();
                else problem = "sound must be true or false.";
            }
        }
        if (problem is not null || on is null)
        {
            await WriteJsonAsync(http, StatusCodes.Status400BadRequest, new { ok = false, error = problem });
            return;
        }
        MarkKeyResult result;
        try { result = await ctx.MarkKey.SetAsync(on.Value, key, sound.Value, severeKey); }
        catch (ArgumentException e)
        {
            await WriteJsonAsync(http, StatusCodes.Status400BadRequest, new { ok = false, error = e.Message });
            return;
        }
        var reply = new Dictionary<string, object?> { ["ok"] = result.Ok, ["key"] = result.Key };
        if (result.Error is not null) reply["error"] = result.Error;
        reply["severeKey"] = result.SevereKey;
        if (result.SevereError is not null) reply["severeError"] = result.SevereError;
        await WriteJsonAsync(http, StatusCodes.Status200OK, reply);
    }

    /// <summary>{"what": "run" or "incident", "path"}: 204 and Explorer, or 400/404 {"ok": false, "error"}.</summary>
    private static async Task OpenRunAsync(HttpContext http, HostContext ctx, JsonElement body, bool incident = false)
    {
        string? path = body.TryGetProperty("path", out JsonElement value) && value.ValueKind == JsonValueKind.String
            ? value.GetString() : null;
        (int status, string? problem) = path is null
            ? (StatusCodes.Status400BadRequest, incident ? "path must name an incident folder." : "path must name a run folder.")
            : incident ? IncidentFolderProblem(path, ctx.RunsDir) : RunFolderProblem(path, ctx.RunsDir);
        if (problem is not null)
        {
            HostLog.Write($"Not opening {path}: {problem}");
            await WriteJsonAsync(http, status, new { ok = false, error = problem });
            return;
        }
        string folder = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path!));
        try { ctx.OpenFolder(folder); }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            await WriteJsonAsync(http, StatusCodes.Status500InternalServerError, new { ok = false, error = $"Explorer did not open {folder}: {e.Message}" });
            return;
        }
        http.Response.StatusCode = StatusCodes.Status204NoContent;
    }

    /// <summary>
    /// Why <paramref name="path"/> is not a run folder (status and reason), or (0, null) when it is: a full path without
    /// "." or ".." parts, an existing folder (not a file, not a junction or link) directly inside <paramref name="runs"/>.
    /// </summary>
    internal static (int Status, string? Problem) RunFolderProblem(string path, string runs)
    {
        const int Bad = StatusCodes.Status400BadRequest;
        if (!Path.IsPathFullyQualified(path)) return (Bad, "path must be a full path.");
        if (path.Split('\\', '/').Any(part => part is "." or "..")) return (Bad, "path must not contain . or .. parts.");
        string full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        string root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(runs));
        if (!string.Equals(Path.GetDirectoryName(full), root, StringComparison.OrdinalIgnoreCase))
            return (Bad, "path is not a run folder: it must be directly inside the engine's runs folder.");
        if (File.Exists(full)) return (Bad, "path is a file, not a run folder.");
        if (!Directory.Exists(full)) return (StatusCodes.Status404NotFound, $"{full} does not exist.");
        if (new DirectoryInfo(full).Attributes.HasFlag(FileAttributes.ReparsePoint))
            return (Bad, "path is a junction or link, not a run folder.");
        return (0, null);
    }

    /// <summary>
    /// Why <paramref name="path"/> is not an incident folder (status and reason), or (0, null) when it is: a full path
    /// without "." or ".." parts, an existing folder (not a link) directly inside the "incidents" folder of a run folder
    /// (<see cref="RunFolderProblem"/>).
    /// </summary>
    internal static (int Status, string? Problem) IncidentFolderProblem(string path, string runs)
    {
        const int Bad = StatusCodes.Status400BadRequest;
        if (!Path.IsPathFullyQualified(path)) return (Bad, "path must be a full path.");
        if (path.Split('\\', '/').Any(part => part is "." or "..")) return (Bad, "path must not contain . or .. parts.");
        string full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        string? incidents = Path.GetDirectoryName(full);
        if (incidents is null || !string.Equals(Path.GetFileName(incidents), "incidents", StringComparison.OrdinalIgnoreCase))
            return (Bad, "path is not an incident folder: it must be directly inside a run's incidents folder.");
        string? run = Path.GetDirectoryName(incidents);
        (int status, string? problem) = run is null ? (Bad, "path is not inside a run folder.") : RunFolderProblem(run, runs);
        if (problem is not null) return (status, "path is not inside a run folder: " + problem);
        if (File.Exists(full)) return (Bad, "path is a file, not an incident folder.");
        if (!Directory.Exists(full)) return (StatusCodes.Status404NotFound, $"{full} does not exist.");
        if (new DirectoryInfo(full).Attributes.HasFlag(FileAttributes.ReparsePoint))
            return (Bad, "path is a junction or link, not an incident folder.");
        return (0, null);
    }

    /// <summary>
    /// GET /host/events: Server-Sent Events, one "data: {json}" per host event, until the page or the server goes. An
    /// update is sent again to each new listener, so its state is never missed between /host/info and this stream.
    /// </summary>
    private static async Task StreamEventsAsync(HttpContext http, HostContext ctx, CancellationToken stopping)
    {
        http.Response.ContentType = "text/event-stream";
        http.Features.Get<IHttpResponseBodyFeature>()?.DisableBuffering();
        using HostEvents.Subscription subscription = ctx.Events.Subscribe();
        using var end = CancellationTokenSource.CreateLinkedTokenSource(http.RequestAborted, stopping);
        try
        {
            await http.Response.WriteAsync(": connected\n\n", end.Token);
            if (ctx.Updater is not null) ctx.PublishUpdate();
            await http.Response.Body.FlushAsync(end.Token);
            while (await subscription.Reader.WaitToReadAsync(end.Token))
            {
                while (subscription.Reader.TryRead(out string? json))
                    await http.Response.WriteAsync($"data: {json}\n\n", end.Token);
                await http.Response.Body.FlushAsync(end.Token);
            }
        }
        catch (OperationCanceledException) { }
        catch (IOException) { }
    }

    /// <summary>Reads the request body as JSON into HttpContext.Items; on failure answers 400 or 413 and returns false.</summary>
    private static async Task<bool> ReadBodyAsync(HttpContext http)
    {
        if (http.Request.ContentLength > MaxBodyBytes)
        {
            await WriteJsonAsync(http, StatusCodes.Status413PayloadTooLarge, new { error = "The request body is over 1 MiB." });
            return false;
        }
        using var buffer = new MemoryStream();
        byte[] chunk = new byte[16 * 1024];
        int read;
        while ((read = await http.Request.Body.ReadAsync(chunk, http.RequestAborted)) > 0)
        {
            if (buffer.Length + read > MaxBodyBytes)
            {
                await WriteJsonAsync(http, StatusCodes.Status413PayloadTooLarge, new { error = "The request body is over 1 MiB." });
                return false;
            }
            buffer.Write(chunk, 0, read);
        }
        try
        {
            using var document = JsonDocument.Parse(buffer.ToArray());
            http.Items[BodyKey] = document.RootElement.Clone();
            return true;
        }
        catch (JsonException)
        {
            await WriteJsonAsync(http, StatusCodes.Status400BadRequest, new { error = "The request body is not JSON." });
            return false;
        }
    }

    private static readonly object BodyKey = new();

    private static JsonElement Body(HttpContext http) => (JsonElement)http.Items[BodyKey]!;

    private static Task WriteJsonAsync(HttpContext http, int status, object value)
    {
        http.Response.StatusCode = status;
        return http.Response.WriteAsJsonAsync(value, value.GetType(), http.RequestAborted);
    }

    /// <summary>
    /// The guard: the Host header must name this loopback port; a request with an Origin must come from the page's
    /// own origin; nothing from another site (Sec-Fetch-Site); and every request but GET of the page needs the cookie (the
    /// page checks the token link or the cookie itself, and answers without either with no cookie and no page).
    /// </summary>
    private sealed class Guard(string token)
    {
        private const int LoggedRefusals = 50;
        private readonly byte[] expected = Encoding.ASCII.GetBytes(token);
        private int logged;

        /// <summary>Why the request is refused, or null when it may pass.</summary>
        public string? Refusal(HttpContext http)
        {
            HttpRequest request = http.Request;
            string host = request.Host.Host;
            if (request.Host.Port != http.Connection.LocalPort ||
                !(host == "127.0.0.1" || host.Equals("localhost", StringComparison.OrdinalIgnoreCase)))
                return "Wrong Host header: this server answers only http://127.0.0.1:<port> and http://localhost:<port>.";

            string site = request.Headers["Sec-Fetch-Site"].ToString();
            if (site is "cross-site" or "same-site")
                return "Requests from other sites are refused.";

            string origin = request.Headers.Origin.ToString();
            if (origin.Length > 0 && !origin.Equals("http://" + request.Host.Value, StringComparison.OrdinalIgnoreCase))
                return "Cross-origin requests are refused.";

            bool page = HttpMethods.IsGet(request.Method) &&
                (request.Path.Value is "/" || string.Equals(request.Path.Value, "/index.html", StringComparison.OrdinalIgnoreCase));
            if (!page && !HasToken(request.Cookies[CookieName]))
                return "Missing or stale session cookie: reload the page.";
            return null;
        }

        public void Log(HttpContext http, string refusal)
        {
            int count = Interlocked.Increment(ref logged);
            if (count <= LoggedRefusals)
                HostLog.Write($"Refused {http.Request.Method} {http.Request.Path} (Host {http.Request.Host}): {refusal}");
            if (count == LoggedRefusals)
                HostLog.Write("Further refusals are not logged.");
        }

        /// <summary>Whether <paramref name="value"/> (a cookie or the link's ?t=) is this start's token; constant time.</summary>
        public bool HasToken(string? value) =>
            !string.IsNullOrEmpty(value) && CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(value), expected);
    }

    /// <summary>A host lifetime that leaves stopping to the program (no Ctrl+C handling of its own).</summary>
    private sealed class ProgramLifetime : IHostLifetime
    {
        public Task WaitForStartAsync(CancellationToken cancellationToken) => Task.CompletedTask;
        public Task StopAsync(CancellationToken cancellationToken) => Task.CompletedTask;
    }
}
