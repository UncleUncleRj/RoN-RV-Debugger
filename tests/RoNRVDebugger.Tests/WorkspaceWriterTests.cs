using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

public sealed class WorkspaceWriterTests
{
    /// <summary>The real agent template in the source tree; tests that change it work on a copy.</summary>
    private static string Template { get; } = Path.Combine(SourceTree.Root, "agent");

    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    /// <summary>A stand-in for the engine's rondbg.py: usage for --help, the app-mode variables for "state".</summary>
    private const string FakeRondbg = """
        import json, os, sys
        if '--help' in sys.argv[1:]:
            print('usage: rondbg [-h] command ...')
        elif sys.argv[1:2] == ['state']:
            print(json.dumps({'state': os.environ.get('RVDBG_STATE'), 'app': os.environ.get('RVDBG_APP'),
                              'version': os.environ.get('RVDBG_VERSION'), 'argv': sys.argv[1:]}))
        else:
            sys.exit(2)
        """;

    [Fact]
    public void Fresh_write()
    {
        using var dir = new TempDir();
        string ws = dir.PathOf("RoN-RV-Debugger");
        RenderValues v = Values(dir.Root, ws, @"C:\Program Files\Python314\python.exe");

        WorkspaceReport report = WorkspaceWriter.Write(Template, ws, v);

        JsonElement manifest = TestJson.Parse(File.ReadAllText(Path.Combine(Template, "manifest.json")));
        string[] owned = Strings(manifest.GetProperty("owned")), seeded = Strings(manifest.GetProperty("seeded")),
            merged = Strings(manifest.GetProperty("merged"));
        string[] all = [.. owned, .. seeded, .. merged];
        foreach (string file in all)
            Assert.True(File.Exists(Path.Combine(ws, file)), $"{file} was not written");
        Assert.Equal(all.Order(), report.Written.Order());
        foreach (string file in merged)     // the base the next merge tells added lines by
            Assert.Equal(File.ReadAllBytes(Path.Combine(Template, file)), File.ReadAllBytes(Path.Combine(ws, ".rvdbg", "base", file)));
        Assert.Empty(report.Kept);
        Assert.Empty(report.New);

        // Copied files are byte for byte the template's.
        Assert.Equal(File.ReadAllBytes(Path.Combine(Template, "CLAUDE.md")), File.ReadAllBytes(Path.Combine(ws, "CLAUDE.md")));
        Assert.Equal(File.ReadAllBytes(Path.Combine(Template, ".claude", "skills", "rvdbg-play", "SKILL.md")),
            File.ReadAllBytes(Path.Combine(ws, ".claude", "skills", "rvdbg-play", "SKILL.md")));

        string cmd = File.ReadAllText(Path.Combine(ws, "rvdbg.cmd"));
        Assert.Contains($"\"{v.Python}\"", cmd);
        Assert.Contains($"\"{v.Engine}\\rondbg.py\"", cmd);
        Assert.Contains($"set \"RVDBG_STATE={v.State}\"", cmd);
        Assert.DoesNotContain("{{", cmd);
        Assert.Contains("\r\n", cmd); // cmd.exe reads the template's CRLF lines as they are

        JsonElement server = McpServer(ws);
        Assert.Equal(v.Python, server.GetProperty("command").GetString());
        Assert.Equal(new[] { "-P", "-E", v.Engine + "\\mcp_server.py" }, Strings(server.GetProperty("args")));
        Assert.Equal(v.State, server.GetProperty("env").GetProperty("RVDBG_STATE").GetString());

        JsonElement written = Written(ws);
        Assert.Equal(manifest.GetProperty("version").GetString(), written.GetProperty("version").GetString());
        JsonElement files = written.GetProperty("files");
        Assert.Equal(all.Order(), files.EnumerateObject().Select(f => f.Name).Order());
        foreach (string file in all)
            Assert.Equal(Sha256(Path.Combine(ws, file)), files.GetProperty(file).GetString());

        Assert.Equal("ok", WorkspaceWriter.Inspect(Template, ws, v));
    }

    [Fact]
    public void Update_keeps_edited_owned_file()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        RenderValues v = Values(dir.Root, ws);
        WorkspaceWriter.Write(template, ws, v);
        File.WriteAllText(Path.Combine(ws, "CLAUDE.md"), "My own instructions.\r\n");

        BumpVersion(template, "9.9.0");
        File.WriteAllText(Path.Combine(template, "CLAUDE.md"), "The new template's instructions.\r\n");
        File.WriteAllText(Path.Combine(template, "ronkeys.md"), "New hotkeys.\r\n");
        Assert.Equal("outdated", WorkspaceWriter.Inspect(template, ws, v));

        WorkspaceReport report = WorkspaceWriter.Write(template, ws, v);

