using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace RoNRVDebugger.Tests;

/// <summary>The window's side of the mark keys, recorded: what was registered under which id, and what Windows answers.</summary>
internal sealed class FakeHotKeys : IHotKeys
{
    public List<(int Id, uint Mods, uint Vk)> All { get; } = [];
    public List<int> UnregisteredIds { get; } = [];

    /// <summary>The mark key's registrations (id "RP").</summary>
    public List<(uint Mods, uint Vk)> Registered => All.Where(r => r.Id == MarkKeyService.HotKeyId).Select(r => (r.Mods, r.Vk)).ToList();

    /// <summary>How often the mark key was let go.</summary>
    public int Unregistered => UnregisteredIds.Count(id => id == MarkKeyService.HotKeyId);

    /// <summary>What the next registrations answer (null = Windows took the chord).</summary>
    public string? Refusal { get; set; }

    /// <summary>Only these ids are refused (null: <see cref="Refusal"/> applies to every id).</summary>
    public HashSet<int>? RefuseOnly { get; set; }

    public Task<string?> RegisterAsync(int id, uint mods, uint vk)
    {
        All.Add((id, mods, vk));
        return Task.FromResult(RefuseOnly is null || RefuseOnly.Contains(id) ? Refusal : null);
    }

    public Task UnregisterAsync(int id)
    {
        UnregisteredIds.Add(id);
        return Task.CompletedTask;
    }
}

/// <summary>An engine stand-in on a loopback port that records each request line and answers with <see cref="Reply"/>.</summary>
internal sealed class RecordingEngine : IDisposable
{
    private readonly TcpListener listener = new(IPAddress.Loopback, 0);
    private readonly Task serving;

    public RecordingEngine(string reply = """{"ok": true, "data": {"shot": "x.png"}}""")
    {
        Reply = reply;
        listener.Start();
        serving = Task.Run(ServeAsync);
    }

    public string Reply { get; set; }
    public List<JsonElement> Requests { get; } = [];
    public EngineClient Client => new(() => new EnginePortFile(((IPEndPoint)listener.LocalEndpoint).Port, 0, 1, "t", "secret"));

    private async Task ServeAsync()
    {
        while (true)
        {
            TcpClient client;
            try { client = await listener.AcceptTcpClientAsync(); }
            catch (Exception e) when (e is SocketException or ObjectDisposedException) { return; }
            using (client)
            {
                var reader = new StreamReader(client.GetStream(), Encoding.UTF8);
                string? line = await reader.ReadLineAsync();
                if (line is null) continue;
                lock (Requests) Requests.Add(TestJson.Parse(line));
                byte[] answer = Encoding.UTF8.GetBytes(Reply + "\n");
                await client.GetStream().WriteAsync(answer);
            }
        }
    }

    public void Dispose()
    {
        listener.Stop();
        serving.Wait(TimeSpan.FromSeconds(5));
    }
}

public sealed class MarkKeyTests
{
    private const uint Ctrl = 2, Alt = 1, Shift = 4, Win = 8, NoRepeat = 0x4000;

    [Theory]
    [InlineData("Ctrl+Shift+F9", Ctrl | Shift, 0x78u, "Ctrl+Shift+F9")]
    [InlineData(" shift + control + f9 ", Ctrl | Shift, 0x78u, "Ctrl+Shift+F9")]
    [InlineData("Alt+PageDown", Alt, 0x22u, "Alt+PageDown")]
    [InlineData("Win+Pause", Win, 0x13u, "Win+Pause")]
    [InlineData("Ctrl+Alt+A", Ctrl | Alt, 0x41u, "Ctrl+Alt+A")]
    [InlineData("Ctrl+0", Ctrl, 0x30u, "Ctrl+0")]
    [InlineData("Win+Shift+Z", Shift | Win, 0x5Au, "Shift+Win+Z")]
    [InlineData("F24", 0u, 0x87u, "F24")]
    [InlineData("F12", 0u, 0x7Bu, "F12")]
    [InlineData("ScrollLock", 0u, 0x91u, "ScrollLock")]
    [InlineData("Ctrl+Insert", Ctrl, 0x2Du, "Ctrl+Insert")]
    [InlineData("Shift+Home", Shift, 0x24u, "Shift+Home")]
    [InlineData("Alt+End", Alt, 0x23u, "Alt+End")]
    [InlineData("Ctrl+PageUp", Ctrl, 0x21u, "Ctrl+PageUp")]
    public void Parse_and_format_round_trip(string text, uint mods, uint vk, string formatted)
    {
        Assert.Equal((mods, vk), MarkKey.Parse(text));
        Assert.Equal(formatted, MarkKey.Format(mods, vk));
        Assert.Equal((mods, vk), MarkKey.Parse(formatted));
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("Ctrl+")]
    [InlineData("Ctrl+Shift")]
    [InlineData("Ctrl+F25")]
    [InlineData("Ctrl+F0")]
    [InlineData("Ctrl+Ctrl+F9")]
    [InlineData("Hyper+F9")]
    [InlineData("F9+Ctrl")]
    [InlineData("Ctrl+F9+F10")]
    [InlineData("Ctrl+Tab")]
    [InlineData("A")]       // a bare letter or digit would take it from every program's typing
    [InlineData("Shift+7")]
    public void Bad_text_throws(string text)
    {
        Assert.Throws<ArgumentException>(() => MarkKey.Parse(text));
    }

