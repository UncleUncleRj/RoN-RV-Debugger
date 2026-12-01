using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;

namespace RoNRVDebugger;

/// <summary>A Claude Code found on this PC. <see cref="FoundBy"/> is setting, path, local-bin, winget or npm.</summary>
internal sealed record ClaudeInfo(string Path, string? Version, string FoundBy);

/// <summary>
/// Where to look for Claude Code: the claudePath setting, the PATH folders and the three profile folders. Tests make a fake
/// PC from these; <see cref="RunVersion"/> runs "&lt;path&gt; --version" and returns its output (null when it fails).
/// </summary>
internal sealed record DetectEnv(string? SettingPath, IReadOnlyList<string> PathDirs, string? UserProfile, string? LocalAppData, string? AppData)
{
    public Func<string, string?> RunVersion { get; init; } = ClaudeCode.RunVersion;

    /// <summary>This PC, as the host process sees it.</summary>
    public static DetectEnv FromSystem(string? settingPath) => new(
        settingPath,
        [.. (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';').Select(dir => dir.Trim().Trim('"').Trim()).Where(dir => dir.Length > 0)],
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData));
}

/// <summary>Finds Claude Code (design §7 step 3) and gives the command that installs it.</summary>
internal static partial class ClaudeCode
{
    public const string InstallScript = "irm https://claude.ai/install.ps1 | iex";

    private static readonly TimeSpan VersionTimeout = TimeSpan.FromSeconds(20);

    /// <summary>
    /// The first Claude Code of: the setting (when that file exists); PATH, folder by folder, claude.exe before claude.cmd
    /// as cmd.exe would pick; %USERPROFILE%\.local\bin\claude.exe (the official installer); the WinGet links folder;
    /// %APPDATA%\npm\claude.cmd (npm). Null when there is none. The version is asked only of the one found.
    /// </summary>
    public static ClaudeInfo? Detect(DetectEnv env)
    {
        (string Path, string FoundBy)? found = Find(env);
        if (found is not { } hit) return null;
        return new ClaudeInfo(hit.Path, ParseVersion(env.RunVersion(hit.Path)), hit.FoundBy);
    }

    /// <summary>The version in "claude --version" output, such as 2.1.333 from "2.1.333 (Claude Code)"; null when there is none.</summary>
    public static string? ParseVersion(string? output)
    {
        if (output is null) return null;
        Match match = VersionNumber().Match(output);
        return match.Success ? match.Value : null;
    }

    /// <summary>Anthropic's official installer, run in the terminal pane: PowerShell with irm https://claude.ai/install.ps1 | iex.</summary>
    public static LaunchSpec InstallCommand()
    {
        string powershell = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe");
        return new LaunchSpec(powershell, ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", InstallScript],
            new Dictionary<string, string>(), Environment.GetFolderPath(Environment.SpecialFolder.UserProfile));
    }

    private static (string Path, string FoundBy)? Find(DetectEnv env)
    {
        if (env.SettingPath is { Length: > 0 } setting && Path.IsPathFullyQualified(setting) && File.Exists(setting))
            return (setting, "setting");
        foreach (string dir in env.PathDirs)
        {
            if (!Path.IsPathFullyQualified(dir)) continue;
            foreach (string name in new[] { "claude.exe", "claude.cmd" })
            {
                string candidate = Path.Combine(dir, name);
                if (File.Exists(candidate)) return (candidate, "path");
            }
        }
        (string? Root, string[] Parts, string FoundBy)[] places =
        [
            (env.UserProfile, [".local", "bin", "claude.exe"], "local-bin"),
            (env.LocalAppData, ["Microsoft", "WinGet", "Links", "claude.exe"], "winget"),
            (env.AppData, ["npm", "claude.cmd"], "npm")
        ];
        foreach ((string? root, string[] parts, string foundBy) in places)
        {
            if (string.IsNullOrEmpty(root) || !Path.IsPathFullyQualified(root)) continue;
            string candidate = Path.Combine([root, .. parts]);
            if (File.Exists(candidate)) return (candidate, foundBy);
        }
        return null;
    }

    /// <summary>Runs "&lt;path&gt; --version" with no window (through cmd.exe for a .cmd) and returns what it printed; null on failure.</summary>
    internal static string? RunVersion(string path)
    {
        LaunchSpec spec = ClaudeLaunch.ForProgram(path, ["--version"], new Dictionary<string, string>(), Path.GetTempPath());
        var start = new ProcessStartInfo(spec.FileName)
        {
            Arguments = spec.Arguments,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            WorkingDirectory = spec.WorkingDirectory
        };
        try
        {
            using Process process = Process.Start(start)!;
            process.StandardInput.Close();
            Task<string> output = process.StandardOutput.ReadToEndAsync();
            _ = process.StandardError.ReadToEndAsync();
            if (!process.WaitForExit(VersionTimeout))
            {
                process.Kill(entireProcessTree: true);
                HostLog.Write($"{path} --version did not answer within {VersionTimeout.TotalSeconds:0} s.");
                return null;
            }
            return output.Wait(TimeSpan.FromSeconds(5)) ? output.Result : null;
        }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException or IOException)
        {
            HostLog.Write($"{path} --version failed: {e.Message}");
            return null;
        }
    }

    [GeneratedRegex(@"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?")]
    private static partial Regex VersionNumber();
}
