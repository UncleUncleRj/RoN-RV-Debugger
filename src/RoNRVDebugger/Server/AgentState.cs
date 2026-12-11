namespace RoNRVDebugger;

/// <summary>The terminal session (C8): state none|starting|running|exited, kind agent|installer, mode isolated|own.</summary>
internal sealed record AgentState(string State, int? Pid, string? StartedAt, int? ExitCode, string? Kind, string Mode, AgentClaude? Claude)
{
    public static AgentState None(string mode) => new("none", null, null, null, null, mode, null);
}
