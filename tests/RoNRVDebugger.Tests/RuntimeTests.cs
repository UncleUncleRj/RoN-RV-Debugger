using System.IO.Compression;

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
        string repo = Repo(Path.Combine("devtools", "rondbg"), "ui", "agent");
        string bin = FakePython("py bin");
        Options options = Options.Parse(["--dev", repo, "--home", dir.PathOf("home")]);

        RuntimePaths paths = Runtime.Resolve(options, path: $"{dir.PathOf("nothing here")};\"{bin}\"");

        Assert.Equal(Path.Combine(repo, "devtools", "rondbg"), paths.Engine);
        Assert.Equal(Path.Combine(repo, "ui"), paths.Ui);
        Assert.Equal(Path.Combine(repo, "agent"), paths.Agent);
        Assert.Equal(Path.Combine(repo, "notices"), paths.Notices);
        Assert.Equal(Path.Combine(bin, "python.exe"), paths.Python);
        Assert.Equal("dev", paths.Build);
    }

    [Fact]
    public void Dev_mode_skips_the_store_alias_and_needs_python()
    {
        string repo = Repo(Path.Combine("devtools", "rondbg"), "ui", "agent");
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
        // The test build of the host carries no payload resource (only build.ps1's publish adds one).
        Assert.Null(Payload.Embedded());
        var error = Assert.Throws<InvalidOperationException>(() => Runtime.Resolve(Options.Parse([]), path: ""));
        Assert.Contains("--dev", error.Message);
    }

    // ---- the payload ----

    private const string BuildA = "0123456789ab", BuildB = "abcdef012345", BuildC = "fedcba987654";

    /// <summary>A small payload zip with the layout tools/payload.py makes; counts how often it is opened.</summary>
    private sealed class TestPayload(string build, params string[] leaveOut)
    {
        public int Opens { get; private set; }

        public Payload Payload => new(build, Open);

        private MemoryStream Open()
        {
            Opens++;
            var stream = new MemoryStream();
            using (var zip = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true))
            {
                string[] files = ["python/python.exe", "python/python314._pth", "engine/daemon.py", "engine/version.txt",
                    "ui/index.html", "agent/manifest.json", "notices/python-LICENSE.txt"];
                foreach (string name in files.Where(f => !leaveOut.Any(f.StartsWith)))
                {
                    using var writer = new StreamWriter(zip.CreateEntry(name).Open());
                    writer.Write($"{build} {name}");
                }
            }
            stream.Position = 0;
            return stream;
        }
    }

    private string Home => dir.PathOf("home Zoë");

    private string BuildDir(string build) => Path.Combine(Home, "runtime", build);

    private string[] Builds() =>
        [.. Directory.GetDirectories(Path.Combine(Home, "runtime")).Select(Path.GetFileName).Order()!];

    [Fact]
    public void Unpacks_once_and_marks_complete()
    {
        var payload = new TestPayload(BuildA);

        RuntimePaths paths = Runtime.Unpack(Home, payload.Payload);

        string root = BuildDir(BuildA);
        Assert.True(File.Exists(Path.Combine(root, ".complete")));
        Assert.Equal(Path.Combine(root, "python", "python.exe"), paths.Python);
        Assert.Equal(Path.Combine(root, "engine"), paths.Engine);
        Assert.Equal(Path.Combine(root, "ui"), paths.Ui);
        Assert.Equal(Path.Combine(root, "agent"), paths.Agent);
        Assert.Equal(Path.Combine(root, "notices"), paths.Notices);
        Assert.Equal(BuildA, paths.Build);
        Assert.Equal($"{BuildA} engine/daemon.py", File.ReadAllText(Path.Combine(paths.Engine, "daemon.py")));

        string daemon = Path.Combine(paths.Engine, "daemon.py");
        var old = new DateTime(2001, 2, 3, 4, 5, 6, DateTimeKind.Utc);
        File.SetLastWriteTimeUtc(daemon, old);
        RuntimePaths again = Runtime.Unpack(Home, payload.Payload);

        Assert.Equal(paths, again);
        Assert.Equal(1, payload.Opens);
        Assert.Equal(old, File.GetLastWriteTimeUtc(daemon));
    }

    [Fact]
    public void Keeps_two_newest_builds()
    {
        Runtime.Unpack(Home, new TestPayload(BuildA).Payload);
        Runtime.Unpack(Home, new TestPayload(BuildB).Payload);
        // A is the older of the two, whatever the clock's resolution.
        File.SetLastWriteTimeUtc(Path.Combine(BuildDir(BuildA), ".complete"), DateTime.UtcNow.AddDays(-2));
        File.SetLastWriteTimeUtc(Path.Combine(BuildDir(BuildB), ".complete"), DateTime.UtcNow.AddDays(-1));
        Assert.Equal([BuildA, BuildB], Builds());

        Runtime.Unpack(Home, new TestPayload(BuildC).Payload);

        Assert.Equal([BuildB, BuildC], Builds());
    }

    [Fact]
    public void Keeps_the_build_in_use_even_when_it_is_the_oldest()
    {
        Runtime.Unpack(Home, new TestPayload(BuildA).Payload);
        Runtime.Unpack(Home, new TestPayload(BuildB).Payload);
        Runtime.Unpack(Home, new TestPayload(BuildC).Payload);
        File.SetLastWriteTimeUtc(Path.Combine(BuildDir(BuildB), ".complete"), DateTime.UtcNow.AddDays(-2));
        File.SetLastWriteTimeUtc(Path.Combine(BuildDir(BuildC), ".complete"), DateTime.UtcNow.AddDays(-1));
        Directory.CreateDirectory(BuildDir(BuildA)); // an older exe started again: its build is unpacked anew

        Runtime.Unpack(Home, new TestPayload(BuildA).Payload);

        Assert.Equal([BuildA, BuildC], Builds());
    }

    [Fact]
    public void Redoes_an_unpack_that_did_not_finish()
    {
        string root = Directory.CreateDirectory(Path.Combine(BuildDir(BuildA), "engine")).FullName;
        File.WriteAllText(Path.Combine(root, "left-over.py"), "half");

        RuntimePaths paths = Runtime.Unpack(Home, new TestPayload(BuildA).Payload);

        Assert.False(File.Exists(Path.Combine(paths.Engine, "left-over.py")));
        Assert.True(File.Exists(Path.Combine(paths.Engine, "daemon.py")));
        Assert.True(File.Exists(Path.Combine(BuildDir(BuildA), ".complete")));
    }

    [Fact]
    public void Removes_unfinished_builds_and_leaves_other_folders_alone()
    {
        Directory.CreateDirectory(BuildDir(BuildB)); // no .complete: a broken unpack of another build
        Directory.CreateDirectory(BuildDir("keep me"));

        Runtime.Unpack(Home, new TestPayload(BuildA).Payload);

        Assert.Equal([BuildA, "keep me"], Builds());
    }

    [Fact]
    public void A_payload_without_its_parts_is_refused_and_not_marked_complete()
    {
        var error = Assert.Throws<InvalidDataException>(() => Runtime.Unpack(Home, new TestPayload(BuildA, "python/").Payload));

        Assert.Contains("python.exe", error.Message);
        Assert.False(File.Exists(Path.Combine(BuildDir(BuildA), ".complete")));
    }

    [Theory]
    [InlineData("")]
    [InlineData("..")]
    [InlineData("0123456789AB")]
    [InlineData("0123456789a")]
    [InlineData(@"..\0123456789")]
    public void A_bad_build_id_is_refused(string build)
    {
        Assert.Throws<InvalidDataException>(() => Runtime.Unpack(Home, new TestPayload(build).Payload));
        Assert.False(Directory.Exists(Path.Combine(Home, "runtime")) && Builds().Length > 0);
    }

    [Fact]
    public void Without_dev_the_payload_is_unpacked_into_home()
    {
        RuntimePaths paths = Runtime.Resolve(Options.Parse(["--home", Home]), path: "", payload: new TestPayload(BuildB).Payload);

        Assert.Equal(BuildB, paths.Build);
        Assert.Equal(Path.Combine(BuildDir(BuildB), "python", "python.exe"), paths.Python);
    }
}
