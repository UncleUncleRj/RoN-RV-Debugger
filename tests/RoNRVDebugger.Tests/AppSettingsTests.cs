using System.Text.Json;
using System.Text.Json.Nodes;

namespace RoNRVDebugger.Tests;

public sealed class AppSettingsTests : IDisposable
{
    private readonly TempDir dir = new();

    public void Dispose() => dir.Dispose();

    [Fact]
    public void Roundtrips_and_defaults()
    {
        string home = dir.PathOf("home");
        AppSettings settings = AppSettings.Load(home);

        // A missing file gives the defaults.
        Assert.Equal(1, settings.Schema);
        Assert.Null(settings.GameDir);
        Assert.Null(settings.WorkspaceDir);
        Assert.Null(settings.ClaudePath);
        Assert.False(settings.SetupDone);
        Assert.True(settings.StartAgentWithGame);
        Assert.Equal("haiku", settings.AgentModel);
        Assert.False(settings.UseOwnClaudeSetup);
        Assert.True(settings.AutoPlay);
        Assert.Null(settings.Window);
        Assert.Equal(JsonValueKind.Object, settings.Prefs.ValueKind);
        Assert.Empty(settings.Prefs.EnumerateObject());

        // Saved defaults have exactly the settings file's shape.
        settings.Save();
        string file = Path.Combine(home, "settings.json");
        var saved = JsonNode.Parse(File.ReadAllText(file))!.AsObject();
        Assert.Equal(new[] { "schema", "gameDir", "workspaceDir", "claudePath", "setupDone", "startAgentWithGame",
            "agentModel", "agentTools", "useOwnClaudeSetup", "autoPlay", "window", "prefs" }, saved.Select(p => p.Key).ToArray());
        Assert.True(JsonNode.DeepEquals(JsonNode.Parse("""
            {"schema": 1, "gameDir": null, "workspaceDir": null, "claudePath": null, "setupDone": false,
             "startAgentWithGame": true, "agentModel": "haiku", "agentTools": "code", "useOwnClaudeSetup": false, "autoPlay": true,
             "window": null, "prefs": {}}
            """), saved));

        // Save then Load gives equal values, paths with spaces and non-ASCII included.
        settings.GameDir = @"D:\Spiele\Rise of Nations";
        settings.WorkspaceDir = @"C:\Users\Zoë\OneDrive\Documents\RoN-RV-Debugger";
        settings.ClaudePath = @"C:\Users\Zoë\AppData\Roaming\npm\claude.cmd";
        settings.SetupDone = true;
        settings.StartAgentWithGame = false;
        settings.AgentModel = "opus";
        settings.UseOwnClaudeSetup = true;
        settings.AutoPlay = false;
        settings.Window = new WindowPlacement(-1200, 40, 1400, 900, true);
        settings.SetPrefs(TestJson.Parse("""{"pane":{"width":420,"open":true},"muted":true,"name":"Zoë"}"""));
        settings.Save();

        AppSettings loaded = AppSettings.Load(home);
        Assert.Equal(settings.GameDir, loaded.GameDir);
        Assert.Equal(settings.WorkspaceDir, loaded.WorkspaceDir);
        Assert.Equal(settings.ClaudePath, loaded.ClaudePath);
        Assert.True(loaded.SetupDone);
        Assert.False(loaded.StartAgentWithGame);
        Assert.Equal("opus", loaded.AgentModel);
        Assert.True(loaded.UseOwnClaudeSetup);
        Assert.False(loaded.AutoPlay);
        Assert.Equal(new WindowPlacement(-1200, 40, 1400, 900, true), loaded.Window);
        Assert.True(JsonNode.DeepEquals(JsonNode.Parse(settings.Prefs.GetRawText()), JsonNode.Parse(loaded.Prefs.GetRawText())));
        Assert.True(JsonNode.DeepEquals(JsonNode.Parse("""{"x":-1200,"y":40,"w":1400,"h":900,"maximized":true}"""),
            JsonNode.Parse(File.ReadAllText(file))!["window"]));

        // Unknown fields survive a round trip.
        var withExtra = JsonNode.Parse(File.ReadAllText(file))!.AsObject();
        withExtra["future"] = new JsonObject { ["list"] = new JsonArray(1, 2, 3), ["flag"] = true };
        File.WriteAllText(file, withExtra.ToJsonString());
        AppSettings.Load(home).Save();
        var after = JsonNode.Parse(File.ReadAllText(file))!.AsObject();
        Assert.True(JsonNode.DeepEquals(withExtra["future"], after["future"]));
        Assert.Equal("opus", after["agentModel"]!.GetValue<string>());
        Assert.False(File.Exists(file + ".tmp"));
    }

