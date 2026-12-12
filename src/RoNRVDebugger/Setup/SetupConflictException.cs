namespace RoNRVDebugger;

/// <summary>A setup step that cannot run yet, or while another runs (HTTP 409).</summary>
internal sealed class SetupConflictException(string message) : InvalidOperationException(message);
