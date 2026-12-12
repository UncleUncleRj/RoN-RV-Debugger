namespace RoNRVDebugger;

/// <summary>
/// Setup's Done would restart the engine for another game folder while it runs a game: the page asks the person first
/// (HTTP 409 {"error","game_running":true}); nothing is saved.
/// </summary>
internal sealed class SetupGameRunningException() : InvalidOperationException(Question)
{
    public const string Question = "A game is running. End it and use the new game folder?";
}
