namespace RoNRVDebugger.Tests;

internal static class TestSpecs
{
    /// <summary>cmd.exe with these arguments, in the temporary folder, with no extra environment.</summary>
    public static LaunchSpec Cmd(params string[] args) =>
        new(Path.Combine(Environment.SystemDirectory, "cmd.exe"), args, new Dictionary<string, string>(), Path.GetTempPath());
}
