namespace RoNRVDebugger;

/// <summary>The command line: RoN-RV-Debugger.exe [--home DIR] [--browser] [--port N] [--dev REPO] [--engine-http URL
/// [--engine-secret HEX] [--engine-state DIR]] [--verify-host].</summary>
internal sealed record Options
{
    public const string Usage =
        "Usage: RoN-RV-Debugger.exe [--home DIR] [--browser] [--port N] [--dev REPO]\n" +
        "                           [--engine-http URL [--engine-secret HEX] [--engine-state DIR]] [--verify-host]\n" +
        "  --home DIR         settings, logs, runtime and engine state (default %LOCALAPPDATA%\\RoN-RV-Debugger)\n" +
        "  --browser          serve the page to a browser instead of opening the window; Ctrl+C stops\n" +
        "  --port N           the local port (default: the first free one from 5280 to 5299; 0 = any free port)\n" +
        "  --dev REPO         run from a source folder: REPO\\engine, REPO\\ui, REPO\\agent and python.exe from PATH\n" +
        "  --engine-http URL  use an engine that already runs at this loopback URL instead of starting one\n" +
        "    --engine-secret HEX  that engine's HTTP secret (its RVDBG_HTTP_SECRET, 32 hex characters)\n" +
        "    --engine-state DIR   that engine's state folder (its port.json gives the TCP port and token)\n" +
        "  --verify-host      open the window, check that its page reaches this program, and exit 0 (ok) or 1";

    public string Home { get; init; } = DefaultHome();
    public bool Browser { get; init; }
    public int? Port { get; init; }
    public string? Dev { get; init; }
    public string? EngineHttp { get; init; }
    public string? EngineSecret { get; init; }
    public string? EngineState { get; init; }
    public bool VerifyHost { get; init; }

    /// <summary>Reads the arguments; anything unknown, repeated or out of range throws ArgumentException.</summary>
    public static Options Parse(IReadOnlyList<string> args)
    {
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var options = new Options();
        for (int i = 0; i < args.Count; i++)
        {
            string flag = args[i];
            if (!seen.Add(flag)) throw new ArgumentException($"{flag} is given twice.");
            options = flag switch
            {
                "--home" => options with { Home = FullPath(flag, Value(args, ref i)) },
                "--browser" => options with { Browser = true },
                "--port" => options with { Port = ParsePort(Value(args, ref i)) },
                "--dev" => options with { Dev = FullPath(flag, Value(args, ref i)) },
                "--engine-http" => options with { EngineHttp = LoopbackHttp(Value(args, ref i)) },
                "--engine-secret" => options with { EngineSecret = Secret(Value(args, ref i)) },
                "--engine-state" => options with { EngineState = FullPath(flag, Value(args, ref i)) },
                "--verify-host" => options with { VerifyHost = true },
                _ => throw new ArgumentException($"Unknown argument: {flag}")
            };
        }
        if (options.Browser && options.VerifyHost)
            throw new ArgumentException("--verify-host checks the window, so it cannot go with --browser.");
        if (options.EngineHttp is null && (options.EngineSecret is not null || options.EngineState is not null))
            throw new ArgumentException("--engine-secret and --engine-state describe the engine of --engine-http; give that too.");
        return options;
    }

    private static string DefaultHome()
    {
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (local.Length == 0) throw new ArgumentException("This account has no %LOCALAPPDATA% folder; start with --home DIR.");
        return Path.Combine(local, "RoN-RV-Debugger");
    }

    private static string Value(IReadOnlyList<string> args, ref int i)
    {
        string flag = args[i];
        if (i + 1 >= args.Count || args[i + 1].StartsWith("--", StringComparison.Ordinal))
            throw new ArgumentException($"{flag} needs a value.");
        return args[++i];
    }

    private static string FullPath(string flag, string value)
    {
        if (value.Trim().Length == 0) throw new ArgumentException($"{flag} needs a folder.");
        try { return Path.GetFullPath(value); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException)
        {
            throw new ArgumentException($"{flag}: \"{value}\" is not a usable folder path.", e);
        }
    }

    private static int ParsePort(string value)
    {
        if (!int.TryParse(value, out int port) || (port != 0 && port is < 1024 or > 65535))
            throw new ArgumentException("--port needs a port from 1024 to 65535 (or 0 for any free port).");
        return port;
    }

    private static string Secret(string value)
    {
        if (value.Length != 32 || !value.All(Uri.IsHexDigit))
            throw new ArgumentException("--engine-secret needs the engine's 32 hex character secret.");
        return value;
    }

    private static string LoopbackHttp(string value)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out Uri? uri) || uri.Scheme != Uri.UriSchemeHttp || !uri.IsLoopback)
            throw new ArgumentException("--engine-http needs an http:// URL on this PC, for example http://127.0.0.1:8765.");
        return value;
    }
}
