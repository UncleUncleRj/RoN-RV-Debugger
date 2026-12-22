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

    /// <summary>What the person is told when the updated exe did not start: it is there to open, or it is gone.</summary>
    public static string FailureText(string exe, string why)
    {
        string name = Path.GetFileName(exe), old = ExeSwapper.OldPath(exe);
        return $"RoN-RV-Debugger was updated but did not start: {why}\n\n" + (File.Exists(exe)
            ? $"Open {exe} yourself. The version before it is {old}."
            : $"The new program is gone (an antivirus may have taken it). In {Path.GetDirectoryName(exe)}, rename " +
              $"{Path.GetFileName(old)} to {name}.");
    }
}
