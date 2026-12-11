namespace RoNRVDebugger;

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
