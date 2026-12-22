namespace RoNRVDebugger;

/// <summary>The update's download or swap failed; the message says why, for the person.</summary>
internal sealed class AppUpdateException(string message, Exception? inner = null) : Exception(message, inner);
