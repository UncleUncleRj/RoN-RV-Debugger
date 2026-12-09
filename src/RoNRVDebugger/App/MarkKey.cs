namespace RoNRVDebugger;

/// <summary>
/// A key chord as text ("Ctrl+Shift+F9") and as RegisterHotKey's modifiers and virtual key. Modifiers: Ctrl (Control),
/// Alt, Shift, Win; keys: F1-F24, A-Z, 0-9, Pause, ScrollLock, Insert, Home, End, PageUp, PageDown. Case and spaces do
/// not matter; the key comes last. A letter or digit needs Ctrl, Alt or Win (alone or with Shift it would be taken from
/// every program's typing).
/// </summary>
internal static class MarkKey
{
    /// <summary>
    /// The mark key unless the person picks another: free in the game's hotkey table (devtools\rondbg\ronkeys.md binds F9,
    /// Ctrl+F9, Shift+F9, Alt+F9 and Ctrl+Alt+F9, not this) and not F12, Steam's screenshot key.
    /// </summary>
    public const string Default = "Ctrl+Shift+F9";

    /// <summary>
    /// The severe mark key unless the person picks another: free in the game's hotkey table (it binds F10, Ctrl+F10,
    /// Alt+F10 and Ctrl+Alt+F10, not this), beside the mark key.
    /// </summary>
    public const string SevereDefault = "Ctrl+Shift+F10";

    /// <summary>
    /// The severe mark key's default when the mark key is <see cref="SevereDefault"/> (a 0.4.0 person's own pick, kept):
    /// the next free chord (the game binds F11, Shift+F11, Alt+F11 and Ctrl+Alt+F11, not this).
    /// </summary>
    public const string SevereFallback = "Ctrl+Shift+F11";

    public const uint ModAlt = 0x1, ModControl = 0x2, ModShift = 0x4, ModWin = 0x8, ModNoRepeat = 0x4000;

    private static readonly (string Name, uint Mod)[] Modifiers =
        [("Ctrl", ModControl), ("Alt", ModAlt), ("Shift", ModShift), ("Win", ModWin)];

    private static readonly (string Name, uint Vk)[] NamedKeys =
    [
        ("Pause", 0x13), ("PageUp", 0x21), ("PageDown", 0x22), ("End", 0x23), ("Home", 0x24), ("Insert", 0x2D),
        ("ScrollLock", 0x91)
    ];

    private const uint VkF1 = 0x70, VkF24 = 0x87;

    /// <summary>The chord's modifiers (MOD_*) and virtual key; ArgumentException naming what is wrong.</summary>
    public static (uint Mods, uint Vk) Parse(string text)
    {
        if (string.IsNullOrWhiteSpace(text)) throw new ArgumentException("The mark key is empty.");
        string[] parts = text.Split('+').Select(part => part.Trim()).ToArray();
        uint mods = 0;
        for (int i = 0; i < parts.Length - 1; i++)
        {
            uint mod = ModifierOf(parts[i])
                ?? throw new ArgumentException($"\"{parts[i]}\" in \"{text}\" is not Ctrl, Alt, Shift or Win.");
            if ((mods & mod) != 0) throw new ArgumentException($"\"{text}\" names {parts[i]} twice.");
            mods |= mod;
        }
        string last = parts[^1];
        if (last.Length == 0)
            throw new ArgumentException($"\"{text}\" has no key after its modifiers.");
        if (ModifierOf(last) is not null)
            throw new ArgumentException($"\"{text}\" has no key, only modifiers.");
        uint vk = KeyOf(last) ?? throw new ArgumentException(
            $"\"{last}\" in \"{text}\" is not a key the mark key can use (F1-F24, A-Z, 0-9, Pause, ScrollLock, Insert, " +
            "Home, End, PageUp, PageDown).");
        if (IsTyping(vk) && (mods & (ModControl | ModAlt | ModWin)) == 0)
            throw new ArgumentException($"\"{text}\": a letter or digit needs Ctrl, Alt or Win with it.");
        return (mods, vk);
    }

    /// <summary>The chord as text, modifiers in the order Ctrl, Alt, Shift, Win; ArgumentException for a key we do not name.</summary>
    public static string Format(uint mods, uint vk)
    {
        string key = NameOf(vk) ?? throw new ArgumentException($"Virtual key 0x{vk:X2} has no name here.");
        IEnumerable<string> names = Modifiers.Where(m => (mods & m.Mod) != 0).Select(m => m.Name);
        return string.Join("+", names.Append(key));
    }

    private static uint? ModifierOf(string name) => name.ToLowerInvariant() switch
    {
        "ctrl" or "control" => ModControl,
        "alt" => ModAlt,
        "shift" => ModShift,
        "win" => ModWin,
        _ => null
    };

    private static uint? KeyOf(string name)
    {
        foreach ((string named, uint vk) in NamedKeys)
            if (named.Equals(name, StringComparison.OrdinalIgnoreCase)) return vk;
        if (name.Length == 1)
        {
            char c = char.ToUpperInvariant(name[0]);
            if (c is (>= 'A' and <= 'Z') or (>= '0' and <= '9')) return c;
        }
        if (name.Length is 2 or 3 && (name[0] is 'F' or 'f') && name[1] != '0' && int.TryParse(name.AsSpan(1), out int n)
            && n is >= 1 and <= 24)
            return VkF1 + (uint)n - 1;
        return null;
    }

    private static string? NameOf(uint vk)
    {
        foreach ((string named, uint key) in NamedKeys)
            if (key == vk) return named;
        if (vk is (>= 'A' and <= 'Z') or (>= '0' and <= '9')) return ((char)vk).ToString();
        if (vk is >= VkF1 and <= VkF24) return $"F{vk - VkF1 + 1}";
        return null;
    }

    private static bool IsTyping(uint vk) => vk is (>= 'A' and <= 'Z') or (>= '0' and <= '9');
}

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

/// <summary>
/// What POST /host/markkey answers: {ok, key, error?, severeKey, severeError?}. Ok and Error are the mark key's; the
/// severe mark key is registered beside it and refused on its own (SevereError) without turning the mark key off.
/// </summary>
internal sealed record MarkKeyResult(bool Ok, string Key, string? Error, string SevereKey, string? SevereError = null);

/// <summary>
/// The mark keys (spec "The mark key"; docs/debug-sessions.md "Severe problems"): on while a You match runs. The mark key
/// asks the engine for a mark (a screenshot and a "marked by you" line), the severe mark key for the severe mark (an
/// incident folder with a dump, and the agent's guess), each as the person's own action (_source viewer), with a short
/// sound when <see cref="Sound"/> is on.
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
    /// 0.4.0 person's pick keeps working). Ok false when there is no window or Windows refuses the mark key (another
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
