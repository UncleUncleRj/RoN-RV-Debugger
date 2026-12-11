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
    /// The severe mark key's default when the mark key is <see cref="SevereDefault"/> (a person who picked that chord
    /// keeps it): the next free chord (the game binds F11, Shift+F11, Alt+F11 and Ctrl+Alt+F11, not this).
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