        Assert.Equal("My own instructions.\r\n", File.ReadAllText(Path.Combine(ws, "CLAUDE.md")));
        Assert.Equal("The new template's instructions.\r\n", File.ReadAllText(Path.Combine(ws, "CLAUDE.md.new")));
        Assert.Equal("New hotkeys.\r\n", File.ReadAllText(Path.Combine(ws, "ronkeys.md"))); // not edited: updated
        Assert.False(File.Exists(Path.Combine(ws, "ronkeys.md.new")));
        Assert.Contains("CLAUDE.md", report.Kept);
        Assert.Equal(new[] { "CLAUDE.md.new" }, report.New);
        Assert.Contains("ronkeys.md", report.Written);
        Assert.Equal("9.9.0", Written(ws).GetProperty("version").GetString());
        Assert.Equal("ok", WorkspaceWriter.Inspect(template, ws, v));

        // Once the person takes our version over, the next update overwrites it again.
        File.Copy(Path.Combine(ws, "CLAUDE.md.new"), Path.Combine(ws, "CLAUDE.md"), overwrite: true);
        File.WriteAllText(Path.Combine(template, "CLAUDE.md"), "Third version.\r\n");
        WorkspaceWriter.Write(template, ws, v);
        Assert.Equal("Third version.\r\n", File.ReadAllText(Path.Combine(ws, "CLAUDE.md")));
    }

    [Fact]
    public void Seeded_file_never_overwritten()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        RenderValues v = Values(dir.Root, ws);
        WorkspaceWriter.Write(template, ws, v);
        string readme = Path.Combine(ws, "reports", "README.md");
        string edited = File.ReadAllText(readme) + "- my own note\r\n";
        File.WriteAllText(readme, edited);

        BumpVersion(template, "9.9.0");
        File.WriteAllText(Path.Combine(template, "reports", "README.md"), "The new template's readme.\r\n");
        WorkspaceReport report = WorkspaceWriter.Write(template, ws, v);

        Assert.Equal(edited, File.ReadAllText(readme));
        Assert.False(File.Exists(readme + ".new"));
        Assert.Contains("reports/README.md", report.Kept);

        File.Delete(readme);
        report = WorkspaceWriter.Write(template, ws, v);
        Assert.Equal("The new template's readme.\r\n", File.ReadAllText(readme));
        Assert.Contains("reports/README.md", report.Written);
    }

    [Fact]
    public void Merged_file_keeps_added_lines_and_takes_template_updates()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        RenderValues v = Values(dir.Root, ws);
        string ours = Path.Combine(template, "ronplay.md"), mine = Path.Combine(ws, "ronplay.md");
        File.WriteAllText(ours, "# ronplay\r\n\r\n## build\r\n- old tip\r\n\r\n## the person's lessons\r\n");
        WorkspaceWriter.Write(template, ws, v);

        // The agent adds a tip and the person a lesson; then the template rewords a tip and adds one.
        File.WriteAllText(mine, "# ronplay\r\n\r\n## build\r\n- old tip\r\n- my tip\r\n\r\n## the person's lessons\r\n- learn: Market early\r\n");
        File.WriteAllText(ours, "# ronplay\r\n\r\n## build\r\n- new tip\r\n- second tip\r\n\r\n## the person's lessons\r\n");
        WorkspaceReport report = WorkspaceWriter.Write(template, ws, v);

        Assert.Equal("# ronplay\r\n\r\n## build\r\n- new tip\r\n- second tip\r\n- my tip\r\n\r\n## the person's lessons\r\n- learn: Market early\r\n",
            File.ReadAllText(mine));
        Assert.Contains("ronplay.md", report.Written);
        Assert.False(File.Exists(mine + ".new"));
        Assert.Equal(File.ReadAllBytes(ours), File.ReadAllBytes(Path.Combine(ws, ".rvdbg", "base", "ronplay.md")));
        Assert.Equal("ok", WorkspaceWriter.Inspect(template, ws, v));

        report = WorkspaceWriter.Write(template, ws, v);     // nothing new on either side
        Assert.Contains("ronplay.md", report.Unchanged);

        // Once the template holds the added lines (pulled into the repository), the workspace is the template again.
        File.WriteAllText(ours, "# ronplay\r\n\r\n## build\r\n- new tip\r\n- second tip\r\n- my tip\r\n\r\n## the person's lessons\r\n- learn: Market early\r\n");
        WorkspaceWriter.Write(template, ws, v);
        Assert.Equal(File.ReadAllText(ours), File.ReadAllText(mine));
    }

    [Fact]
    public void Merged_file_without_a_base_keeps_every_line_the_template_lacks()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        RenderValues v = Values(dir.Root, ws);
        string ours = Path.Combine(template, "ronplay.md"), mine = Path.Combine(ws, "ronplay.md");
        File.WriteAllText(ours, "## build\r\n- tip\r\n\r\n## the person's lessons\r\n");
        Directory.CreateDirectory(ws);      // a workspace from before merged files: ronplay.md was seeded, no base
        File.WriteAllText(mine, "## build\r\n- tip\r\n\r\n## the person's lessons\r\n- learn: one Tower per city\r\n");

        WorkspaceWriter.Write(template, ws, v);

        Assert.Equal("## build\r\n- tip\r\n\r\n## the person's lessons\r\n- learn: one Tower per city\r\n", File.ReadAllText(mine));
        Assert.True(File.Exists(Path.Combine(ws, ".rvdbg", "base", "ronplay.md")));
    }

    [Fact]
    public void A_path_both_merged_and_seeded_is_refused()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        string manifest = Path.Combine(template, "manifest.json");
        File.WriteAllText(manifest, File.ReadAllText(manifest).Replace("\"reports/README.md\"", "\"reports/README.md\", \"ronplay.md\""));

        Assert.Throws<InvalidDataException>(() => WorkspaceWriter.Write(template, ws, Values(dir.Root, ws)));
    }

    [Fact]
    public void Renders_paths_with_spaces_and_unicode()
    {
        using var dir = new TempDir();
        string root = dir.Folder(Path.Combine("Zoë", "My Docs"));
        string ws = Path.Combine(root, "RoN-RV-Debugger");
        string engine = Directory.CreateDirectory(Path.Combine(root, "Spiele Engine")).FullName;
        File.WriteAllText(Path.Combine(engine, "rondbg.py"), FakeRondbg);
        var v = new RenderValues(FakeEngine.Python, engine, Path.Combine(root, "state"), ws, "0.1.0", "haiku");

        WorkspaceWriter.Write(Template, ws, v);
        SessionFiles.Render(Template, Path.Combine(root, "home"), v, resume: false);

        JsonElement server = McpServer(ws);
        Assert.Equal(engine + "\\mcp_server.py", Strings(server.GetProperty("args"))[2]);
        Assert.Equal(v.State, server.GetProperty("env").GetProperty("RVDBG_STATE").GetString());
        JsonElement session = TestJson.Parse(File.ReadAllText(SessionFiles.Settings(Path.Combine(root, "home"))));
        JsonElement hook = session.GetProperty("hooks").GetProperty("Notification")[0].GetProperty("hooks")[0];
        Assert.Equal(v.Python, hook.GetProperty("command").GetString());
        Assert.Equal(engine + "\\rondbg.py", Strings(hook.GetProperty("args"))[2]);

        (int code, string output) = RunCmd(ws, "--help");
        Assert.True(code == 0, $"rvdbg.cmd --help exited {code}: {output}");
        Assert.Contains("usage: rondbg", output);

        JsonElement seen = RunState(ws);
        Assert.Equal(v.State, seen.GetProperty("state").GetString());
        Assert.Equal("1", seen.GetProperty("app").GetString());
    }

    [Fact]
    public void Cmd_values_double_percent()
    {
        using var dir = new TempDir();
        string root = dir.Folder("a%b");
        string ws = Path.Combine(root, "RoN-RV-Debugger"), state = Path.Combine(root, "state");
        string engine = Directory.CreateDirectory(Path.Combine(root, "engine 100%")).FullName;
        File.WriteAllText(Path.Combine(engine, "rondbg.py"), FakeRondbg);
        var v = new RenderValues(FakeEngine.Python, engine, state, ws, "0.1.0", "haiku");

        WorkspaceWriter.Write(Template, ws, v);

        string cmd = File.ReadAllText(Path.Combine(ws, "rvdbg.cmd"));
        Assert.Contains($"set \"RVDBG_STATE={state.Replace("%", "%%")}\"", cmd);
        Assert.Contains($"\"{engine.Replace("%", "%%")}\\rondbg.py\"", cmd);
        string mcp = File.ReadAllText(Path.Combine(ws, ".mcp.json"));
        Assert.DoesNotContain("%%", mcp);
        Assert.Equal(state, McpServer(ws).GetProperty("env").GetProperty("RVDBG_STATE").GetString());

        JsonElement seen = RunState(ws);
        Assert.Equal(state, seen.GetProperty("state").GetString());
        Assert.Equal(new[] { "state", "x%y" }, Strings(seen.GetProperty("argv")));
    }

    [Fact]
    public void Inspect_tells_missing_ok_and_outdated()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        RenderValues v = Values(dir.Root, ws);
        Assert.Equal("missing", WorkspaceWriter.Inspect(template, ws, v));

        WorkspaceWriter.Write(template, ws, v);
        Assert.Equal("ok", WorkspaceWriter.Inspect(template, ws, v));

        // The person's edits do not make it outdated; a new engine path does (the files point at it).
        File.AppendAllText(Path.Combine(ws, "CLAUDE.md"), "mine\r\n");
        Assert.Equal("ok", WorkspaceWriter.Inspect(template, ws, v));
        Assert.Equal("outdated", WorkspaceWriter.Inspect(template, ws, v with { Engine = dir.PathOf("engine2") }));

        File.Delete(Path.Combine(ws, ".claude", "agents", "ron-eyes.md"));
        Assert.Equal("outdated", WorkspaceWriter.Inspect(template, ws, v));
        WorkspaceWriter.Write(template, ws, v);
        Assert.Equal("ok", WorkspaceWriter.Inspect(template, ws, v));

        File.WriteAllText(Path.Combine(ws, ".rvdbg", "written.json"), "not json");
        Assert.Equal("missing", WorkspaceWriter.Inspect(template, ws, v));
    }

    [Fact]
    public void A_missing_template_file_writes_nothing()
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        File.Delete(Path.Combine(template, "revived.md"));

        Assert.Throws<FileNotFoundException>(() => WorkspaceWriter.Write(template, ws, Values(dir.Root, ws)));
        Assert.False(Directory.Exists(ws) && Directory.EnumerateFileSystemEntries(ws).Any(), "nothing is written");
    }

    [Theory]
    [InlineData("../outside.md")]
    [InlineData("C:/Windows/evil.md")]
    [InlineData("a/../../b.md")]
    public void Manifest_paths_must_stay_inside(string path)
    {
        using var dir = new TempDir();
        string template = CopyTemplate(dir), ws = dir.PathOf("ws");
        string manifest = Path.Combine(template, "manifest.json");
        File.WriteAllText(manifest, File.ReadAllText(manifest).Replace("\"revived.md\"", JsonSerializer.Serialize(path)));

        Assert.Throws<InvalidDataException>(() => WorkspaceWriter.Write(template, ws, Values(dir.Root, ws)));
    }

    private static RenderValues Values(string root, string ws, string python = @"C:\Python314\python.exe") =>
        new(python, Path.Combine(root, "engine"), Path.Combine(root, "state"), ws, "0.1.0", "haiku");

    private static string CopyTemplate(TempDir dir)
    {
        string copy = dir.PathOf("agent");
        foreach (string file in Directory.EnumerateFiles(Template, "*", SearchOption.AllDirectories))
        {
            string target = Path.Combine(copy, Path.GetRelativePath(Template, file));
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            File.Copy(file, target);
        }
        return copy;
    }

    private static void BumpVersion(string template, string version)
    {
        string manifest = Path.Combine(template, "manifest.json");
        // whatever version the template has now (agent/manifest.json), replaced by a later one
        string text = File.ReadAllText(manifest);
        string bumped = System.Text.RegularExpressions.Regex.Replace(text, "\"version\": \"[^\"]*\"", $"\"version\": \"{version}\"");
        Assert.NotEqual(text, bumped);
        File.WriteAllText(manifest, bumped);
    }

    private static JsonElement McpServer(string ws) =>
        TestJson.Parse(File.ReadAllText(Path.Combine(ws, ".mcp.json"), Encoding.UTF8)).GetProperty("mcpServers").GetProperty("rvdbg");

    private static JsonElement Written(string ws) =>
        TestJson.Parse(File.ReadAllText(Path.Combine(ws, ".rvdbg", "written.json"), Encoding.UTF8));

    private static string[] Strings(JsonElement array) => [.. array.EnumerateArray().Select(e => e.GetString()!)];

    private static string Sha256(string file) => Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(file)));

    private static JsonElement RunState(string ws)
    {
        (int code, string output) = RunCmd(ws, "state x%y");
        Assert.True(code == 0, $"rvdbg.cmd state exited {code}: {output}");
        return TestJson.Parse(output.Trim().Split('\n').Last());
    }

    /// <summary>
    /// Runs rvdbg.cmd from the workspace as the agent does (.\rvdbg.cmd ...; the explicit folder works with
    /// NoDefaultCurrentDirectoryInExePath set too) and returns its exit code and output.
    /// </summary>
    private static (int Code, string Output) RunCmd(string ws, string arguments)
    {
        var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"))
        {
            Arguments = $"/d /s /c \".\\rvdbg.cmd {arguments}\"",
            WorkingDirectory = ws,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        using Process process = Process.Start(start)!;
        process.StandardInput.Close();
        Task<string> output = process.StandardOutput.ReadToEndAsync(), error = process.StandardError.ReadToEndAsync();
        if (!process.WaitForExit(TimeSpan.FromSeconds(30)))
        {
            process.Kill(entireProcessTree: true);
            Assert.Fail("rvdbg.cmd did not finish within 30 s.");
        }
        return (process.ExitCode, output.Result + error.Result);
    }
}
