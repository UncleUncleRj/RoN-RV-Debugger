using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace RoNRVDebugger.Tests;

public sealed class HostApiTests : IDisposable
{
    private readonly TestHost host = new("<!DOCTYPE html>\r\n<html lang=\"en\">\r\n<head>\r\n<title>RoN-RV-Debugger</title>\r\n</head>\r\n<body></body>\r\n</html>\r\n");

    public void Dispose() => host.Dispose();

    [Fact]
    public async Task Info_reports_version_build_mode_engine_and_agent()
    {
        JsonElement info = await host.JsonAsync(HttpMethod.Get, "/host/info");

        Assert.Equal(new[] { "version", "build", "mode", "engine", "setupDone", "agent", "markKey", "severeKey", "askModel", "update" },
            info.EnumerateObject().Select(p => p.Name).ToArray());
        Assert.Equal(MarkKey.Default, info.GetProperty("markKey").GetString());
        Assert.Equal(MarkKey.SevereDefault, info.GetProperty("severeKey").GetString());
        Assert.Equal(SourceTree.ProjectVersion(), info.GetProperty("version").GetString());
        Assert.Equal("dev", info.GetProperty("build").GetString());
        Assert.Equal("browser", info.GetProperty("mode").GetString());
        Assert.Equal("stopped", info.GetProperty("engine").GetProperty("state").GetString());
        Assert.Equal(JsonValueKind.Null, info.GetProperty("engine").GetProperty("error").ValueKind);
        Assert.False(info.GetProperty("setupDone").GetBoolean());
        Assert.False(info.GetProperty("askModel").GetBoolean());
        Assert.Equal(JsonValueKind.Null, info.GetProperty("update").ValueKind);
        JsonElement agent = info.GetProperty("agent");
        Assert.Equal(new[] { "state", "pid", "startedAt", "exitCode", "kind", "mode", "claude" },
            agent.EnumerateObject().Select(p => p.Name).ToArray());
        Assert.Equal("none", agent.GetProperty("state").GetString());
        Assert.Equal("isolated", agent.GetProperty("mode").GetString());
        foreach (string name in new[] { "pid", "startedAt", "exitCode", "kind", "claude" })
            Assert.Equal(JsonValueKind.Null, agent.GetProperty(name).ValueKind);

        // The engine and the agent plug their states into the context.
        host.Context.EngineStatus = () => new EngineState("failed", "engine exited (code 3)");
        host.Context.Settings.UseOwnClaudeSetup = true;
        host.Context.Settings.SetupDone = true;
        info = await host.JsonAsync(HttpMethod.Get, "/host/info");
        Assert.Equal("failed", info.GetProperty("engine").GetProperty("state").GetString());
        Assert.Equal("engine exited (code 3)", info.GetProperty("engine").GetProperty("error").GetString());
        Assert.Equal("own", info.GetProperty("agent").GetProperty("mode").GetString());
        Assert.True(info.GetProperty("setupDone").GetBoolean());

        host.Context.AgentStatus = () => new AgentState("running", 4242, "2026-12-01T10:00:00Z", null, "agent", "isolated",
            new AgentClaude(@"C:\Users\Zoë\.local\bin\claude.exe", "2.1.333"));
        JsonElement running = (await host.JsonAsync(HttpMethod.Get, "/host/info")).GetProperty("agent");
        Assert.Equal(4242, running.GetProperty("pid").GetInt32());
        Assert.Equal(@"C:\Users\Zoë\.local\bin\claude.exe", running.GetProperty("claude").GetProperty("path").GetString());
        Assert.Equal("2.1.333", running.GetProperty("claude").GetProperty("version").GetString());
    }

