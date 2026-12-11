namespace RoNRVDebugger;

/// <summary>Where the engine's HTTP server is, and the secret every request to it carries as X-Rvdbg-Secret (C2).</summary>
internal sealed record EngineHttpTarget(Uri BaseAddress, string? Secret);
