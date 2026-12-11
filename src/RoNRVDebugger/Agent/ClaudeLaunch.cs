using System.Text;

namespace RoNRVDebugger;

/// <summary>Builds Claude Code's command line and environment (C10, design §8 "Their login, our settings").</summary>
internal static class ClaudeLaunch
{
    public const string SessionName = "RoN-RV-Debugger";

    /// <summary>
    /// The model the agent runs on when the setting is "default": Claude Code's alias for its latest Opus (owner,
    /// 2026-12-11, with the leaner player of 0.7.25: "switch opus 5.5 back on"). 0.7.23-0.7.24 used Haiku; before
    /// 0.7.23 "default" passed no --model, so the person's own Claude Code default applied.
    /// </summary>
    public const string DefaultModel = "opus";

    /// <summary>The agent's effort, every launch (owner, 2026-12-11: "Make sure it's set for normal / medium thinking").</summary>
    public const string Effort = "medium";

    /// <summary>
    /// The launch: the isolation flags unless OwnSetup, our MCP config and settings, the session name, --model (the
    /// setting, or <see cref="DefaultModel"/> for "default"), --effort <see cref="Effort"/>, --continue on resume, and the first prompt from &lt;home&gt;\claude\kickstart.txt (render it first with
    /// <see cref="SessionFiles.Render"/>). A .cmd or .bat Claude Code runs through cmd.exe.
    /// </summary>
    public static LaunchSpec Build(LaunchOptions o)
    {
        string kickstart = SessionFiles.Kickstart(o.Home);
        string prompt;
        try { prompt = File.ReadAllText(kickstart, Encoding.UTF8).TrimEnd('\r', '\n'); }
        catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new FileNotFoundException($"The first prompt is missing: {kickstart}. Render the session files first.", kickstart, e);
        }

        var args = new List<string>();
        if (!o.OwnSetup) args.AddRange(["--setting-sources", "project,local", "--strict-mcp-config"]);
        args.AddRange(["--mcp-config", SessionFiles.McpConfig(o.Home), "--settings", SessionFiles.Settings(o.Home), "--name", SessionName]);
        args.AddRange(["--model", o.Model == "default" ? DefaultModel : o.Model, "--effort", Effort]);
        if (o.Resume) args.Add("--continue");
        args.Add(prompt);

        var env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            // The session's Notification hook runs the engine's rondbg.py, which finds the engine through these (ruling R8).
            ["RVDBG_APP"] = "1",
            ["RVDBG_STATE"] = o.State,
            ["RVDBG_VERSION"] = o.Version,
            // Claude Code refuses to start inside another Claude Code session; a host started from one would pass it on.
            ["CLAUDECODE"] = ""
        };
        if (!o.OwnSetup)
        {
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1";
            env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false";
        }
        return ForProgram(o.ClaudePath, args, env, o.Workspace);
    }

    /// <summary>
    /// A program with arguments. A .cmd or .bat file cannot be started by CreateProcess on its own: it becomes
    /// %ComSpec% /d /s /c "&lt;command&gt;", escaped for cmd.exe and, because the batch file passes %* through cmd.exe
    /// again, escaped twice (the way cross-spawn does it for npm shims).
    /// </summary>
    public static LaunchSpec ForProgram(string program, IReadOnlyList<string> args, IReadOnlyDictionary<string, string> env, string workingDirectory)
    {
        string extension = Path.GetExtension(program);
        if (!extension.Equals(".cmd", StringComparison.OrdinalIgnoreCase) && !extension.Equals(".bat", StringComparison.OrdinalIgnoreCase))
            return new LaunchSpec(program, args, env, workingDirectory);

        // cmd.exe ends a command at a line break, so a prompt can only be one line there.
        IEnumerable<string> oneLine = args.Select(arg => arg.ReplaceLineEndings(" "));
        string command = string.Join(' ', [CommandLines.CmdEscape(program), .. oneLine.Select(arg => CommandLines.CmdEscape(CommandLines.QuoteAlways(arg), twice: true))]);
        string whole = $"\"{command}\"";
        string comspec = Environment.GetEnvironmentVariable("ComSpec") is { Length: > 0 } set && Path.IsPathFullyQualified(set)
            ? set
            : Path.Combine(Environment.SystemDirectory, "cmd.exe");
        return new LaunchSpec(comspec, ["/d", "/s", "/c", whole], env, workingDirectory) { Arguments = $"/d /s /c {whole}" };
    }
}
