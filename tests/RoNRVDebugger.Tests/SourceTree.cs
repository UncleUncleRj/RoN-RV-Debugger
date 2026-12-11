using System.Xml.Linq;

namespace RoNRVDebugger.Tests;

/// <summary>Facts read from the source tree, independently of the code under test.</summary>
internal static class SourceTree
{
    /// <summary>The repository root: the first folder above the test assembly that holds src\RoNRVDebugger.</summary>
    public static string Root { get; } = Find();

    /// <summary>The program's version as the project file sets it.</summary>
    public static string ProjectVersion() =>
        XDocument.Load(Path.Combine(Root, "src", "RoNRVDebugger", "RoNRVDebugger.csproj")).Descendants("Version").Single().Value;

    private static string Find()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir is not null; dir = dir.Parent)
            if (File.Exists(Path.Combine(dir.FullName, "src", "RoNRVDebugger", "RoNRVDebugger.csproj")))
                return dir.FullName;
        throw new InvalidOperationException("The source tree is not above " + AppContext.BaseDirectory);
    }
}
