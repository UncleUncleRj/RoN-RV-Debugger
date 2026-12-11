namespace RoNRVDebugger;

/// <summary>Starting a terminal session while one runs (only one runs at a time).</summary>
internal sealed class TerminalBusyException() : InvalidOperationException("a terminal session is running");
