namespace RoNRVDebugger;

/// <summary>A Claude Code found on this PC. <see cref="FoundBy"/> is setting, path, local-bin, winget or npm.</summary>
internal sealed record ClaudeInfo(string Path, string? Version, string FoundBy);
