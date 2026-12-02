namespace RoNRVDebugger;

/// <summary>
/// How the program closes (window close, or Ctrl+C with --browser):
/// 1. when the engine's status names a game, ask "A game is running. End it and close RoN-RV-Debugger?"; No cancels;
/// 2. stop the terminal session;
/// 3. stop the engine (its shutdown ends the game and puts the person's settings back);
/// 4. the program exits.
/// Step 1 is <see cref="Confirm"/>, on the caller's thread (it owns the question box); steps 2 and 3 are
/// <see cref="StopAsync"/>, which runs once however often it is called.
/// </summary>
internal sealed class ShutdownOrder(Func<Task<bool>> gameRunning, Func<string, bool> ask, Func<Task> stopTerminal, Func<Task> stopEngine)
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

    /// <summary>All the steps: false when the person cancelled.</summary>
    public async Task<bool> RunAsync()
    {
        if (!Confirm()) return false;
        await StopAsync().ConfigureAwait(false);
        return true;
    }

    private async Task StopOnceAsync()
    {
        try { await stopTerminal().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the terminal session failed: {e.Message}"); }
        try { await stopEngine().ConfigureAwait(false); }
        catch (Exception e) { HostLog.Write($"Stopping the engine failed: {e.Message}"); }
    }
}