    [Fact]
    public void Null_text_throws() => Assert.Throws<ArgumentException>(() => MarkKey.Parse(null!));

    [Fact]
    public void Format_refuses_unknown_keys() => Assert.Throws<ArgumentException>(() => MarkKey.Format(Ctrl, 0x09));

    [Fact]
    public void Default_is_not_F12_and_the_game_does_not_bind_it()
    {
        (uint mods, uint vk) = MarkKey.Parse(MarkKey.Default);
        Assert.Equal(MarkKey.Default, MarkKey.Format(mods, vk));
        Assert.NotEqual(0x7Bu, vk); // F12 is Steam's screenshot key
        Assert.NotEqual(0u, mods);

        // devtools\rondbg\ronkeys.md lists the game's hotkeys one per line: "- Ctrl+Alt+F9 | SYSTEM_RELOAD_XML_WINDOW".
        string table = File.ReadAllText(Path.Combine(SourceTree.Root, "devtools", "rondbg", "ronkeys.md"));
        Assert.Contains("- Ctrl+Alt+F9 |", table);
        Assert.DoesNotMatch(new Regex("^- " + Regex.Escape(MarkKey.Default) + @"[ |(]", RegexOptions.Multiline), table);
    }

    [Fact]
    public async Task On_registers_the_chord_with_no_repeat_and_off_unregisters()
    {
        var keys = new FakeHotKeys();
        var service = new MarkKeyService(() => keys, () => null, _ => { });

        MarkKeyResult on = await service.SetAsync(true, "shift+alt+f11", sound: true);
        Assert.Equal(new MarkKeyResult(true, "Alt+Shift+F11", null, MarkKey.SevereDefault), on);
        Assert.Equal((Alt | Shift | NoRepeat, 0x7Au), Assert.Single(keys.Registered));
        Assert.True(service.On);

        // Changing the key while on lets go of the old chord first.
        MarkKeyResult changed = await service.SetAsync(true, null, sound: false);
        Assert.True(changed.Ok);
        Assert.Equal("Alt+Shift+F11", changed.Key);
        Assert.Equal(1, keys.Unregistered);
        Assert.Equal(2, keys.Registered.Count);
        Assert.False(service.Sound);

        MarkKeyResult off = await service.SetAsync(false, null, sound: false);
        Assert.Equal(new MarkKeyResult(true, "Alt+Shift+F11", null, MarkKey.SevereDefault), off);
        Assert.Equal(2, keys.Unregistered);
        Assert.False(service.On);
    }

    [Fact]
    public async Task Refusals_name_the_chord_and_leave_it_off()
    {
        var keys = new FakeHotKeys { Refusal = "Hot key is already registered." };
        var service = new MarkKeyService(() => keys, () => null, _ => { });

        MarkKeyResult refused = await service.SetAsync(true, null, sound: true);
        Assert.False(refused.Ok);
        Assert.Equal(MarkKey.Default, refused.Key);
        Assert.Contains(MarkKey.Default, refused.Error);
        Assert.Contains("already registered", refused.Error);
        Assert.False(service.On);

        var windowless = new MarkKeyService(() => null, () => null, _ => { });
        MarkKeyResult none = await windowless.SetAsync(true, null, sound: true);
        Assert.False(none.Ok);
        Assert.Contains("window", none.Error);
        Assert.True((await windowless.SetAsync(false, null, sound: true)).Ok);
    }

