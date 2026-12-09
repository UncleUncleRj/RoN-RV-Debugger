using System.Diagnostics;
using System.IO.Compression;
using System.Text.RegularExpressions;

namespace RoNRVDebugger;

/// <summary>Where the program's parts are: the Python that runs the engine, and the engine, page, agent template and notices folders.</summary>
/// <param name="Build">"dev" for a source folder; otherwise the payload's build id.</param>
internal sealed record RuntimePaths(string Python, string Engine, string Ui, string Agent, string Notices, string Build);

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

/// <summary>Finds the runtime: a source folder with --dev, otherwise the payload this exe carries, unpacked into the home.</summary>
internal static partial class Runtime
{
    public const string DevBuild = "dev";

    /// <summary>The file that marks a build's folder as completely unpacked; it is written last.</summary>
    public const string CompleteMarker = ".complete";

    /// <summary>
    /// Resolves the runtime folders. <paramref name="path"/> stands in for %PATH% and <paramref name="payload"/> for the
    /// embedded payload (tests).
    /// </summary>
    public static RuntimePaths Resolve(Options o, string? path = null, Payload? payload = null)
    {
        if (o.Dev is null)
        {
            payload ??= Payload.Embedded() ?? throw new InvalidOperationException(
                "This build of RoN-RV-Debugger carries no runtime (build.ps1 makes the exe that does). Start it with " +
                "--dev REPO, where REPO is the source folder that holds devtools\\rondbg, ui and agent.");
            return Unpack(o.Home, payload);
        }

        string engine = Path.Combine(o.Dev, "devtools", "rondbg");    // the engine's source is rondbg (2026-12-09)
        string ui = Path.Combine(o.Dev, "ui");
        string agent = Path.Combine(o.Dev, "agent");
        string[] missing = [.. new[] { engine, ui, agent }.Where(folder => !Directory.Exists(folder))];
        if (missing.Length > 0)
            throw new ArgumentException($"--dev {o.Dev} lacks {string.Join(" and ", missing)}.");

        string python = FindPython(path ?? Environment.GetEnvironmentVariable("PATH") ?? "")
            ?? throw new InvalidOperationException(
                "--dev runs the engine with python.exe from PATH (Python 3.14 with Frida), and none was found. " +
                "The Microsoft Store's python.exe alias does not count.");
        return new RuntimePaths(python, engine, ui, agent, Path.Combine(o.Dev, "notices"), DevBuild);
    }

    /// <summary>
    /// Unpacks <paramref name="payload"/> into &lt;home&gt;\runtime\&lt;build&gt;\ unless that folder is already complete,
    /// then removes the other builds except the newest one (the previous version, to go back to).
    /// </summary>
    public static RuntimePaths Unpack(string home, Payload payload)
    {
        if (!BuildId().IsMatch(payload.Build))
            throw new InvalidDataException($"The payload's build id \"{payload.Build}\" is not 12 lowercase hex characters.");
        string runtime = Path.Combine(home, "runtime");
        string root = Path.Combine(runtime, payload.Build);
        RuntimePaths paths = PathsIn(root, payload.Build);

        if (!File.Exists(Path.Combine(root, CompleteMarker)))
        {
            var clock = Stopwatch.StartNew();
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true); // an unpack that did not finish
            Directory.CreateDirectory(root);
            using (Stream zip = payload.Open())
                ZipFile.ExtractToDirectory(zip, root);
            string[] missing = [.. new[] { paths.Python, paths.Engine, paths.Ui, paths.Agent, paths.Notices }
                .Where(part => !File.Exists(part) && !Directory.Exists(part))];
            if (missing.Length > 0)
                throw new InvalidDataException($"The payload of build {payload.Build} lacks {string.Join(" and ", missing)}.");
            File.WriteAllText(Path.Combine(root, CompleteMarker), $"{DateTimeOffset.Now:O}\r\n");
            HostLog.Write($"Unpacked runtime {payload.Build} into {root} in {clock.ElapsedMilliseconds} ms.");
        }

        RemoveOldBuilds(runtime, keep: payload.Build);
        return paths;
    }

    private static RuntimePaths PathsIn(string root, string build) => new(
        Path.Combine(root, "python", "python.exe"), Path.Combine(root, "engine"), Path.Combine(root, "ui"),
        Path.Combine(root, "agent"), Path.Combine(root, "notices"), build);

    /// <summary>
    /// Deletes the build folders other than <paramref name="keep"/> and the newest other complete one (by its marker's
    /// time). Unfinished builds go too. Folders whose names are not build ids are never touched; a folder that cannot be
    /// deleted now (a file in use) is left for the next start.
    /// </summary>
    private static void RemoveOldBuilds(string runtime, string keep)
    {
        var others = Directory.GetDirectories(runtime)
            .Where(folder => BuildId().IsMatch(Path.GetFileName(folder)) && Path.GetFileName(folder) != keep)
            .Select(folder => (folder, marker: new FileInfo(Path.Combine(folder, CompleteMarker))))
            .ToList();
        var previous = others.Where(o => o.marker.Exists).OrderByDescending(o => o.marker.LastWriteTimeUtc)
            .Select(o => o.folder).FirstOrDefault();
        foreach (var (folder, _) in others)
        {
            if (folder == previous) continue;
            try { Directory.Delete(folder, recursive: true); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                HostLog.Write($"Old runtime {folder} not removed: {e.Message}");
            }
        }
    }

    [GeneratedRegex("^[0-9a-f]{12}$")]
    private static partial Regex BuildId();

    /// <summary>The first python.exe on the search path, skipping the Microsoft Store's app execution alias.</summary>
    private static string? FindPython(string path)
    {
        foreach (string entry in path.Split(';'))
        {
            string folder = entry.Trim().Trim('"').Trim();
            if (folder.Length == 0 || !Path.IsPathFullyQualified(folder)) continue;
            if (Path.TrimEndingDirectorySeparator(folder).EndsWith(@"\Microsoft\WindowsApps", StringComparison.OrdinalIgnoreCase)) continue;
            string candidate = Path.Combine(folder, "python.exe");
            if (File.Exists(candidate)) return candidate;
        }
        return null;
    }
}
