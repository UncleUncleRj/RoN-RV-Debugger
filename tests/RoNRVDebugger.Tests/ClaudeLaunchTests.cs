namespace RoNRVDebugger.Tests;

public class ClaudeLaunchTests
{
    /// <summary>A home folder whose claude\kickstart.txt holds <paramref name="prompt"/>.</summary>
    private static string HomeWithPrompt(TempDir dir, string prompt, string name = "home")
    {
        string home = dir.Folder(name);
        Directory.CreateDirectory(Path.Combine(home, "claude"));
        File.WriteAllText(Path.Combine(home, "claude", "kickstart.txt"), prompt);
        return home;
    }

    private static LaunchOptions Options(string home, string claude = @"C:\Tools\claude.exe") =>
        new(claude, home, @"C:\Work\RoN-RV-Debugger", @"C:\Home\state", "0.1.0");

    [Fact]
    public void Isolated_default()
    {
        using var dir = new TempDir();
        string home = HomeWithPrompt(dir, "Read CLAUDE.md and begin.");
        LaunchSpec spec = ClaudeLaunch.Build(Options(home));

        Assert.Equal(@"C:\Tools\claude.exe", spec.FileName);
        Assert.Equal(@"C:\Work\RoN-RV-Debugger", spec.WorkingDirectory);
        Assert.Equal(
        [
            "--setting-sources", "project,local", "--strict-mcp-config",
            "--mcp-config", Path.Combine(home, "claude", "mcp.json"),
            "--settings", Path.Combine(home, "claude", "session-settings.json"),
            "--name", "RoN-RV-Debugger",
            "--model", "haiku",
            "--effort", "medium",
            "Read CLAUDE.md and begin."
        ], spec.Args);
        Assert.Equal("1", spec.Env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"]);
        Assert.Equal("false", spec.Env["ENABLE_CLAUDEAI_MCP_SERVERS"]);
        Assert.Equal("1", spec.Env["RVDBG_APP"]);
        Assert.Equal(@"C:\Home\state", spec.Env["RVDBG_STATE"]);
        Assert.Equal("0.1.0", spec.Env["RVDBG_VERSION"]);
        Assert.Equal([spec.FileName, .. spec.Args], Argv.Split(spec.CommandLine));
    }

    [Fact]
    public void Own_setup_drops_isolation()
    {
        using var dir = new TempDir();
        string home = HomeWithPrompt(dir, "go");
        LaunchSpec spec = ClaudeLaunch.Build(Options(home) with { OwnSetup = true });

        Assert.DoesNotContain("--setting-sources", spec.Args);
        Assert.DoesNotContain("project,local", spec.Args);
        Assert.DoesNotContain("--strict-mcp-config", spec.Args);
        Assert.Equal("--mcp-config", spec.Args[0]);
        Assert.False(spec.Env.ContainsKey("CLAUDE_CODE_DISABLE_AUTO_MEMORY"));
        Assert.False(spec.Env.ContainsKey("ENABLE_CLAUDEAI_MCP_SERVERS"));
        Assert.Equal("1", spec.Env["RVDBG_APP"]);
        Assert.Equal(@"C:\Home\state", spec.Env["RVDBG_STATE"]);
        Assert.Equal("0.1.0", spec.Env["RVDBG_VERSION"]);
    }

    [Fact]
    public void Model_and_resume()
    {
        using var dir = new TempDir();
        string templates = SessionTemplates.Make(dir.Folder("agent"));
        string home = dir.Folder("home");
        SessionFiles.Render(templates, home, new RenderValues(@"C:\py\python.exe", @"C:\eng", @"C:\st", @"C:\ws", "0.1.0", "sonnet"), resume: true);
        LaunchSpec spec = ClaudeLaunch.Build(Options(home) with { Model = "sonnet", Resume = true });

        int model = spec.Args.ToList().IndexOf("--model");
        Assert.True(model > 0);
        Assert.Equal("sonnet", spec.Args[model + 1]);
        Assert.Equal(["--effort", "medium"], spec.Args.Skip(model + 2).Take(2));   // every launch, every model
        Assert.Equal("--continue", spec.Args[^2]);
        Assert.Equal(model + 4, spec.Args.Count - 2);
        Assert.Equal(SessionTemplates.ResumeText, spec.Args[^1]);
    }

    [Fact]
    public void Legacy_default_model_is_opus_at_medium_effort_and_the_prompt_loses_its_line_ending()
    {
        using var dir = new TempDir();
        string home = HomeWithPrompt(dir, "start here\r\n");
        LaunchSpec spec = ClaudeLaunch.Build(Options(home) with { Model = "default" });
        int model = spec.Args.ToList().IndexOf("--model");
        Assert.Equal("opus", spec.Args[model + 1]);
        Assert.Equal(["--effort", "medium"], spec.Args.Skip(model + 2).Take(2));
        Assert.DoesNotContain("--continue", spec.Args);
        Assert.Equal("start here", spec.Args[^1]);
    }

    [Theory]
    [InlineData("haiku", "haiku")]
    [InlineData("default", "opus")]
    public void Model_alias(string setting, string alias) => Assert.Equal(alias, ClaudeLaunch.ModelAlias(setting));

    [Fact]
    public void Missing_kickstart_says_so()
    {
        using var dir = new TempDir();
        var error = Assert.Throws<FileNotFoundException>(() => ClaudeLaunch.Build(Options(dir.Folder("home"))));
        Assert.Contains("kickstart.txt", error.Message);
    }

    [Fact]
    public void Quotes_paths_with_spaces_and_unicode()
    {
        using var dir = new TempDir();
        const string prompt = "Say \"hi\" to C:\\dir\\ and \\\"quoted\\\" ends with a backslash\\";
        string home = HomeWithPrompt(dir, prompt, @"Zoë\My Docs");
        LaunchSpec spec = ClaudeLaunch.Build(new LaunchOptions(@"C:\Users\Zoë\My Docs\x.json", home,
            @"C:\Users\Zoë\My Docs\RoN-RV-Debugger", @"C:\Users\Zoë\AppData\Local\RoN-RV-Debugger\state", "0.1.0"));

        string[] parsed = Argv.Split(spec.CommandLine);
        Assert.Equal([spec.FileName, .. spec.Args], parsed);
        Assert.Equal(@"C:\Users\Zoë\My Docs\x.json", parsed[0]);
        Assert.Equal(prompt, parsed[^1]);
        Assert.Contains(Path.Combine(home, "claude", "mcp.json"), parsed);
    }

    [Theory]
    [InlineData("plain", "plain")]
    [InlineData("", "\"\"")]
    [InlineData("a b", "\"a b\"")]
    [InlineData("tab\there", "\"tab\there\"")]
    [InlineData("say \"x\"", "\"say \\\"x\\\"\"")]
    [InlineData(@"C:\dir\", @"C:\dir\")]
    [InlineData(@"C:\my dir\", "\"C:\\my dir\\\\\"")]
    public void Quote_follows_CommandLineToArgvW(string arg, string expected)
    {
        Assert.Equal(expected, CommandLines.Quote(arg));
        Assert.Equal(["prog", arg], Argv.Split("prog " + CommandLines.Quote(arg)));
    }

    [Fact]
    public void Cmd_shim_runs_through_cmd_exe()
    {
        using var dir = new TempDir();
        string home = HomeWithPrompt(dir, "go");
        LaunchSpec spec = ClaudeLaunch.Build(Options(home, @"C:\Users\Zoë\AppData\Roaming\npm\claude.cmd"));

        Assert.Equal("cmd.exe", Path.GetFileName(spec.FileName), ignoreCase: true);
        Assert.Equal(4, spec.Args.Count);
        Assert.Equal(["/d", "/s", "/c"], spec.Args.Take(3));
        string whole = spec.Args[3];
        Assert.StartsWith("\"", whole);
        Assert.EndsWith("\"", whole);
        Assert.Contains(@"C:\Users\Zoë\AppData\Roaming\npm\claude.cmd", whole.Replace("^", ""));
        Assert.EndsWith(" /d /s /c " + whole, spec.CommandLine);
        Assert.Equal("1", spec.Env["RVDBG_APP"]);
    }

    [Fact]
    public void Bat_shim_runs_through_cmd_exe_too()
    {
        LaunchSpec spec = ClaudeLaunch.ForProgram(@"C:\x\CLAUDE.BAT", ["--version"], new Dictionary<string, string>(), @"C:\x");
        Assert.Equal("cmd.exe", Path.GetFileName(spec.FileName), ignoreCase: true);
        Assert.Equal(["/d", "/s", "/c"], spec.Args.Take(3));
    }

    [Fact]
    public void Names_its_Claude_Code_for_the_stand_alone_players()
    {
        using var dir = new TempDir();
        LaunchOptions options = Options(HomeWithPrompt(dir, "go"));
        Assert.Equal(options.ClaudePath, ClaudeLaunch.Build(options).Env["RVDBG_CLAUDE"]);
    }

    [Fact]
    public void Clears_a_parent_Claude_Code_session_marker()
    {
        using var dir = new TempDir();
        LaunchSpec spec = ClaudeLaunch.Build(Options(HomeWithPrompt(dir, "go")));
        // An empty value removes the variable from the child's environment (see TerminalSession).
        Assert.Equal("", spec.Env["CLAUDECODE"]);
    }
}
