namespace RoNRVDebugger;

/// <summary>Starting a terminal session while one runs (C8 allows one at a time).</summary>
internal sealed class TerminalBusyException() : InvalidOperationException("a terminal session is running");
