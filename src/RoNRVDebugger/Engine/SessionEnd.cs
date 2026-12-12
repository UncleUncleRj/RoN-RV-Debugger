namespace RoNRVDebugger;

/// <summary>
/// A logoff, shutdown or update restart while the program runs. Windows asks first (WM_QUERYENDSESSION): <see cref="Query"/>
/// says whether a game runs, and the window then registers <see cref="Reason"/> as its shutdown-block reason, so Windows
/// shows why it waits. When the session really ends (WM_ENDSESSION), <see cref="End"/> runs the shutdown order's session
/// path before the window returns, since Windows ends the process right after: the engine end-tasks the game and puts the
/// game's settings back.
/// </summary>
internal sealed class SessionEnd(Func<Task<bool>> gameRunning, Func<Task> endSession)
{
    public const string Reason = "Ending the game and putting its settings back";

    /// <summary>How long the question may hold the window: Windows waits about 5 s for its answer.</summary>
    public static readonly TimeSpan QueryWait = TimeSpan.FromSeconds(2.5);

    /// <summary>How long the end may hold the window: the engine's quick stop, with room.</summary>
    public static readonly TimeSpan EndWait = EngineHost.SessionEndGrace + TimeSpan.FromSeconds(5);

    /// <summary>WM_QUERYENDSESSION: true when a game runs (the session may still end; the program never refuses it).</summary>
    public bool Query()
    {
        bool game;
        try
        {
            // Off this thread: the caller is the window's, whose synchronization context would wait for this call.
            Task<bool> asking = Task.Run(gameRunning);
            game = asking.Wait(QueryWait) && asking.Result;
        }
        catch (Exception e)
        {
            HostLog.Write($"Asking whether a game runs at session end failed: {e.Message}");
            game = false;
        }
        HostLog.Write(game ? "Windows is ending the session with a game running: holding it to end the game."
            : "Windows is ending the session; no game runs.");
        return game;
    }

    /// <summary>WM_ENDSESSION (the session ends): the shutdown order, waited for at most <see cref="EndWait"/>.</summary>
    public void End()
    {
        try
        {
            if (!Task.Run(endSession).Wait(EndWait))
                HostLog.Write($"The shutdown order did not finish within {EndWait.TotalSeconds:0} s of the session's end.");
        }
        catch (Exception e)
        {
            HostLog.Write($"The shutdown order at session end failed: {e}");
        }
    }
}