    [Fact]
    public async Task Index_carries_the_mode_meta()
    {
        using var response = await host.SendAsync(HttpMethod.Get, "/");
        string html = await response.Content.ReadAsStringAsync();

        Assert.Equal("text/html", response.Content.Headers.ContentType?.MediaType);
        Assert.Equal("utf-8", response.Content.Headers.ContentType?.CharSet);
        Assert.Equal("no-store", response.Headers.CacheControl?.ToString());
        Assert.Contains("<head><meta name=\"rvdbg-mode\" content=\"browser\">\r\n<title>", html);
        Assert.StartsWith("<!DOCTYPE html>", html);

        // The file is read on every request, so an edited page shows on reload.
        File.WriteAllText(Path.Combine(host.Repo, "ui", "index.html"), "<html><head><title>Zoë 2</title></head></html>");
        using var again = await host.SendAsync(HttpMethod.Get, "/index.html");
        Assert.Equal("<html><head><meta name=\"rvdbg-mode\" content=\"browser\"><title>Zoë 2</title></head></html>",
            await again.Content.ReadAsStringAsync());
    }

    [Fact]
    public async Task Missing_index_is_404_and_sets_no_cookie()
    {
        File.Delete(Path.Combine(host.Repo, "ui", "index.html"));

        using var response = await host.SendAsync(HttpMethod.Get, "/");

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
        Assert.Contains("index.html", TestJson.Parse(await response.Content.ReadAsStringAsync()).GetProperty("error").GetString());
        Assert.False(response.Headers.Contains("Set-Cookie"));
    }

    [Theory]
    [InlineData("<html><head><meta name=\"rvdbg-mode\" content=\"window\"><title>x</title></head></html>",
        "<html><head><meta name=\"rvdbg-mode\" content=\"browser\"><title>x</title></head></html>")]
    [InlineData("<html><HEAD lang=x><META NAME='rvdbg-mode' content=''/></HEAD></html>",
        "<html><HEAD lang=x><meta name=\"rvdbg-mode\" content=\"browser\"></HEAD></html>")]
    [InlineData("<head><meta content=\"window\" name=rvdbg-mode></head>",
        "<head><meta name=\"rvdbg-mode\" content=\"browser\"></head>")]
    [InlineData("<!doctype html><html><head></head></html>",
        "<!doctype html><html><head><meta name=\"rvdbg-mode\" content=\"browser\"></head></html>")]
    [InlineData("<!doctype html><html lang=\"en\"><header></header><body></body></html>",
        "<!doctype html><html lang=\"en\"><meta name=\"rvdbg-mode\" content=\"browser\"><header></header><body></body></html>")]
    [InlineData("<!doctype html><p>hi</p>", "<!doctype html><meta name=\"rvdbg-mode\" content=\"browser\"><p>hi</p>")]
    [InlineData("<meta name=\"rvdbg-mode-old\" content=\"x\"><p>hi</p>",
        "<meta name=\"rvdbg-mode\" content=\"browser\"><meta name=\"rvdbg-mode-old\" content=\"x\"><p>hi</p>")]
    [InlineData("", "<meta name=\"rvdbg-mode\" content=\"browser\">")]
    public void Mode_meta_is_replaced_or_inserted(string html, string expected)
    {
        Assert.Equal(expected, HostServer.InjectMode(html, "browser"));
    }

