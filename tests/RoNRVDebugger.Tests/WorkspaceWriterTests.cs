using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

public sealed class WorkspaceWriterTests
{
    /// <summary>The real agent template (C9) in the source tree; tests that change it work on a copy.</summary>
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
        string[] owned = Strings(manifest.GetProperty("owned")), seeded = Strings(manifest.GetProperty("seeded"));
        foreach (string file in owned.Concat(seeded))
            Assert.True(File.Exists(Path.Combine(ws, file)), $"{file} was not written");
        Assert.Equal(owned.Concat(seeded).Order(), report.Written.Order());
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
        Assert.Equal(owned.Concat(seeded).Order(), files.EnumerateObject().Select(f => f.Name).Order());
        foreach (string file in owned.Concat(seeded))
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
        string ronplay = Path.Combine(ws, "ronplay.md");
        string edited = File.ReadAllText(ronplay) + "- the army idles at 10:00 -> queue more barracks\r\n";
        File.WriteAllText(ronplay, edited);
        File.Delete(Path.Combine(ws, "reports", "README.md"));

        BumpVersion(template, "9.9.0");
        File.WriteAllText(Path.Combine(template, "ronplay.md"), "The new template's play notes.\r\n");
        WorkspaceReport report = WorkspaceWriter.Write(template, ws, v);

        Assert.Equal(edited, File.ReadAllText(ronplay));
        Assert.False(File.Exists(ronplay + ".new"));
        Assert.Contains("ronplay.md", report.Kept);
        Assert.True(File.Exists(Path.Combine(ws, "reports", "README.md")), "a missing seeded file is written again");
        Assert.Contains("reports/README.md", report.Written);
    }

    [Fact]
    public void Renders_paths_with_spaces_and_unicode()
    {
        using var dir = new TempDir();
        string root = dir.Folder(Path.Combine("Zoë", "My Docs"));
        string ws = Path.Combine(root, "RoN-RV-Debugger");
        string engine = Directory.CreateDirectory(Path.Combine(root, "Spiele Engine")).FullName;
        File.WriteAllText(Path.Combine(engine, "rondbg.py"), FakeRondbg);
        var v = new RenderValues(FakeEngine.Python, engine, Path.Combine(root, "state"), ws, "0.1.0");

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
        var v = new RenderValues(FakeEngine.Python, engine, state, ws, "0.1.0");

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
        new(python, Path.Combine(root, "engine"), Path.Combine(root, "state"), ws, "0.1.0");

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
