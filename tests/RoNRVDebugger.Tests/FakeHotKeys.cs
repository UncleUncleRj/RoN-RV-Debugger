namespace RoNRVDebugger.Tests;

/// <summary>The window's side of the mark keys, recorded: what was registered under which id, and what Windows answers.</summary>
internal sealed class FakeHotKeys : IHotKeys
{
    public List<(int Id, uint Mods, uint Vk)> All { get; } = [];
    public List<int> UnregisteredIds { get; } = [];

    /// <summary>The mark key's registrations (id "RP").</summary>
    public List<(uint Mods, uint Vk)> Registered => All.Where(r => r.Id == MarkKeyService.HotKeyId).Select(r => (r.Mods, r.Vk)).ToList();

    /// <summary>How often the mark key was let go.</summary>
    public int Unregistered => UnregisteredIds.Count(id => id == MarkKeyService.HotKeyId);

    /// <summary>What the next registrations answer (null = Windows took the chord).</summary>
    public string? Refusal { get; set; }

    /// <summary>Only these ids are refused (null: <see cref="Refusal"/> applies to every id).</summary>
    public HashSet<int>? RefuseOnly { get; set; }

    public Task<string?> RegisterAsync(int id, uint mods, uint vk)
    {
        All.Add((id, mods, vk));
        return Task.FromResult(RefuseOnly is null || RefuseOnly.Contains(id) ? Refusal : null);
    }

    public Task UnregisterAsync(int id)
    {
        UnregisteredIds.Add(id);
        return Task.CompletedTask;
    }
}
