namespace RoNRVDebugger;

/// <summary>
/// The mark keys (docs/you-play.md "The mark key"; docs/debug-sessions.md "Severe problems"): on while a You match
/// runs. The mark key asks the engine for a mark (a screenshot and a "marked by you" line), the severe mark key for
/// the severe mark (an incident folder with a dump, and the agent's guess), each as the person's own action (_source
/// viewer), with a short sound when <see cref="Sound"/> is on.
/// </summary>
internal sealed class MarkKeyService(Func<IHotKeys?> hotKeys, Func<EngineClient?> engine, Action<uint> beep)
{
    /// <summary>RegisterHotKey's id for the mark key ("RP").</summary>
    public const int HotKeyId = 0x5250;

    /// <summary>RegisterHotKey's id for the severe mark key ("RS").</summary>
    public const int SevereHotKeyId = 0x5253;

    /// <summary>MessageBeep's MB_OK (the mark landed) and MB_ICONHAND (it did not).</summary>
    public const uint BeepOk = 0x0, BeepError = 0x10;

    private static readonly TimeSpan MarkTimeout = TimeSpan.FromSeconds(5);
    private readonly SemaphoreSlim changing = new(1, 1);

    public bool On { get; private set; }
    public string Key { get; private set; } = MarkKey.Default;
    public bool SevereOn { get; private set; }
    public string SevereKey { get; private set; } = MarkKey.SevereDefault;
    public bool Sound { get; private set; } = true;

    // the severe mark key was named by a caller (else it is the default, which gives way to a mark key on it)
    private bool severeChosen;

    /// <summary>
    /// Turns the mark keys on (<paramref name="key"/> and <paramref name="severeKey"/>, or the last ones) or off.
    /// ArgumentException when a key text is bad or both name the same chord. A severe mark key never named defaults to
    /// <see cref="MarkKey.SevereDefault"/>, or <see cref="MarkKey.SevereFallback"/> when the mark key is that chord (a
    /// person who picked it keeps it). Ok false when there is no window or Windows refuses the mark key (another
    /// program holds it); that key stays off then. The severe mark key is tried on its own: a refusal leaves it off and
    /// says why in SevereError.
    /// </summary>
    public async Task<MarkKeyResult> SetAsync(bool on, string? key, bool sound, string? severeKey = null)
    {
        (uint mods, uint vk) = MarkKey.Parse(key ?? Key);
        string name = MarkKey.Format(mods, vk);
        string severeText = severeKey ?? (severeChosen ? SevereKey
            : name == MarkKey.SevereDefault ? MarkKey.SevereFallback : MarkKey.SevereDefault);
        (uint severeMods, uint severeVk) = MarkKey.Parse(severeText);
        string severeName = MarkKey.Format(severeMods, severeVk);
        if (name == severeName)
            throw new ArgumentException($"The severe mark key {severeName} is the mark key too; pick another for one of them.");
        await changing.WaitAsync();
        try
        {
            Key = name;
            SevereKey = severeName;
            if (severeKey is not null) severeChosen = true;
            Sound = sound;
            IHotKeys? keys = hotKeys();
            if (On && keys is not null) await keys.UnregisterAsync(HotKeyId);
            if (SevereOn && keys is not null) await keys.UnregisterAsync(SevereHotKeyId);
            On = SevereOn = false;
            if (!on) return new MarkKeyResult(true, name, null, severeName);
            if (keys is null)
            {
                const string windowless = "The mark keys need the program's own window (they are not available with --browser).";
                return new MarkKeyResult(false, name, windowless, severeName, windowless);
            }
            string? error = null, severeError = null;
            if (await keys.RegisterAsync(HotKeyId, mods | MarkKey.ModNoRepeat, vk) is { } refusal)
            {
                HostLog.Write($"Windows refused the mark key {name}: {refusal}");
                error = $"Windows refused {name}: {refusal} Another program may hold it; pick another key.";
            }
            else On = true;
            if (await keys.RegisterAsync(SevereHotKeyId, severeMods | MarkKey.ModNoRepeat, severeVk) is { } severeRefusal)
            {
                HostLog.Write($"Windows refused the severe mark key {severeName}: {severeRefusal}");
                severeError = $"Windows refused {severeName}: {severeRefusal} Another program may hold it; pick another key.";
            }
            else SevereOn = true;
            return new MarkKeyResult(On, name, error, severeName, severeError);
        }
        finally
        {
            changing.Release();
        }
    }

    /// <summary>The window's WM_HOTKEY for <paramref name="id"/>: sends "mark" (severe for the severe mark key) to the engine; never throws.</summary>
    public Task PressedAsync(int id) => id switch
    {
        HotKeyId => PressedAsync(severe: false),
        SevereHotKeyId => PressedAsync(severe: true),
        _ => Task.CompletedTask
    };

    /// <summary>A mark key was pressed: sends "mark" to the engine (the severe mark with severe); never throws.</summary>
    public async Task PressedAsync(bool severe = false)
    {
        if (!(severe ? SevereOn : On)) return;
        bool sound = Sound;
        try
        {
            EngineClient client = engine() ?? throw new EngineException(EngineClient.NotRunning);
            // via "key": the timeline says the mark key, not the You card's Mark now
            object args = severe ? new { _source = "viewer", via = "key", severe = true } : new { _source = "viewer", via = "key" };
            await client.RequestAsync("mark", args, MarkTimeout).ConfigureAwait(false);
            if (sound) beep(BeepOk);
        }
        catch (EngineException e)
        {
            HostLog.Write($"The mark key's mark failed: {e.Message}");
            if (sound) beep(BeepError);
        }
    }
}
