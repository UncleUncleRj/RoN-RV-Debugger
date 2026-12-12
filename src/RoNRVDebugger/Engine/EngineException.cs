namespace RoNRVDebugger;

/// <summary>The engine refused a request, gave an error, or could not be reached; the message says which.</summary>
internal sealed class EngineException(string message, Exception? inner = null) : Exception(message, inner);
