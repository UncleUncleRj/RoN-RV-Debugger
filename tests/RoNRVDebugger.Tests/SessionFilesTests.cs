using System.Runtime.CompilerServices;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

public class SessionFilesTests
{
    private static readonly RenderValues Values = new(
        @"C:\Users\Zoë\AppData\Local\RoN-RV-Debugger\runtime\b1\python\python.exe",
        @"C:\Users\Zoë\AppData\Local\RoN-RV-Debugger\runtime\b1\engine",
        @"C:\Users\Zoë\AppData\Local\RoN-RV-Debugger\state",
        @"C:\Users\Zoë\My Docs\RoN-RV-Debugger",
        "0.1.0", "sonnet");

    [Fact]
    public void Session_files_rendered()
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        string home = dir.PathOf("home");

        SessionFiles.Render(templates, home, Values, resume: false);

        string claude = Path.Combine(home, "claude");
        JsonElement mcp = TestJson.Parse(File.ReadAllText(Path.Combine(claude, "mcp.json")));
        JsonElement server = mcp.GetProperty("mcpServers").GetProperty("rvdbg");
        Assert.Equal(Values.Python, server.GetProperty("command").GetString());
        Assert.Equal(["-P", "-E", Values.Engine + @"\mcp_server.py"], Strings(server.GetProperty("args")));
        Assert.Equal(Values.State, server.GetProperty("env").GetProperty("RVDBG_STATE").GetString());

        string settingsText = File.ReadAllText(Path.Combine(claude, "session-settings.json"));
        Assert.Contains("\"mcp__rvdbg__*\"", settingsText);
        Assert.Contains("\"disableAutoMode\": \"disable\"", settingsText);
        JsonElement settings = TestJson.Parse(settingsText);
        JsonElement notification = settings.GetProperty("hooks").GetProperty("Notification");
        Assert.Equal(1, notification.GetArrayLength());
        JsonElement hooks = notification[0].GetProperty("hooks");
        Assert.Equal(1, hooks.GetArrayLength());
        JsonElement hook = hooks[0];
        Assert.Equal("command", hook.GetProperty("type").GetString());
        Assert.Equal(Values.Python, hook.GetProperty("command").GetString());
        Assert.Equal(["-P", "-E", Values.Engine + @"\rondbg.py", "agent-event", "--stdin"], Strings(hook.GetProperty("args")));

        Assert.Equal(SessionTemplates.KickstartText.Replace("{{WORKSPACE}}", Values.Workspace),
            File.ReadAllText(Path.Combine(claude, "kickstart.txt")));
        Assert.False(File.Exists(Path.Combine(claude, "kickstart.txt.tmp")));
    }

    [Theory]
    [InlineData("code")]
    [InlineData("classic")]
    public void Mcp_config_carries_the_toolset(string tools)
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        string home = dir.PathOf("home");

        SessionFiles.Render(templates, home, Values with { Tools = tools }, resume: false);

        JsonElement mcp = TestJson.Parse(File.ReadAllText(Path.Combine(home, "claude", "mcp.json")));
        JsonElement env = mcp.GetProperty("mcpServers").GetProperty("rvdbg").GetProperty("env");
        Assert.Equal(tools, env.GetProperty("RVDBG_TOOLS").GetString());
    }

    [Fact]
    public void Resume_writes_the_resume_prompt()
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        string home = dir.PathOf("home");

        SessionFiles.Render(templates, home, Values, resume: false);
        SessionFiles.Render(templates, home, Values, resume: true);

        Assert.Equal(SessionTemplates.ResumeText, File.ReadAllText(SessionFiles.Kickstart(home)));
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void The_shipped_first_prompt_names_the_picked_model(bool resume)
    {
        using var dir = new TempDir();
        string home = dir.PathOf("home");

        SessionFiles.Render(AgentTemplate(), home, Values with { Model = "haiku" }, resume);

        string prompt = File.ReadAllText(SessionFiles.Kickstart(home));
        Assert.Contains("Start ron-player with model haiku, always naming it.", prompt);
        Assert.DoesNotContain("{{", prompt);
    }

    /// <summary>The repository's agent folder, found from this source file.</summary>
    private static string AgentTemplate([CallerFilePath] string here = "") =>
        Path.GetFullPath(Path.Combine(Path.GetDirectoryName(here)!, "..", "..", "agent"));

    [Fact]
    public void Missing_template_names_the_file()
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        File.Delete(Path.Combine(templates, "templates", "session-settings.json.tmpl"));
        var error = Assert.Throws<FileNotFoundException>(() => SessionFiles.Render(templates, dir.PathOf("home"), Values, resume: false));
        Assert.Contains("session-settings.json.tmpl", error.Message);
    }

    [Fact]
    public void Unknown_placeholder_is_refused()
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        File.WriteAllText(Path.Combine(templates, "templates", "kickstart.txt"), "Hello {{NOBODY}}");
        var error = Assert.Throws<InvalidDataException>(() => SessionFiles.Render(templates, dir.PathOf("home"), Values, resume: false));
        Assert.Contains("{{NOBODY}}", error.Message);
    }

    [Fact]
    public void Json_values_are_escaped_and_text_values_are_not()
    {
        var v = new RenderValues("C:\\a \"b\"\\py.exe", @"C:\e", @"C:\s", @"C:\w", "0.1.0", "haiku");
        string json = v.Fill("{\"p\": \"{{PYTHON}}\", \"v\": \"{{VERSION}}\"}", RenderValues.JsonEscape);
        JsonElement parsed = TestJson.Parse(json);
        Assert.Equal(v.Python, parsed.GetProperty("p").GetString());
        Assert.Equal("0.1.0", parsed.GetProperty("v").GetString());
        Assert.Contains("Zoë", new RenderValues("Zoë", "", "", "", "", "").Fill("{{PYTHON}}", RenderValues.JsonEscape));
        Assert.Equal(@"in C:\w now", v.Fill("in {{WORKSPACE}} now"));
    }

    private static string[] Strings(JsonElement array) => [.. array.EnumerateArray().Select(item => item.GetString()!)];
}
