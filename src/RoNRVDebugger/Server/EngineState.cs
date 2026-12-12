namespace RoNRVDebugger;

/// <summary>The engine as GET /host/info reports it: state stopped|starting|running|failed, and the error when failed.</summary>
internal sealed record EngineState(string State, string? Error)
{
    public static readonly EngineState Stopped = new("stopped", null);
}
