namespace RoNRVDebugger.Tests;

public sealed class RuntimeTests : IDisposable
{
    private readonly TempDir dir = new();

    public void Dispose() => dir.Dispose();

    private string Repo(params string[] folders)
    {
        string repo = dir.Folder("dev repo Zoë");
        foreach (string folder in folders) Directory.CreateDirectory(Path.Combine(repo, folder));
        return repo;
    }

    private string FakePython(string folder)
    {
        string bin = dir.Folder(folder);
        File.WriteAllText(Path.Combine(bin, "python.exe"), "");
        return bin;
    }

    [Fact]
    public void Dev_mode_paths()
    {
        string repo = Repo("engine", "ui", "agent");
        string bin = FakePython("py bin");
        Options options = Options.Parse(["--dev", repo, "--home", dir.PathOf("home")]);

        RuntimePaths paths = Runtime.Resolve(options, path: $"{dir.PathOf("nothing here")};\"{bin}\"");

        Assert.Equal(Path.Combine(repo, "engine"), paths.Engine);
        Assert.Equal(Path.Combine(repo, "ui"), paths.Ui);
        Assert.Equal(Path.Combine(repo, "agent"), paths.Agent);
        Assert.Equal(Path.Combine(repo, "notices"), paths.Notices);
        Assert.Equal(Path.Combine(bin, "python.exe"), paths.Python);
        Assert.Equal("dev", paths.Build);
    }

    [Fact]
    public void Dev_mode_skips_the_store_alias_and_needs_python()
    {
        string repo = Repo("engine", "ui", "agent");
        string alias = FakePython(Path.Combine("AppData", "Local", "Microsoft", "WindowsApps"));
        string bin = FakePython("real python");
        Options options = Options.Parse(["--dev", repo]);

        Assert.Equal(Path.Combine(bin, "python.exe"), Runtime.Resolve(options, path: $"{alias};{bin}").Python);

        var missing = Assert.Throws<InvalidOperationException>(() => Runtime.Resolve(options, path: alias));
        Assert.Contains("python", missing.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Dev_mode_names_missing_folders()
    {
        string repo = Repo("engine");
        string bin = FakePython("py");

        var error = Assert.Throws<ArgumentException>(() => Runtime.Resolve(Options.Parse(["--dev", repo]), path: bin));

        Assert.Contains(Path.Combine(repo, "ui"), error.Message);
        Assert.Contains(Path.Combine(repo, "agent"), error.Message);
        Assert.DoesNotContain(Path.Combine(repo, "engine"), error.Message);
    }

    [Fact]
    public void Without_dev_the_payload_is_required()
    {
        var error = Assert.Throws<InvalidOperationException>(() => Runtime.Resolve(Options.Parse([]), path: ""));
        Assert.Contains("--dev", error.Message);
    }
}
