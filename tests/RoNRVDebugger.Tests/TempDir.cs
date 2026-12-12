namespace RoNRVDebugger.Tests;

/// <summary>A fresh folder under %TEMP%, deleted afterwards.</summary>
internal sealed class TempDir : IDisposable
{
    public TempDir()
    {
        Root = Path.Combine(Path.GetTempPath(), "rvdbg-host-tests", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Root);
    }

    public string Root { get; }

    /// <summary>A path inside the folder; nothing is created.</summary>
    public string PathOf(string name) => Path.Combine(Root, name);

    /// <summary>Creates a sub-folder and returns its path.</summary>
    public string Folder(string name) => Directory.CreateDirectory(PathOf(name)).FullName;

    public void Dispose()
    {
        try { Directory.Delete(Root, recursive: true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
