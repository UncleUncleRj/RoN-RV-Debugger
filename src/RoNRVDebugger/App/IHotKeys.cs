namespace RoNRVDebugger;

/// <summary>
/// The window's side of the mark keys: RegisterHotKey on the window's own thread (it binds to that thread's window), one
/// chord per id (<see cref="MarkKeyService.HotKeyId"/>, <see cref="MarkKeyService.SevereHotKeyId"/>).
/// </summary>
internal interface IHotKeys
{
    /// <summary>Registers the chord (MOD_* including MOD_NOREPEAT, virtual key) as <paramref name="id"/>; null when Windows took it, else why not.</summary>
    Task<string?> RegisterAsync(int id, uint mods, uint vk);

    /// <summary>Lets go of id's chord (nothing when none is registered).</summary>
    Task UnregisterAsync(int id);
}