    [Fact]
    public async Task A_press_sends_mark_as_the_viewer_and_beeps_when_sound_is_on()
    {
        using var engine = new RecordingEngine();
        var beeps = new List<uint>();
        var keys = new FakeHotKeys();
        var service = new MarkKeyService(() => keys, () => engine.Client, beep => { lock (beeps) beeps.Add(beep); });

        await service.PressedAsync(); // off: nothing happens
        Assert.Empty(engine.Requests);
        Assert.Empty(beeps);

        await service.SetAsync(true, null, sound: true);
        await service.PressedAsync();
        JsonElement request = Assert.Single(engine.Requests);
        Assert.Equal("mark", request.GetProperty("op").GetString());
        Assert.Equal("viewer", request.GetProperty("args").GetProperty("_source").GetString());
        Assert.Equal("key", request.GetProperty("args").GetProperty("via").GetString()); // logged as the mark key
        Assert.Equal("secret", request.GetProperty("token").GetString());
        Assert.Equal([MarkKeyService.BeepOk], beeps);

        await service.SetAsync(true, null, sound: false);
        await service.PressedAsync();
        Assert.Equal(2, engine.Requests.Count);
        Assert.Single(beeps);
    }

    [Fact]
    public void Severe_default_is_not_the_mark_key_and_the_game_does_not_bind_it()
    {
        (uint mods, uint vk) = MarkKey.Parse(MarkKey.SevereDefault);
        Assert.Equal(MarkKey.SevereDefault, MarkKey.Format(mods, vk));
        Assert.NotEqual(MarkKey.Default, MarkKey.SevereDefault);
        Assert.NotEqual(0x7Bu, vk);
        string table = File.ReadAllText(Path.Combine(SourceTree.Root, "devtools", "rondbg", "ronkeys.md"));
        Assert.Contains("- Ctrl+F10 |", table);
        Assert.DoesNotMatch(new Regex("^- " + Regex.Escape(MarkKey.SevereDefault) + @"[ |(]", RegexOptions.Multiline), table);
    }

    [Fact]
    public async Task SevereKeyRegistersSecondId()
    {
        using var engine = new RecordingEngine();
        var keys = new FakeHotKeys();
        var beeps = new List<uint>();
        var service = new MarkKeyService(() => keys, () => engine.Client, beep => { lock (beeps) beeps.Add(beep); });

        MarkKeyResult on = await service.SetAsync(true, null, sound: true, severeKey: "ctrl+alt+f11");
        Assert.Equal(new MarkKeyResult(true, MarkKey.Default, null, "Ctrl+Alt+F11"), on);
        Assert.Equal([(MarkKeyService.HotKeyId, Ctrl | Shift | NoRepeat, 0x78u),
            (MarkKeyService.SevereHotKeyId, Ctrl | Alt | NoRepeat, 0x7Au)], keys.All);
        Assert.Equal(0x5253, MarkKeyService.SevereHotKeyId); // "RS", beside the mark key's "RP"
        Assert.True(service.SevereOn);

        // The severe mark key's press asks the engine for the severe mark, as the person's key.
        await service.PressedAsync(MarkKeyService.SevereHotKeyId);
        JsonElement args = Assert.Single(engine.Requests).GetProperty("args");
        Assert.Equal("mark", engine.Requests[0].GetProperty("op").GetString());
        Assert.Equal("viewer", args.GetProperty("_source").GetString());
        Assert.Equal("key", args.GetProperty("via").GetString());
        Assert.True(args.GetProperty("severe").GetBoolean());
        await service.PressedAsync(MarkKeyService.HotKeyId);
        Assert.False(engine.Requests[1].GetProperty("args").TryGetProperty("severe", out _));
        Assert.Equal([MarkKeyService.BeepOk, MarkKeyService.BeepOk], beeps);

        // Off lets both go; a refused severe key leaves the mark key on and says why.
        await service.SetAsync(false, null, sound: true);
        Assert.Equal([MarkKeyService.HotKeyId, MarkKeyService.SevereHotKeyId], keys.UnregisteredIds);
        Assert.False(service.On || service.SevereOn);
        keys.Refusal = "Hot key is already registered.";
        keys.RefuseOnly = [MarkKeyService.SevereHotKeyId];
        MarkKeyResult half = await service.SetAsync(true, null, sound: true);
        Assert.True(half.Ok);
        Assert.Null(half.Error);
        Assert.Contains("Ctrl+Alt+F11", half.SevereError);
        Assert.True(service.On);
        Assert.False(service.SevereOn);
        await service.PressedAsync(severe: true); // not registered: nothing sent
        Assert.Equal(2, engine.Requests.Count);
    }