    [Fact]
    public async Task Settings_get_and_put()
    {
        JsonElement settings = await host.JsonAsync(HttpMethod.Get, "/host/settings");
        Assert.Equal(new[] { "schema", "gameDir", "workspaceDir", "claudePath", "setupDone", "startAgentWithGame",
            "agentModel", "agentTools", "useOwnClaudeSetup", "autoPlay" }, settings.EnumerateObject().Select(p => p.Name).ToArray());

        JsonElement updated = await host.JsonAsync(HttpMethod.Put, "/host/settings",
            """{"agentModel":"sonnet","autoPlay":false,"gameDir":"D:\\Spiele\\Rise of Nations"}""");
        Assert.Equal("sonnet", updated.GetProperty("agentModel").GetString());
        Assert.False(updated.GetProperty("autoPlay").GetBoolean());
        Assert.Equal(@"D:\Spiele\Rise of Nations", updated.GetProperty("gameDir").GetString());

        AppSettings onDisk = AppSettings.Load(host.Home);
        Assert.Equal("sonnet", onDisk.AgentModel);
        Assert.Equal(@"D:\Spiele\Rise of Nations", onDisk.GameDir);

        using var refused = await host.SendAsync(HttpMethod.Put, "/host/settings", """{"agentModel":"gpt-9"}""");
        Assert.Equal(HttpStatusCode.BadRequest, refused.StatusCode);
        Assert.Contains("agentModel", TestJson.Parse(await refused.Content.ReadAsStringAsync()).GetProperty("error").GetString());
        using var stranger = await host.SendAsync(HttpMethod.Put, "/host/settings", """{"claudePath":"C:\\Users\\Public\\x.exe"}""");
        Assert.Equal(HttpStatusCode.BadRequest, stranger.StatusCode);
        Assert.Contains("claude.exe or claude.cmd", TestJson.Parse(await stranger.Content.ReadAsStringAsync()).GetProperty("error").GetString());
        Assert.Null(AppSettings.Load(host.Home).ClaudePath);
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Put, "/host/settings", "{not json"));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Put, "/host/settings", ""));
        Assert.Equal("sonnet", AppSettings.Load(host.Home).AgentModel);
    }

    [Fact]
    public async Task Prefs_put_and_get()
    {
        JsonElement empty = await host.JsonAsync(HttpMethod.Get, "/host/prefs");
        Assert.Equal(JsonValueKind.Object, empty.ValueKind);
        Assert.Empty(empty.EnumerateObject());

        const string prefs = """{"pane":{"width":420,"open":false},"muted":true}""";
        JsonElement stored = await host.JsonAsync(HttpMethod.Put, "/host/prefs", prefs);
        Assert.True(JsonNode.DeepEquals(JsonNode.Parse(prefs), JsonNode.Parse(stored.GetRawText())));
        JsonElement again = await host.JsonAsync(HttpMethod.Get, "/host/prefs");
        Assert.True(JsonNode.DeepEquals(JsonNode.Parse(prefs), JsonNode.Parse(again.GetRawText())));
        Assert.True(AppSettings.Load(host.Home).Prefs.GetProperty("muted").GetBoolean());

        string big = $$"""{"blob":"{{new string('x', 70 * 1024)}}"}""";
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Put, "/host/prefs", big));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Put, "/host/prefs", "[1,2,3]"));
        string huge = $$"""{"blob":"{{new string('x', 2 * 1024 * 1024)}}"}""";
        Assert.Equal(HttpStatusCode.RequestEntityTooLarge, await host.StatusAsync(HttpMethod.Put, "/host/prefs", huge));
        Assert.True(AppSettings.Load(host.Home).Prefs.GetProperty("muted").GetBoolean());
    }

    [Fact]
    public async Task Events_stream_delivers_published_events()
    {
        using var response = await host.SendAsync(HttpMethod.Get, "/host/events", completion: HttpCompletionOption.ResponseHeadersRead);
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal("text/event-stream", response.Content.Headers.ContentType?.MediaType);

        using var reader = new StreamReader(await response.Content.ReadAsStreamAsync());
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        string? first = await reader.ReadLineAsync(timeout.Token);
        Assert.StartsWith(":", first);

        host.Context.Events.Publish(new { type = "notice", message = "Zoë says hi" });
        string? line;
        do line = await reader.ReadLineAsync(timeout.Token);
        while (line == "");

        Assert.NotNull(line);
        Assert.StartsWith("data: ", line);
        JsonElement evt = TestJson.Parse(line["data: ".Length..]);
        Assert.Equal("notice", evt.GetProperty("type").GetString());
        Assert.Equal("Zoë says hi", evt.GetProperty("message").GetString());
    }

    [Fact]
    public async Task Model_question_is_asked_until_answered()
    {
        host.Context.AskModel = true; // opened by hand
        Assert.True((await host.JsonAsync(HttpMethod.Get, "/host/info")).GetProperty("askModel").GetBoolean());

        Assert.True((await host.JsonAsync(HttpMethod.Post, "/host/model-asked", "{}")).GetProperty("ok").GetBoolean());

        Assert.False((await host.JsonAsync(HttpMethod.Get, "/host/info")).GetProperty("askModel").GetBoolean());
    }

    [Fact]
    public async Task Update_shows_in_info_and_opens_only_the_release_page()
    {
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"update"}"""));

        string page = UpdateCheck.ReleasesUrl + "tag/v1.0.1";
        host.Context.Update = new UpdateInfo("1.0.1", page);
        JsonElement update = (await host.JsonAsync(HttpMethod.Get, "/host/info")).GetProperty("update");
        Assert.Equal("1.0.1", update.GetProperty("version").GetString());
        Assert.Equal(page, update.GetProperty("url").GetString());
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"update"}"""));
        Assert.Equal(page, Assert.Single(host.Opened));

        host.Context.Update = new UpdateInfo("1.0.2", "https://example.com/not-ours");
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"update"}"""));
        Assert.Single(host.Opened);
    }

    [Fact]
    public async Task Apply_takes_a_token_and_an_update_the_program_can_install()
    {
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/update/apply"));
        var window = new FakeUpdateWindow();
        var release = new FakeRelease { SendOnly = 1000, Then = "stall" };
        var update = new UpdateInfo("1.4.0", UpdateCheck.ReleasesUrl + "tag/v1.4.0", release.Asset);
        host.Context.Update = update;
        host.Context.UpdateWindow = window;
        host.Context.Updater = new AppUpdater(update, new AppDownloader(new HttpClient(release), host.Dir.PathOf("app-update")),
            host.Dir.PathOf("RoN-Debugger.exe"), () => host.Context.UpdateWindow, host.Context.PublishUpdateView);
        host.Context.Updater.Start();

        JsonElement info = (await host.JsonAsync(HttpMethod.Get, "/host/info")).GetProperty("update");
        Assert.Equal(new[] { "version", "url", "state", "progress", "error" }, info.EnumerateObject().Select(p => p.Name).ToArray());
        Assert.Equal("downloading", info.GetProperty("state").GetString());

        // A page that starts listening late still learns where the update stands.
        using (var events = await host.SendAsync(HttpMethod.Get, "/host/events", completion: HttpCompletionOption.ResponseHeadersRead))
        using (var reader = new StreamReader(await events.Content.ReadAsStreamAsync()))
        {
            string? line;
            while ((line = await reader.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(5))) is not null &&
                !line.StartsWith("data:", StringComparison.Ordinal)) { }
            Assert.Contains("\"type\":\"update\"", line);
        }

        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/host/update/apply", cookie: false));
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Get, "/host/update/apply"));
        Assert.Equal("downloading", host.Context.Updater.State);
        Assert.True((await host.JsonAsync(HttpMethod.Post, "/host/update/apply", "{}")).GetProperty("ok").GetBoolean());
        Assert.Equal("waiting", host.Context.Updater.State);
        await host.Context.Updater.FinishAsync();
    }

    [Fact]
    public async Task The_pages_first_call_is_told_once()
    {
        int reached = 0;
        host.Context.PageReached = () => Interlocked.Increment(ref reached);

        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Get, "/host/info", cookie: false));
        await host.StatusAsync(HttpMethod.Get, "/");
        await host.JsonAsync(HttpMethod.Get, "/host/settings");
        Assert.Equal(0, reached);
        await host.JsonAsync(HttpMethod.Get, "/host/info");
        await host.JsonAsync(HttpMethod.Get, "/host/info");
        Assert.Equal(1, reached);
    }

    [Fact]
    public async Task Open_uses_the_folder_for_each_kind()
    {
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"logs"}"""));
        Assert.Equal(Path.Combine(host.Home, "logs"), Assert.Single(host.Opened));
        Assert.True(Directory.Exists(Path.Combine(host.Home, "logs")));

        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"shots"}"""));
        Assert.Equal(host.Context.ShotsDir, host.Opened[^1]);
        Assert.True(Directory.Exists(host.Context.ShotsDir));

        string workspace = host.Dir.PathOf("work space Zoë");
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"workspace"}"""));
        host.Context.Settings.WorkspaceDir = workspace;
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"workspace"}"""));
        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"notices"}"""));
        Directory.CreateDirectory(Path.Combine(workspace, "reports"));
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"workspace"}"""));
        Assert.Equal(workspace, host.Opened[^1]);
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"reports"}"""));
        Assert.Equal(Path.Combine(workspace, "reports"), host.Opened[^1]);
        Directory.CreateDirectory(Path.Combine(host.Repo, "notices"));
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"notices"}"""));
        Assert.Equal(Path.Combine(host.Repo, "notices"), host.Opened[^1]);

        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"C:\\Windows"}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":5}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/open", "{}"));
        Assert.Equal(5, host.Opened.Count);
    }

    [Fact]
    public async Task Open_run_opens_only_a_run_folder_of_the_engine()
    {
        string runs = Path.Combine(host.Home, "state", "runs");
        Assert.Equal(runs, host.Context.RunsDir);
        string run = Directory.CreateDirectory(Path.Combine(runs, "2026-12-07-001 Zoë")).FullName;
        Directory.CreateDirectory(Path.Combine(run, "shots"));
        File.WriteAllText(Path.Combine(runs, "run.txt"), "x");
        string outside = host.Dir.Folder("elsewhere");

        static string Body(string path) => JsonSerializer.Serialize(new { what = "run", path });

        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", Body(run)));
        Assert.Equal(run, Assert.Single(host.Opened));
        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", Body(run + "\\")));
        Assert.Equal(run, host.Opened[^1]);

        // A junction inside runs that leads elsewhere.
        string junction = Path.Combine(runs, "2026-12-07-002");
        using (var mklink = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe",
            ["/c", "mklink", "/J", junction, outside]) { CreateNoWindow = true, RedirectStandardOutput = true }))
            mklink!.WaitForExit();
        Assert.True(Directory.Exists(junction));

        string[] refused =
        [
            outside,                                            // not under runs
            runs,                                               // runs itself
            Path.Combine(run, "shots"),                         // not a direct child
            Path.Combine(runs, "run.txt"),                      // a file
            Path.Combine(runs, "2026-12-07-404"),               // missing
            Path.Combine(runs, "x", "..", Path.GetFileName(run)), // a ..-path, even one that lands inside
            Path.Combine(runs, "..", "runs", Path.GetFileName(run)),
            Path.Combine(runs, "..", "..", "elsewhere"),
            "runs\\" + Path.GetFileName(run),                   // not a full path
            junction,                                           // a junction game
        ];
        foreach (string path in refused)
        {
            using var response = await host.SendAsync(HttpMethod.Post, "/host/open", Body(path));
            Assert.True(response.StatusCode is HttpStatusCode.BadRequest or HttpStatusCode.NotFound, $"{path}: {response.StatusCode}");
            JsonElement error = TestJson.Parse(await response.Content.ReadAsStringAsync());
            Assert.False(error.GetProperty("ok").GetBoolean());
            Assert.False(string.IsNullOrEmpty(error.GetProperty("error").GetString()), path);
        }
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"run"}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/open", """{"what":"run","path":7}"""));
        Assert.Equal(2, host.Opened.Count);
        Directory.Delete(junction); // the junction only, not what it leads to
        Assert.True(Directory.Exists(outside));
    }

    [Fact]
    public async Task Static_files_are_served_without_caching()
    {
        using var script = await host.SendAsync(HttpMethod.Get, "/app.js");
        Assert.Equal(HttpStatusCode.OK, script.StatusCode);
        Assert.Equal("text/javascript", script.Content.Headers.ContentType?.MediaType);
        Assert.Equal("no-store", script.Headers.CacheControl?.ToString());
        Assert.Equal("export const ready = 1;\n", await script.Content.ReadAsStringAsync());

        File.WriteAllText(Path.Combine(host.Repo, "ui", "module.mjs"), "export default 2;\n");
        using var module = await host.SendAsync(HttpMethod.Get, "/module.mjs");
        Assert.Equal("text/javascript", module.Content.Headers.ContentType?.MediaType);

        Assert.Equal(HttpStatusCode.NotFound, await host.StatusAsync(HttpMethod.Get, "/missing.js"));
    }

    [Fact]
    public async Task Foreground_lets_any_process_take_the_foreground()
    {
        int calls = 0;
        bool grant = true;
        host.Context.AllowForeground = () => { calls++; return grant; };

        JsonElement granted = await host.JsonAsync(HttpMethod.Post, "/host/foreground", "{}");
        Assert.Equal("""{"ok":true}""", granted.GetRawText());
        Assert.Equal(1, calls);

        grant = false;
        JsonElement refused = await host.JsonAsync(HttpMethod.Post, "/host/foreground");
        Assert.False(refused.GetProperty("ok").GetBoolean());
        Assert.False(string.IsNullOrEmpty(refused.GetProperty("error").GetString()));
        Assert.Equal(2, calls);

        // Behind the guard like every host route.
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/host/foreground", "{}", cookie: false));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/host/foreground", "{}",
            edit: r => r.Headers.Add("Origin", "http://evil.example")));
        Assert.Equal(2, calls);
    }

    [Fact]
    public async Task Open_incident_opens_only_an_incident_folder_of_a_run()
    {
        // The debug status's Open folder: a severe problem's folder, <runs>\<run>\incidents\<NN-mm.ss-kind>.
        string runs = Path.Combine(host.Home, "state", "runs");
        string run = Directory.CreateDirectory(Path.Combine(runs, "2026-12-08-001 Zoë")).FullName;
        string incident = Directory.CreateDirectory(Path.Combine(run, "incidents", "01-03.07-error")).FullName;
        Directory.CreateDirectory(Path.Combine(run, "shots", "x"));
        static string Body(string path) => JsonSerializer.Serialize(new { what = "incident", path });

        Assert.Equal(HttpStatusCode.NoContent, await host.StatusAsync(HttpMethod.Post, "/host/open", Body(incident)));
        Assert.Equal(incident, Assert.Single(host.Opened));
        string[] refused =
        [
            run,                                                  // the run itself (what: run opens that)
            Path.Combine(run, "incidents"),                       // the incidents folder
            Path.Combine(run, "shots", "x"),                      // not under incidents
            Path.Combine(run, "incidents", "02-04.00-freeze"),    // missing
            Path.Combine(run, "incidents", "..", "shots"),        // a ..-path
            Path.Combine(host.Dir.Folder("elsewhere"), "incidents", "01-00.00-mark"),
        ];
        foreach (string path in refused)
        {
            using var response = await host.SendAsync(HttpMethod.Post, "/host/open", Body(path));
            Assert.True(response.StatusCode is HttpStatusCode.BadRequest or HttpStatusCode.NotFound, $"{path}: {response.StatusCode}");
        }
        Assert.Single(host.Opened);
    }

    [Fact]
    public async Task Markkey_registers_on_the_window_and_lets_go()
    {
        var keys = new FakeHotKeys();
        host.Context.HotKeys = keys;

        JsonElement on = await host.JsonAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":"ctrl+shift+f9","sound":true}""");
        Assert.Equal(new[] { "ok", "key", "severeKey" }, on.EnumerateObject().Select(p => p.Name).ToArray());
        Assert.True(on.GetProperty("ok").GetBoolean());
        Assert.Equal("Ctrl+Shift+F9", on.GetProperty("key").GetString());
        Assert.Equal(MarkKey.SevereDefault, on.GetProperty("severeKey").GetString());
        Assert.Equal((2u | 4u | 0x4000u, 0x78u), Assert.Single(keys.Registered));
        Assert.Equal(2, keys.All.Count); // the severe mark key beside it
        Assert.True(host.Context.MarkKey.On);
        Assert.True(host.Context.MarkKey.Sound);

        JsonElement off = await host.JsonAsync(HttpMethod.Post, "/host/markkey", """{"on":false,"sound":false}""");
        Assert.True(off.GetProperty("ok").GetBoolean());
        Assert.Equal("Ctrl+Shift+F9", off.GetProperty("key").GetString());
        Assert.Equal(1, keys.Unregistered);
        Assert.False(host.Context.MarkKey.On);

        // The key is optional (the last one, at first the default); Windows refusing is ok: false with its reason.
        keys.Refusal = "Hot key is already registered.";
        JsonElement refused = await host.JsonAsync(HttpMethod.Post, "/host/markkey", """{"on":true}""");
        Assert.False(refused.GetProperty("ok").GetBoolean());
        Assert.Equal(MarkKey.Default, refused.GetProperty("key").GetString());
        Assert.Contains("already registered", refused.GetProperty("error").GetString());

        // No window (--browser): ok: false.
        host.Context.HotKeys = null;
        JsonElement windowless = await host.JsonAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":"Alt+F10"}""");
        Assert.False(windowless.GetProperty("ok").GetBoolean());
        Assert.Contains("window", windowless.GetProperty("error").GetString());
        Assert.Contains("window", windowless.GetProperty("severeError").GetString());

        // The severe mark key: its own chord; the same chord as the mark key is a 400.
        host.Context.HotKeys = keys = new FakeHotKeys();
        JsonElement severe = await host.JsonAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":"Ctrl+Shift+F9","severeKey":"ctrl+alt+f12"}""");
        Assert.Equal("Ctrl+Alt+F12", severe.GetProperty("severeKey").GetString());
        Assert.Contains((MarkKeyService.SevereHotKeyId, 2u | 1u | 0x4000u, 0x7Bu), keys.All);
        using var same = await host.SendAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":"Alt+F7","severeKey":"alt+f7"}""");
        Assert.Equal(HttpStatusCode.BadRequest, same.StatusCode);
        Assert.Contains("mark key too", TestJson.Parse(await same.Content.ReadAsStringAsync()).GetProperty("error").GetString());
    }

    [Fact]
    public async Task Markkey_refuses_bad_requests()
    {
        var keys = new FakeHotKeys();
        host.Context.HotKeys = keys;

        using var badKey = await host.SendAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":"Ctrl+Banana"}""");
        Assert.Equal(HttpStatusCode.BadRequest, badKey.StatusCode);
        JsonElement error = TestJson.Parse(await badKey.Content.ReadAsStringAsync());
        Assert.False(error.GetProperty("ok").GetBoolean());
        Assert.Contains("Banana", error.GetProperty("error").GetString());

        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"key":"F9"}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"on":"yes"}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"key":7}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"severeKey":false}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"on":true,"sound":1}"""));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", "[true]"));
        Assert.Equal(HttpStatusCode.BadRequest, await host.StatusAsync(HttpMethod.Post, "/host/markkey", "{nope"));
        Assert.Equal(HttpStatusCode.Forbidden, await host.StatusAsync(HttpMethod.Post, "/host/markkey", """{"on":true}""", cookie: false));
        Assert.Empty(keys.Registered);
    }

    [Fact]
    public async Task Unknown_host_route_is_404_json()
    {
        using var response = await host.SendAsync(HttpMethod.Get, "/host/nothing-here");

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
        Assert.Equal("application/json", response.Content.Headers.ContentType?.MediaType);
        Assert.False(string.IsNullOrEmpty(TestJson.Parse(await response.Content.ReadAsStringAsync()).GetProperty("error").GetString()));
    }
}
