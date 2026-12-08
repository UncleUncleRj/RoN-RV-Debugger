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
    /// The mark key unless the person picks another: free in the game's hotkey table (engine\ronkeys.md binds F9,
    /// Ctrl+F9, Shift+F9, Alt+F9 and Ctrl+Alt+F9, not this) and not F12, Steam's screenshot key.
    /// </summary>
    public const string Default = "Ctrl+Shift+F9";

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

/// <summary>The window's side of the mark key: RegisterHotKey on the window's own thread (it binds to that thread's window).</summary>
internal interface IHotKeys
{
    /// <summary>Registers the chord (MOD_* including MOD_NOREPEAT, virtual key) as id 0x5250; null when Windows took it, else why not.</summary>
    Task<string?> RegisterAsync(uint mods, uint vk);

    /// <summary>Lets go of the chord (nothing when none is registered).</summary>
    Task UnregisterAsync();
}

/// <summary>What POST /host/markkey answers: {ok, key, error?}.</summary>
internal sealed record MarkKeyResult(bool Ok, string Key, string? Error);

/// <summary>
/// The mark key (spec "The mark key"): on while a You match runs, it asks the engine for a mark (a screenshot and a
/// "marked by you" line) as the person's own action (_source viewer), with a short sound when <see cref="Sound"/> is on.
/// </summary>
internal sealed class MarkKeyService(Func<IHotKeys?> hotKeys, Func<EngineClient?> engine, Action<uint> beep)
{
    /// <summary>RegisterHotKey's id for the mark key ("RP").</summary>
    public const int HotKeyId = 0x5250;

    /// <summary>MessageBeep's MB_OK (the mark landed) and MB_ICONHAND (it did not).</summary>
    public const uint BeepOk = 0x0, BeepError = 0x10;

    private static readonly TimeSpan MarkTimeout = TimeSpan.FromSeconds(5);
    private readonly SemaphoreSlim changing = new(1, 1);

    public bool On { get; private set; }
    public string Key { get; private set; } = MarkKey.Default;
    public bool Sound { get; private set; } = true;

    /// <summary>
    /// Turns the mark key on (<paramref name="key"/> or the last one) or off. ArgumentException when the key text is bad.
    /// Ok false when there is no window or Windows refuses the chord (another program holds it); the key stays off then.
    /// </summary>
    public async Task<MarkKeyResult> SetAsync(bool on, string? key, bool sound)
    {
        (uint mods, uint vk) = MarkKey.Parse(key ?? Key);
        string name = MarkKey.Format(mods, vk);
        await changing.WaitAsync();
        try
        {
            Key = name;
            Sound = sound;
            IHotKeys? keys = hotKeys();
            if (On && keys is not null) await keys.UnregisterAsync();
            On = false;
            if (!on) return new MarkKeyResult(true, name, null);
            if (keys is null)
                return new MarkKeyResult(false, name, "The mark key needs the program's own window (it is not available with --browser).");
            if (await keys.RegisterAsync(mods | MarkKey.ModNoRepeat, vk) is { } refusal)
            {
                HostLog.Write($"Windows refused the mark key {name}: {refusal}");
                return new MarkKeyResult(false, name, $"Windows refused {name}: {refusal} Another program may hold it; pick another key.");
            }
            On = true;
            return new MarkKeyResult(true, name, null);
        }
        finally
        {
            changing.Release();
        }
    }

    /// <summary>The window's WM_HOTKEY: sends "mark" to the engine; never throws.</summary>
    public async Task PressedAsync()
    {
        if (!On) return;
        bool sound = Sound;
        try
        {
            EngineClient client = engine() ?? throw new EngineException(EngineClient.NotRunning);
            // via "key": the timeline says the mark key, not the You card's Mark now
            await client.RequestAsync("mark", new { _source = "viewer", via = "key" }, MarkTimeout).ConfigureAwait(false);
            if (sound) beep(BeepOk);
        }
        catch (EngineException e)
        {
            HostLog.Write($"The mark key's mark failed: {e.Message}");
            if (sound) beep(BeepError);
        }
    }
}
