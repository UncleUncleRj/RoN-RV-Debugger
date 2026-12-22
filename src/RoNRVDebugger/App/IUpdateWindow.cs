namespace RoNRVDebugger;

/// <summary>What applying an update needs of the window; both may be called from any thread.</summary>
internal interface IUpdateWindow
{
    /// <summary>The question closing by hand asks (a game runs?); false keeps the program as it is.</summary>
    Task<bool> ConfirmCloseAsync();

    /// <summary>Closes the window as by hand, without asking; false when it is closed already.</summary>
    Task<bool> CloseAsync();
}
