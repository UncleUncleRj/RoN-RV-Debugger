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

public sealed class SetupEndpointsTests
{
    /// <summary>The sequence tests\ui\fake_backend.py serves the page in its first-run scenario, against the real routes.</summary>
    [Fact]
    public async Task Replays_the_first_run_sequence()
    {
        using var host = new SetupHost();
        SetupRig rig = host.Rig;
        string game = rig.Game();
        rig.Configure(new { default_game = game });
        await using EngineHost engine = EngineHost.Owned(rig.Context, null, () => FakeEngine.Info(rig.Dir));
        using HostEvents.Subscription events = rig.Context.Events.Subscribe();

        // The page loads the state; the first look at the game runs by itself.
        (HttpStatusCode status, JsonElement setup) = await host.CallAsync(HttpMethod.Get, "/host/setup");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(JsonValueKind.Null, setup.GetProperty("game").ValueKind);
        Assert.Equal("idle", setup.GetProperty("warm").GetProperty("state").GetString());
        Assert.Equal("missing", setup.GetProperty("workspace").GetProperty("state").GetString());
        Assert.False(setup.GetProperty("done").GetBoolean());

        (status, JsonElement c5) = await host.CallAsync(HttpMethod.Post, "/host/setup/game", """{"dir":null}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.True(c5.GetProperty("ok").GetBoolean());
        Assert.Equal(game, c5.GetProperty("game_dir").GetString());
        Assert.Equal("steam-default", c5.GetProperty("found_by").GetString());

        // Build the caches: 202, then setup events up to done.
        (status, JsonElement accepted) = await host.CallAsync(HttpMethod.Post, "/host/setup/warm", "{}");
        Assert.Equal(HttpStatusCode.Accepted, status);
        Assert.True(accepted.GetProperty("ok").GetBoolean());
        List<JsonElement> seen = await Frames.ReadUntilAsync(events.Reader,
            e => SetupServiceTests.IsSetupWith("warm")(e) && e.GetProperty("warm").GetProperty("state").GetString() == "done",
            TimeSpan.FromSeconds(30));
        Assert.Contains(seen, e => SetupServiceTests.IsSetupWith("warm")(e) && e.GetProperty("warm").GetProperty("step").GetString() == "types");
        Assert.Contains(seen, e => SetupServiceTests.IsSetupWith("game")(e));

        (status, JsonElement claude) = await host.CallAsync(HttpMethod.Post, "/host/setup/claude", """{"action":"detect"}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(SetupRig.FoundClaude.Path, claude.GetProperty("path").GetString());

        (status, JsonElement ws) = await host.CallAsync(HttpMethod.Post, "/host/setup/workspace", """{"dir":null}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(rig.Context.DefaultWorkspaceDir, ws.GetProperty("dir").GetString());
        Assert.Equal("ok", ws.GetProperty("state").GetString());

        (status, JsonElement finished) = await host.CallAsync(HttpMethod.Post, "/host/setup/finish", "{}");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal("""{"ok":true}""", finished.GetRawText());
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(20));

        (_, JsonElement info) = await host.CallAsync(HttpMethod.Get, "/host/info");
        Assert.True(info.GetProperty("setupDone").GetBoolean());
        Assert.Equal("running", info.GetProperty("engine").GetProperty("state").GetString());
        (_, setup) = await host.CallAsync(HttpMethod.Get, "/host/setup");
        Assert.True(setup.GetProperty("done").GetBoolean());
        Assert.Equal("done", setup.GetProperty("warm").GetProperty("state").GetString());
        Assert.Equal("ok", setup.GetProperty("workspace").GetProperty("state").GetString());
        (_, JsonElement settings) = await host.CallAsync(HttpMethod.Get, "/host/settings");
        Assert.Equal(game, settings.GetProperty("gameDir").GetString());
        Assert.Equal(rig.Context.DefaultWorkspaceDir, settings.GetProperty("workspaceDir").GetString());

        await engine.StopAsync();
    }

    [Fact]
    public async Task Install_answers_202_and_the_claude_event_follows()
    {
        using var host = new SetupHost();
        host.Rig.Claude = null;
        (HttpStatusCode status, JsonElement none) = await host.CallAsync(HttpMethod.Post, "/host/setup/claude", """{"action":"detect"}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(JsonValueKind.Null, none.ValueKind);
        using HostEvents.Subscription events = host.Rig.Context.Events.Subscribe();
        host.Rig.Claude = SetupRig.FoundClaude;

        (status, _) = await host.CallAsync(HttpMethod.Post, "/host/setup/claude", """{"action":"install"}""");
        Assert.Equal(HttpStatusCode.Accepted, status);

        JsonElement evt = (await Frames.ReadUntilAsync(events.Reader, SetupServiceTests.IsSetupWith("claude"), TimeSpan.FromSeconds(20))).Last();
        Assert.Equal(SetupRig.FoundClaude.Path, evt.GetProperty("claude").GetProperty("path").GetString());
        Assert.Equal("installer", host.Server.Terminal.State().Kind);
    }

    [Theory]
    [InlineData("/host/setup/game", """{"dir":"relative\\folder"}""")]
    [InlineData("/host/setup/game", """{"dir":5}""")]
    [InlineData("/host/setup/workspace", """{"dir":"D:"}""")]
    [InlineData("/host/setup/claude", """{"action":"uninstall"}""")]
    [InlineData("/host/setup/claude", "[1,2]")]
    [InlineData("/host/pick-folder", """{"title":7}""")]
    [InlineData("/host/setup/game", "not json")]
    public async Task Bad_bodies_get_400(string path, string body)
    {
        using var host = new SetupHost();
        (HttpStatusCode status, JsonElement reply) = await host.CallAsync(HttpMethod.Post, path, body);
        Assert.Equal(HttpStatusCode.BadRequest, status);
        Assert.False(string.IsNullOrEmpty(reply.GetProperty("error").GetString()));
    }

    [Fact]
    public async Task Warm_before_the_game_check_is_409()
    {
        using var host = new SetupHost();
        (HttpStatusCode status, JsonElement reply) = await host.CallAsync(HttpMethod.Post, "/host/setup/warm", "{}");
        Assert.Equal(HttpStatusCode.Conflict, status);
        Assert.Contains("game", reply.GetProperty("error").GetString());
    }

    [Fact]
    public async Task Setup_routes_need_the_cookie()
    {
        using var host = new SetupHost();
        foreach ((HttpMethod method, string path) in new[]
        {
            (HttpMethod.Get, "/host/setup"), (HttpMethod.Post, "/host/setup/game"), (HttpMethod.Post, "/host/setup/finish"),
            (HttpMethod.Post, "/host/pick-folder")
        })
        {
            using HttpResponseMessage response = await host.SendAsync(method, path, method == HttpMethod.Post ? "{}" : null, cookie: false);
            Assert.Equal(HttpStatusCode.Forbidden, response.StatusCode);
        }
    }

    [Fact]
    public async Task Pick_folder_without_a_window_is_409()
    {
        using var host = new SetupHost();
        (HttpStatusCode status, JsonElement reply) = await host.CallAsync(HttpMethod.Post, "/host/pick-folder", """{"title":"Game folder","start":null}""");
        Assert.Equal(HttpStatusCode.Conflict, status);
        Assert.Equal("""{"error":"no window"}""", reply.GetRawText());
    }

    [Fact]
    public async Task Pick_folder_returns_the_choice_or_null()
    {
        using var host = new SetupHost();
        var asked = new List<(string Title, string? Start)>();
        string? answer = @"D:\Spiele\Rise of Nations Zoë";
        host.Rig.Context.PickFolder = (title, start) =>
        {
            lock (asked) asked.Add((title, start));
            return Task.FromResult<string?>(answer);
        };
        string start = host.Rig.Dir.Root;

        (HttpStatusCode status, JsonElement reply) = await host.CallAsync(HttpMethod.Post, "/host/pick-folder",
            JsonSerializer.Serialize(new { title = "The game folder", start }));
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(answer, reply.GetProperty("path").GetString());
        Assert.Equal(("The game folder", (string?)start), asked[^1]);

        answer = null; // cancelled
        (status, reply) = await host.CallAsync(HttpMethod.Post, "/host/pick-folder", """{"title":"x","start":"not\\full"}""");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal("""{"path":null}""", reply.GetRawText());
        Assert.Null(asked[^1].Start); // a start that is no full folder path is left out

        (status, _) = await host.CallAsync(HttpMethod.Post, "/host/pick-folder", "");
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.False(string.IsNullOrEmpty(asked[^1].Title)); // a title of its own
    }

    /// <summary>The native dialog is set up as a folder picker that opens at the start folder (not shown: no one clicks).</summary>
    [Fact]
    public void Folder_dialog_picks_folders_and_opens_at_the_start()
    {
        using var dir = new TempDir();
        string start = dir.Folder("Spiele Zoë");
        (bool PicksFolders, string? Folder) seen = default;
        Exception? failure = null;
        var sta = new Thread(() =>
        {
            try { seen = FolderPicker.Inspect("The game folder", start); }
            catch (Exception e) { failure = e; }
        });
        sta.SetApartmentState(ApartmentState.STA);
        sta.Start();
        Assert.True(sta.Join(TimeSpan.FromSeconds(20)), "the dialog setup did not finish");
        Assert.Null(failure);
        Assert.True(seen.PicksFolders);
        Assert.Equal(start, seen.Folder);
    }

    [Fact]
    public async Task Pick_folder_once_at_a_time()
    {
        using var host = new SetupHost();
        var open = new TaskCompletionSource<string?>(TaskCreationOptions.RunContinuationsAsynchronously);
        host.Rig.Context.PickFolder = (_, _) => open.Task;

        Task<(HttpStatusCode, JsonElement)> first = host.CallAsync(HttpMethod.Post, "/host/pick-folder", "{}");
        await Task.Delay(300);
        (HttpStatusCode status, _) = await host.CallAsync(HttpMethod.Post, "/host/pick-folder", "{}");
        Assert.Equal(HttpStatusCode.Conflict, status);

        open.SetResult(@"C:\Games");
        (status, JsonElement reply) = await first;
        Assert.Equal(HttpStatusCode.OK, status);
        Assert.Equal(@"C:\Games", reply.GetProperty("path").GetString());
    }
}