    [Fact]
    public void Rejects_prefs_over_64k()
    {
        AppSettings settings = AppSettings.Load(dir.PathOf("home"));

        JsonElement big = TestJson.Parse($$"""{"blob":"{{new string('x', 70 * 1024)}}"}""");
        Assert.Throws<ArgumentException>(() => settings.SetPrefs(big));
        Assert.Empty(settings.Prefs.EnumerateObject());

        // {"blob":""} is 11 bytes, so a 65,525-character string makes exactly 64 KiB.
        settings.SetPrefs(TestJson.Parse($$"""{"blob":"{{new string('x', 65525)}}"}"""));
        Assert.Equal(65525, settings.Prefs.GetProperty("blob").GetString()!.Length);
        Assert.Throws<ArgumentException>(() => settings.SetPrefs(TestJson.Parse($$"""{"blob":"{{new string('x', 65526)}}"}""")));
        Assert.Equal(65525, settings.Prefs.GetProperty("blob").GetString()!.Length);

        Assert.Throws<ArgumentException>(() => settings.SetPrefs(TestJson.Parse("[1,2]")));
    }

    [Fact]
    public void Update_validates_everything_before_changing_anything()
    {
        AppSettings settings = AppSettings.Load(dir.PathOf("home"));

        settings.Update(TestJson.Parse("""
            {"schema":7,"setupDone":true,"gameDir":"D:\\Games\\RoN","workspaceDir":"","agentModel":"sonnet","autoPlay":false}
            """));
        Assert.Equal(1, settings.Schema);
        Assert.False(settings.SetupDone);
        Assert.Equal(@"D:\Games\RoN", settings.GameDir);
        Assert.Null(settings.WorkspaceDir);
        Assert.Equal("sonnet", settings.AgentModel);
        Assert.False(settings.AutoPlay);

        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"agentModel":"gpt"}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"agentTools":"both"}""")));
        settings.Update(TestJson.Parse("""{"agentTools":"classic"}"""));
        Assert.Equal("classic", settings.AgentTools);
        settings.Update(TestJson.Parse("""{"agentTools":"code"}"""));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"autoPlay":"yes"}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"gameDir":5}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"gameDir":"Games\\RoN"}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"prefs":{}}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"window":null}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("[]")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"agentModel":"opus","bogus":1}""")));
        Assert.Throws<ArgumentException>(() => settings.Update(TestJson.Parse("""{"autoPlay":true,"claudePath":"claude.exe"}""")));
        Assert.Equal("sonnet", settings.AgentModel);
        Assert.False(settings.AutoPlay);
        Assert.Null(settings.ClaudePath);
    }

    [Theory]
    [InlineData(@"C:\Users\Zoë\.local\bin\claude.exe")]
    [InlineData(@"C:\Users\Zoë\AppData\Roaming\npm\claude.cmd")]
    [InlineData(@"D:\Tools\CLAUDE.EXE")]
    [InlineData(@"D:\Tools\Claude.Cmd")]
    public void ClaudePath_accepts_claude_exe_and_claude_cmd(string path)
    {
        AppSettings settings = AppSettings.Load(dir.PathOf("home"));
        settings.Update(TestJson.Parse(JsonSerializer.Serialize(new { claudePath = path })));
        Assert.Equal(path, settings.ClaudePath);
        settings.Save();
        Assert.Equal(path, AppSettings.Load(dir.PathOf("home")).ClaudePath);
    }

    [Theory]
    [InlineData(@"C:\Users\Public\x.exe")]
    [InlineData(@"C:\Windows\System32\cmd.exe")]
    [InlineData(@"C:\Tools\claude.bat")]
    [InlineData(@"C:\Tools\claude")]
    [InlineData(@"C:\Tools\claude.exe.cmd.exe")]
    [InlineData(@"C:\Tools\notclaude.exe")]
    [InlineData(@"C:\Tools\claude.exe\")]
    [InlineData(@"C:\Tools\claude.exe ")]
    [InlineData(@"C:\Tools\claude.exe:stream")]
    public void ClaudePath_refuses_other_programs(string path)
    {
        AppSettings settings = AppSettings.Load(dir.PathOf("home"));
        settings.ClaudePath = @"C:\Users\Zoë\.local\bin\claude.exe";

        var error = Assert.Throws<ArgumentException>(() =>
            settings.Update(TestJson.Parse(JsonSerializer.Serialize(new { claudePath = path, autoPlay = false }))));
        Assert.Contains("claude.exe or claude.cmd", error.Message);
        Assert.Equal(@"C:\Users\Zoë\.local\bin\claude.exe", settings.ClaudePath);
        Assert.True(settings.AutoPlay);

        // A settings file that names another program loads without it.
        settings.ClaudePath = path;
        settings.Save();
        Assert.Null(AppSettings.Load(dir.PathOf("home")).ClaudePath);
    }

    [Fact]
    public void Public_view_leaves_out_window_and_prefs()
    {
        AppSettings settings = AppSettings.Load(dir.PathOf("home"));
        var view = JsonNode.Parse(JsonSerializer.Serialize(settings.PublicView(), new JsonSerializerOptions(JsonSerializerDefaults.Web)))!.AsObject();
        Assert.Equal(new[] { "schema", "gameDir", "workspaceDir", "claudePath", "setupDone", "startAgentWithGame",
            "agentModel", "agentTools", "useOwnClaudeSetup", "autoPlay" }, view.Select(p => p.Key).ToArray());
    }

    [Theory]
    [InlineData("{not json")]
    [InlineData("[1,2]")]
    [InlineData("""{"autoPlay":"yes"}""")]
    public void Unreadable_file_is_set_aside(string content)
    {
        string home = dir.Folder("home");
        string file = Path.Combine(home, "settings.json");
        File.WriteAllText(file, content);

        AppSettings settings = AppSettings.Load(home);

        Assert.Equal("haiku", settings.AgentModel);
        Assert.True(settings.AutoPlay);
        Assert.Equal(content, File.ReadAllText(file + ".bad"));
        Assert.False(File.Exists(file));
    }

    [Fact]
    public void A_stored_legacy_default_model_stays()
    {
        string home = dir.Folder("home");
        File.WriteAllText(Path.Combine(home, "settings.json"), """
            {"schema":7,"setupDone":true,"agentModel":"default"}
            """);

        Assert.Equal("default", AppSettings.Load(home).AgentModel);
    }

    [Fact]
    public void Load_replaces_values_the_program_cannot_use()
    {
        string home = dir.Folder("home");
        File.WriteAllText(Path.Combine(home, "settings.json"), """
            {"schema":1,"gameDir":"Rise of Nations","workspaceDir":"C:\\Work Zoë","agentModel":"gpt-9","prefs":[1],
             "window":{"x":10,"y":10,"w":0,"h":500,"maximized":false}}
            """);

        AppSettings settings = AppSettings.Load(home);

        Assert.Null(settings.GameDir);
        Assert.Equal(@"C:\Work Zoë", settings.WorkspaceDir);
        Assert.Equal("haiku", settings.AgentModel);
        Assert.Equal(JsonValueKind.Object, settings.Prefs.ValueKind);
        Assert.Empty(settings.Prefs.EnumerateObject());
        Assert.Null(settings.Window);
    }
}
