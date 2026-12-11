using System.Diagnostics;
using System.Security.Cryptography;

namespace RoNRVDebugger;

/// <summary>Everything one start of the engine needs: the command (C2's daemon command) and its app-mode environment.</summary>
internal sealed record EngineStartInfo
{
    public required string Python { get; init; }

    /// <summary>The engine folder: the working folder, and where daemon.py is.</summary>
    public required string EngineDir { get; init; }

    /// <summary>The script Python runs; null means &lt;engine&gt;\daemon.py (tests put a stand-in here).</summary>
    public string? DaemonScript { get; init; }

    public required string StateDir { get; init; }
    public required string GameDir { get; init; }
    public required string UserShots { get; init; }

    /// <summary>RVDBG_HTTP_PORT: 0 lets the engine pick a free port.</summary>
    public int HttpPort { get; init; }

    /// <summary>RVDBG_HTTP_SECRET, new for every start: 32 hex characters.</summary>
    public string Secret { get; init; } = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(16));

    public bool AutoPlay { get; init; } = true;

    /// <summary>
    /// RVDBG_TAKE_OVER: the person pressed Restart engine, so the engine may stop a standalone rondbg that runs a game
    /// to take the engine slot; at program start it stops only an idle one (devtools\rondbg\slot.py).
    /// </summary>
    public bool TakeOver { get; init; }

    /// <summary>RVDBG_ATLAS: online or bundled.</summary>
    public string Atlas { get; init; } = "online";

    public string Version { get; init; } = HostContext.Version;

    /// <summary>
    /// RVDBG_PROGRAM_STARTED: when this program started, in Unix seconds; the same for every engine start, so the agent
    /// readout counts the agent's tokens from the program's start, across Restart engine (devtools\rondbg\agentuse.py).
    /// </summary>
    public long ProgramStarted { get; init; } = ProgramStartSeconds;

    private static readonly long ProgramStartSeconds = ReadProgramStart();

    private static long ReadProgramStart()
    {
        try
        {
            using Process self = Process.GetCurrentProcess();
            return new DateTimeOffset(self.StartTime).ToUnixTimeSeconds();
        }
        catch (Exception e) when (e is InvalidOperationException or NotSupportedException
                                       or System.ComponentModel.Win32Exception)
        {
            return DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        }
    }

    /// <summary>How long the engine may take to write its port file.</summary>
    public TimeSpan StartTimeout { get; init; } = TimeSpan.FromSeconds(60);

    /// <summary>More variables for the child (tests).</summary>
    public IReadOnlyDictionary<string, string>? ExtraEnvironment { get; init; }

    public string Script => DaemonScript ?? Path.Combine(EngineDir, "daemon.py");

    public string TempDir => Path.Combine(StateDir, "tmp");

    /// <summary>The saved settings' start: the runtime's Python and engine, the context's folders, the settings' game.</summary>
    public static EngineStartInfo FromSettings(HostContext ctx) => new()
    {
        Python = ctx.Runtime.Python,
        EngineDir = ctx.Runtime.Engine,
        StateDir = ctx.StateDir,
        GameDir = ctx.Settings.GameDir
            ?? throw new InvalidOperationException("The settings name no game folder: run setup again."),
        UserShots = ctx.ShotsDir,
        AutoPlay = ctx.Settings.AutoPlay
    };

    /// <summary>The app-mode variables (contract C2), set over the program's own environment.</summary>
    public IReadOnlyDictionary<string, string> Environment()
    {
        var env = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["RVDBG_APP"] = "1",
            ["RVDBG_STATE"] = StateDir,
            ["RON_DIR"] = GameDir,
            ["RVDBG_HTTP_PORT"] = HttpPort.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["RVDBG_HTTP_SECRET"] = Secret,
            ["RVDBG_AUTO_PLAY"] = AutoPlay ? "1" : "0",
            ["RVDBG_TAKE_OVER"] = TakeOver ? "1" : "0",
            ["RVDBG_ATLAS"] = Atlas,
            ["RVDBG_USER_SHOTS"] = UserShots,
            ["RVDBG_VERSION"] = Version,
            ["RVDBG_PROGRAM_STARTED"] = ProgramStarted.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["TEMP"] = TempDir,
            ["TMP"] = TempDir
        };
        foreach (var (name, value) in ExtraEnvironment ?? new Dictionary<string, string>()) env[name] = value;
        return env;
    }
}
