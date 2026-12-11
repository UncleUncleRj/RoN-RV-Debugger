using System.Text;
using System.Text.RegularExpressions;

namespace RoNRVDebugger;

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
