namespace RoNRVDebugger.Tests;

public class ClaudeCodeTests
{
    /// <summary>A stand-in PC: a PATH folder, %USERPROFILE%, %LOCALAPPDATA% and %APPDATA%, all under one temporary folder.</summary>
    private sealed class FakePc : IDisposable
    {
        public TempDir Dir { get; } = new();
        public string PathDir => Dir.Folder("tools");
        public string Profile => Dir.Folder("profile");
        public string Local => Dir.Folder("local");
        public string Roaming => Dir.Folder("roaming");
        public List<string> VersionAsked { get; } = [];

        public DetectEnv Env(string? setting = null) =>
            new(setting, [PathDir, Dir.PathOf("missing-folder")], Profile, Local, Roaming)
            {
                RunVersion = path =>
                {
                    VersionAsked.Add(path);
                    return "2.1.333 (Claude Code)\r\n";
                }
            };

        /// <summary>Creates an empty file (and its folders) under the fake PC and returns its path.</summary>
        public string Put(params string[] parts)
        {
            string file = Path.Combine([Dir.Root, .. parts]);
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            File.WriteAllText(file, "");
            return file;
        }

        public void Dispose() => Dir.Dispose();
    }

    [Fact]
    public void Detects_in_order()
    {
        using var pc = new FakePc();
        string localBin = pc.Put("profile", ".local", "bin", "claude.exe");
        string onPath = pc.Put("tools", "claude.exe");

        ClaudeInfo? found = ClaudeCode.Detect(pc.Env());
        Assert.NotNull(found);
        Assert.Equal("path", found.FoundBy);
        Assert.Equal(onPath, found.Path);

        File.Delete(onPath);
        found = ClaudeCode.Detect(pc.Env());
        Assert.NotNull(found);
        Assert.Equal("local-bin", found.FoundBy);
        Assert.Equal(localBin, found.Path);
    }

    [Fact]
    public void Detects_winget_link_before_npm()
    {
        using var pc = new FakePc();
        pc.Put("roaming", "npm", "claude.cmd");
        string link = pc.Put("local", "Microsoft", "WinGet", "Links", "claude.exe");

        ClaudeInfo? found = ClaudeCode.Detect(pc.Env());
        Assert.NotNull(found);
        Assert.Equal("winget", found.FoundBy);
        Assert.Equal(link, found.Path);
    }

    [Fact]
    public void Detects_npm_cmd_shim()
    {
        using var pc = new FakePc();
        string shim = pc.Put("roaming", "npm", "claude.cmd");

        ClaudeInfo? found = ClaudeCode.Detect(pc.Env());
        Assert.NotNull(found);
        Assert.Equal("npm", found.FoundBy);
        Assert.Equal(shim, found.Path);
        Assert.Equal("2.1.333", found.Version);
        Assert.Equal([shim], pc.VersionAsked);
    }

    [Fact]
    public void Setting_path_wins_when_it_exists()
    {
        using var pc = new FakePc();
        pc.Put("tools", "claude.exe");
        string chosen = pc.Put("elsewhere", "My Claude", "claude.exe");

        ClaudeInfo? found = ClaudeCode.Detect(pc.Env(setting: chosen));
        Assert.NotNull(found);
        Assert.Equal("setting", found.FoundBy);
        Assert.Equal(chosen, found.Path);

        // A setting that names a file that is gone falls back to the search.
        found = ClaudeCode.Detect(pc.Env(setting: pc.Dir.PathOf("gone\\claude.exe")));
        Assert.NotNull(found);
        Assert.Equal("path", found.FoundBy);
    }

    [Fact]
    public void Nothing_found_gives_null()
    {
        using var pc = new FakePc();
        Assert.Null(ClaudeCode.Detect(pc.Env()));
        Assert.Empty(pc.VersionAsked);
    }

    [Theory]
    [InlineData("2.1.333 (Claude Code)", "2.1.333")]
    [InlineData("\r\n  2.0.1-beta.3 (Claude Code)\r\n", "2.0.1-beta.3")]
    [InlineData("claude version 10.20.30", "10.20.30")]
    [InlineData("", null)]
    [InlineData("not a version", null)]
    [InlineData(null, null)]
    public void Version_parses(string? output, string? expected) => Assert.Equal(expected, ClaudeCode.ParseVersion(output));

    [Fact]
    public void Version_is_null_when_the_runner_fails()
    {
        using var pc = new FakePc();
        pc.Put("tools", "claude.exe");
        ClaudeInfo? found = ClaudeCode.Detect(pc.Env() with { RunVersion = _ => null });
        Assert.NotNull(found);
        Assert.Null(found.Version);
    }

    [Fact]
    public void Default_runner_reads_the_version_of_a_cmd_shim()
    {
        using var dir = new TempDir();
        string shim = Path.Combine(dir.Folder(@"Zoë npm & co\npm"), "claude.cmd");
        // Like npm's shims, it passes %* on (here to echo), so the arguments go through cmd.exe a second time.
        File.WriteAllText(shim, "@echo off\r\necho 2.1.333 (Claude Code) %*\r\n");
        string? output = ClaudeCode.RunVersion(shim);
        Assert.Equal("2.1.333", ClaudeCode.ParseVersion(output));
        Assert.Contains("(Claude Code) \"--version\"", output);
        Assert.Null(ClaudeCode.RunVersion(dir.PathOf("no-such-claude.exe")));
    }

    [Fact]
    public void Install_command_runs_the_official_installer()
    {
        LaunchSpec spec = ClaudeCode.InstallCommand();
        Assert.Equal("powershell.exe", Path.GetFileName(spec.FileName), ignoreCase: true);
        Assert.True(Path.IsPathFullyQualified(spec.FileName));
        Assert.Equal(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://claude.ai/install.ps1 | iex"], spec.Args);
        Assert.Equal([spec.FileName, .. spec.Args], Argv.Split(spec.CommandLine));
        Assert.True(Directory.Exists(spec.WorkingDirectory));
    }
}
