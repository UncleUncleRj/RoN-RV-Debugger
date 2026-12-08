using System.Runtime.InteropServices;

namespace RoNRVDebugger;

/// <summary>The desktop calls the host makes outside the window: foreground rights and the confirmation sound.</summary>
internal static class Desk
{
    private const int AsfwAny = -1;

    /// <summary>
    /// Lets any process take the foreground (the game window of a You start, right after the person clicked in the app,
    /// which holds the rights). False when Windows refuses (this process has no foreground rights to give).
    /// </summary>
    public static bool AllowAnyForeground() => AllowSetForegroundWindow(AsfwAny);

    /// <summary>MessageBeep with MB_OK, MB_ICONHAND and so on: the person's sound scheme, short and quiet.</summary>
    public static void Beep(uint type) => MessageBeep(type);

    [DllImport("user32.dll", SetLastError = true)] private static extern bool AllowSetForegroundWindow(int processId);
    [DllImport("user32.dll")] private static extern bool MessageBeep(uint type);
}
