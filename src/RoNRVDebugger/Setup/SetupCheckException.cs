namespace RoNRVDebugger;

/// <summary>setup_check.py gave no usable answer (HTTP 500).</summary>
internal sealed class SetupCheckException(string message) : Exception(message);
