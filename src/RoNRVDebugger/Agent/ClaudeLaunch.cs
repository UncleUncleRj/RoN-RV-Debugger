using System.Text;

namespace RoNRVDebugger;

/// <summary>
/// Builds Claude Code's command line and environment. The session keeps the person's Claude Code login (no second
/// sign-in) but, unless they use their own setup too, loads only the workspace's settings, our MCP server and our
/// instructions, so the agent behaves the same on every PC.
/// </summary>
internal static class ClaudeLaunch
{
    public const string SessionName = "RoN-RV-Debugger";

    /// <summary>
    /// The model of the setting's earlier value "default": Claude Code's alias for its latest Opus, as the "opus"
    /// choice. Every launch passes --model, so the person's own Claude Code default model never applies.
    /// </summary>
    public const string LegacyDefaultModel = "opus";

    /// <summary>The model a launch names for the agentModel setting <paramref name="setting"/>.</summary>
    public static string ModelAlias(string setting) => setting == "default" ? LegacyDefaultModel : setting;

    /// <summary>The agent's effort, the same on every launch and with every model.</summary>
    public const string Effort = "medium";

    /// <summary>
    /// The launch: the isolation flags unless OwnSetup, our MCP config and settings, the session name, --model (the
    /// setting, or <see cref="LegacyDefaultModel"/> for "default"), --effort <see cref="Effort"/>, --continue on resume, and the first prompt from &lt;home&gt;\claude\kickstart.txt (render it first with
    /// <see cref="SessionFiles.Render"/>). A .cmd or .bat Claude Code runs through cmd.exe.
    /// </summary>
    public static LaunchSpec Build(LaunchOptions options)
    {
        string kickstart = SessionFiles.Kickstart(options.Home);
        string prompt;
        try { prompt = File.ReadAllText(kickstart, Encoding.UTF8).TrimEnd('\r', '\n'); }
        catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new FileNotFoundException($"The first prompt is missing: {kickstart}. Render the session files first.", kickstart, e);
        }

        var args = new List<string>();
        if (!options.OwnSetup) args.AddRange(["--setting-sources", "project,local", "--strict-mcp-config"]);
        args.AddRange(["--mcp-config", SessionFiles.McpConfig(options.Home), "--settings", SessionFiles.Settings(options.Home), "--name", SessionName]);
        args.AddRange(["--model", ModelAlias(options.Model), "--effort", Effort]);
        if (options.Resume) args.Add("--continue");
        args.Add(prompt);

        var env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            // The session's Notification hook runs the engine's rondbg.py, which finds the engine through these.
            ["RVDBG_APP"] = "1",
            ["RVDBG_STATE"] = options.State,
            ["RVDBG_VERSION"] = options.Version,
            // The engine's play command starts each stand-alone player with this same Claude Code.
            ["RVDBG_CLAUDE"] = options.ClaudePath,
            // Claude Code refuses to start inside another Claude Code session; a host started from one would pass it on.
            ["CLAUDECODE"] = ""
        };
        if (!options.OwnSetup)
        {
            env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1";
            env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false";
        }
        return ForProgram(options.ClaudePath, args, env, options.Workspace);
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