    [Fact]
    public async Task SameKeyRefused()
    {
        var keys = new FakeHotKeys();
        var service = new MarkKeyService(() => keys, () => null, _ => { });

        var e = await Assert.ThrowsAsync<ArgumentException>(() => service.SetAsync(true, "Ctrl+Shift+F9", true, " control + shift + f9 "));
        Assert.Contains("Ctrl+Shift+F9", e.Message);
        await Assert.ThrowsAsync<ArgumentException>(() => service.SetAsync(true, MarkKey.SevereDefault, true, MarkKey.SevereDefault));
        Assert.Empty(keys.All);
        Assert.False(service.On || service.SevereOn);
        Assert.Equal(MarkKey.Default, service.Key); // a refused pair changes nothing
        Assert.Equal(MarkKey.SevereDefault, service.SevereKey);
    }

    [Fact]
    public async Task OldMarkKeyOnTheSevereDefaultKeepsIt()
    {
        // A 0.4.0 person whose mark key is Ctrl+Shift+F10: the mark key stays theirs, the severe key (never picked)
        // moves to the next free chord instead of both failing.
        var keys = new FakeHotKeys();
        var service = new MarkKeyService(() => keys, () => null, _ => { });

        MarkKeyResult r = await service.SetAsync(true, MarkKey.SevereDefault, true);
        Assert.Equal(new MarkKeyResult(true, MarkKey.SevereDefault, null, MarkKey.SevereFallback), r);
        Assert.Equal([(MarkKeyService.HotKeyId, Ctrl | Shift | NoRepeat, 0x79u),
            (MarkKeyService.SevereHotKeyId, Ctrl | Shift | NoRepeat, 0x7Au)], keys.All);
        Assert.True(service.On && service.SevereOn);

        // Another mark key later: the severe key goes back to its default; one the person named stays.
        r = await service.SetAsync(true, "Ctrl+Shift+F8", true);
        Assert.Equal(MarkKey.SevereDefault, r.SevereKey);
        await service.SetAsync(true, null, true, "Ctrl+Alt+F7");
        r = await service.SetAsync(true, MarkKey.SevereDefault, true);
        Assert.Equal("Ctrl+Alt+F7", r.SevereKey);
        string table = File.ReadAllText(Path.Combine(SourceTree.Root, "devtools", "rondbg", "ronkeys.md"));
        Assert.DoesNotMatch(new Regex("^- " + Regex.Escape(MarkKey.SevereFallback) + @"[ |(]", RegexOptions.Multiline), table);
    }

    [Fact]
    public async Task A_press_the_engine_refuses_gives_the_error_sound()
    {
        using var engine = new RecordingEngine("""{"ok": false, "error": "no You match"}""");
        var beeps = new List<uint>();
        var service = new MarkKeyService(() => new FakeHotKeys(), () => engine.Client, beeps.Add);
        await service.SetAsync(true, null, sound: true);

        await service.PressedAsync();
        Assert.Equal([MarkKeyService.BeepError], beeps);

        var noEngine = new MarkKeyService(() => new FakeHotKeys(), () => null, beeps.Add);
        await noEngine.SetAsync(true, null, sound: true);
        await noEngine.PressedAsync(); // no engine: no exception
        Assert.Equal([MarkKeyService.BeepError, MarkKeyService.BeepError], beeps);
    }

    [Fact]
    public async Task Engine_client_keeps_the_viewer_source_and_marks_everything_else_as_host()
    {
        using var engine = new RecordingEngine();
        await engine.Client.RequestAsync("mark", new { _source = "viewer" }, TimeSpan.FromSeconds(5));
        await engine.Client.RequestAsync("status", new { _source = "agent" }, TimeSpan.FromSeconds(5));
        await engine.Client.RequestAsync("status", new { }, TimeSpan.FromSeconds(5));

        Assert.Equal(["viewer", "host", "host"],
            engine.Requests.Select(r => r.GetProperty("args").GetProperty("_source").GetString()!).ToArray());
    }
}
