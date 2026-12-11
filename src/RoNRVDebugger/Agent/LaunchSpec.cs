namespace RoNRVDebugger;

/// <summary>
/// A program to start in the terminal (C10). <see cref="CommandLine"/> is what CreateProcess gets: the quoted program, then
/// <see cref="Arguments"/>. In <see cref="Env"/>, which is added to the host's environment, an empty value removes that variable.
/// </summary>
internal sealed record LaunchSpec(string FileName, IReadOnlyList<string> Args, IReadOnlyDictionary<string, string> Env, string WorkingDirectory)
{
    /// <summary>
    /// The arguments as one string: by default each one quoted for CommandLineToArgvW; a cmd.exe wrapper sets its own.
    /// A copy made with "with" keeps it, so set it again when the arguments change.
    /// </summary>
    public string Arguments { get; init; } = CommandLines.JoinArguments(Args);

    /// <summary>The whole command line, quoted per CommandLineToArgvW.</summary>
    public string CommandLine => Arguments.Length == 0 ? $"\"{FileName}\"" : $"\"{FileName}\" {Arguments}";
}
