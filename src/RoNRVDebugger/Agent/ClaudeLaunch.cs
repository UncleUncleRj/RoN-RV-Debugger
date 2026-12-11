using System.Text;
using System.Text.RegularExpressions;

namespace RoNRVDebugger;

/// <summary>
/// A program to start in the terminal (C10). <see cref="CommandLine"/> is what CreateProcess gets: the quoted program, then
/// <see cref="Arguments"/>. In <see cref="Env"/>, which is added to the host's environment, an empty value removes that variable.
/// </summary>
internal sealed record LaunchSpec(string FileName, IReadOnlyList<string> Args, IReadOnlyDictionary<string, string> Env, string WorkingDirectory)
{
    /// <summary>
    /// The arguments as one string: by default each one quoted for CommandLineToArgvW; a cmd.exe wrapper sets its own.
    /// A copy made with "with" keeps it, so set it again when the arguments change.
    /// </summary>
    public string Arguments { get; init; } = CommandLines.JoinArguments(Args);

    /// <summary>The whole command line, quoted per CommandLineToArgvW.</summary>
    public string CommandLine => Arguments.Length == 0 ? $"\"{FileName}\"" : $"\"{FileName}\" {Arguments}";
}

/// <summary>What one Claude Code start needs. <see cref="Model"/> is an agentModel value (C6).</summary>
internal sealed record LaunchOptions(string ClaudePath, string Home, string Workspace, string State, string Version)
{
    public string Model { get; init; } = "default";
    public bool Resume { get; init; }

    /// <summary>"Use my own Claude Code setup too": the person's user settings, MCP servers, memory and connectors load as well.</summary>
    public bool OwnSetup { get; init; }
}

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

/// <summary>Command-line quoting for CommandLineToArgvW (and the C runtime) and for cmd.exe.</summary>
internal static partial class CommandLines
{
    /// <summary>
    /// The arguments, each quoted when it needs it, separated by spaces. (The program goes first in double quotes as it is:
    /// CommandLineToArgvW reads the program name up to the next quote, with no escapes, and a path has no quotes.)
    /// </summary>
    public static string JoinArguments(IEnumerable<string> args) => string.Join(' ', args.Select(Quote));

    /// <summary>One argument as CommandLineToArgvW reads it back: as it is when it has no space, tab, newline or quote.</summary>
    public static string Quote(string arg) =>
        arg.Length > 0 && arg.IndexOfAny([' ', '\t', '\n', '\v', '"']) < 0 ? arg : QuoteAlways(arg);

    /// <summary>One argument in double quotes: backslashes before a quote (or the closing quote) doubled, quotes escaped.</summary>
    public static string QuoteAlways(string arg)
    {
        var quoted = new StringBuilder(arg.Length + 2);
        quoted.Append('"');
        int backslashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\')
            {
                backslashes++;
                continue;
            }
            if (c == '"')
            {
                quoted.Append('\\', backslashes * 2 + 1).Append('"');
            }
            else
            {
                quoted.Append('\\', backslashes).Append(c);
            }
            backslashes = 0;
        }
        quoted.Append('\\', backslashes * 2).Append('"');
        return quoted.ToString();
    }

    /// <summary>A caret before each character cmd.exe treats specially (twice: the caret survives one more cmd.exe pass).</summary>
    public static string CmdEscape(string text, bool twice = false)
    {
        string once = CmdMeta().Replace(text, "^$1");
        return twice ? CmdMeta().Replace(once, "^$1") : once;
    }

    [GeneratedRegex(@"([()\][%!^""`<>&|;, *?])")]
    private static partial Regex CmdMeta();
}
