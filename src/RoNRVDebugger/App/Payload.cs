namespace RoNRVDebugger;

/// <summary>The runtime zip the exe carries (tools/payload.py's payload.zip) and its build id (payload.build).</summary>
/// <param name="Build">12 lowercase hex characters: the start of the zip's SHA-256.</param>
/// <param name="Open">Opens the zip for reading.</param>
internal sealed record Payload(string Build, Func<Stream> Open)
{
    /// <summary>The names of the two resources build.ps1's publish embeds (RoNRVDebugger.csproj, PayloadZip).</summary>
    public const string ZipResource = "payload.zip", BuildResource = "payload.build";

    /// <summary>The payload embedded in this exe, or null in a build without one (dotnet build, tests).</summary>
    public static Payload? Embedded()
    {
        var assembly = typeof(Payload).Assembly;
        using Stream? build = assembly.GetManifestResourceStream(BuildResource);
        if (build is null || assembly.GetManifestResourceInfo(ZipResource) is null) return null;
        using var reader = new StreamReader(build);
        return new Payload(reader.ReadToEnd().Trim(), () => assembly.GetManifestResourceStream(ZipResource)!);
    }
}
