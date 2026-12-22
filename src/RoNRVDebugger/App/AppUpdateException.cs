namespace RoNRVDebugger;

/// <summary>The update's download or swap failed; the message says why, for the person.</summary>
internal sealed class AppUpdateException(string message, Exception? inner = null) : Exception(message, inner)
{
    /// <summary>Every failure to apply an update starts with this.</summary>
    public const string Prefix = "RoN-RV-Debugger could not be updated: ";

    /// <summary>The exe's path was left without the program: nothing more may be tried in this run.</summary>
    public bool Final { get; init; }
}
