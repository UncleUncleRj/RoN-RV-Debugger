using System.Diagnostics;

namespace RoNRVDebugger;

/// <summary>The updated copy's start: the same path and arguments, inheriting the working folder.</summary>
internal static class Relaunch
{
    public static ProcessStartInfo StartInfo(string exe, IReadOnlyList<string> args)
    {
        var start = new ProcessStartInfo(exe) { UseShellExecute = false };
        foreach (string arg in args) start.ArgumentList.Add(arg);
        return start;
    }
}
