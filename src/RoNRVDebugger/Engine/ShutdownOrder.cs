namespace RoNRVDebugger;

/// <summary>
/// How the program closes (window close, or Ctrl+C with --browser):
/// 1. when the engine's status names a game, ask "A game is running. End it and close RoN-RV-Debugger?"; No cancels;
/// 2. stop the terminal session;
/// 3. stop the engine (its shutdown ends the game and puts the person's settings back);
/// 4. the program exits.
/// Step 1 is <see cref="Confirm"/>, on the caller's thread (it owns the question box); steps 2 and 3 are
/// <see cref="StopAsync"/>, which runs once however often it is called. When Windows ends the session (logoff, shutdown,
/// an update's restart) nobody is asked: <see cref="EndSessionAsync"/> stops the engine first, quickly
/// (<paramref name="stopEngineQuick"/>), so the settings are back before Windows ends the process, then the terminal.
/// </summary>
internal sealed class ShutdownOrder(Func<Task<bool>> gameRunning, Func<string, bool> ask, Func<Task> stopTerminal, Func<Task> stopEngine,
    Func<Task>? stopEngineQuick = null)
{
    public const string Question = "A game is running. End it and close RoN-RV-Debugger?";

    private readonly object gate = new();
    private Task? stopping;

    /// <summary>Step 1: true when the program may close (no game, or the person said Yes).</summary>
    public bool Confirm()
    {
        bool game;
        try
        {
            // Off this thread: the caller may be the window's, whose synchronization context waits for this call.
            game = Task.Run(gameRunning).GetAwaiter().GetResult();
        }
        catch (Exception e)
        {
            HostLog.Write($"Asking whether a game runs failed: {e.Message}");
            game = false;
        }
        if (!game) return true;
        bool yes = ask(Question);
        HostLog.Write(yes ? "Closing: the person chose to end the game." : "Closing cancelled: the game goes on.");
        return yes;
    }

    /// <summary>Steps 2 and 3, once: the terminal, then the engine; a failing step does not keep the next from running.</summary>
    public Task StopAsync()
    {
        lock (gate) return stopping ??= Task.Run(StopOnceAsync); // off the caller's thread and lock
    }

    /// <summary>
    /// The session ends: the engine (its quick stop), then the terminal; once, and the stop already under way when one is.
    /// </summary>
    public Task EndSessionAsync()
    {
        lock (gate) return stopping ??= Task.Run(EndSessionOnceAsync);
    }

    /// <summary>All the steps: false when the person cancelled.</summary>
    public async Task<bool> RunAsync()
    {
        if (!Confirm()) return false;
        await StopAsync().ConfigureAwait(false);
        return true;
    }

    private async Task EndSessionOnceAsync()
    {
        HostLog.Write("The session ends: running the shutdown order (engine first).");
        try { await (stopEngineQuick ?? stopEngine)().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the engine failed: {e.Message}"); }
        try { await stopTerminal().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the terminal session failed: {e.Message}"); }
        HostLog.Write("The session ends: the shutdown order ran.");
    }

    private async Task StopOnceAsync()
    {
        try { await stopTerminal().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the terminal session failed: {e.Message}"); }
        try { await stopEngine().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the engine failed: {e.Message}"); }
    }
}
