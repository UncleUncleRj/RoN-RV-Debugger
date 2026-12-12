namespace RoNRVDebugger;

/// <summary>What one Claude Code start needs. <see cref="Model"/> is a value of the agentModel setting.</summary>
internal sealed record LaunchOptions(string ClaudePath, string Home, string Workspace, string State, string Version)
{
    public string Model { get; init; } = "default";
    public bool Resume { get; init; }

    /// <summary>"Use my own Claude Code setup too": the person's user settings, MCP servers, memory and connectors load as well.</summary>
    public bool OwnSetup { get; init; }
}
