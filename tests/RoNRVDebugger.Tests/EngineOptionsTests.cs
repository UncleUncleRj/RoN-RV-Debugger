namespace RoNRVDebugger.Tests;

/// <summary>--engine-http with --engine-secret and --engine-state: an engine the program uses but does not start.</summary>
public sealed class EngineOptionsTests
{
    private const string Secret = "00112233445566778899aabbccddeeff";

    [Fact]
    public void Parses_the_engine_flags()
    {
        Options options = Options.Parse(["--engine-http", "http://127.0.0.1:8765", "--engine-secret", Secret,
            "--engine-state", "state dir Zoë"]);

        Assert.Equal(Secret, options.EngineSecret);
        Assert.Equal(Path.GetFullPath("state dir Zoë"), options.EngineState);
        Assert.Null(Options.Parse([]).EngineSecret);
        Assert.Null(Options.Parse([]).EngineState);
    }

    [Theory]
    [InlineData("--engine-secret", Secret)]
    [InlineData("--engine-state", "state")]
    [InlineData("--engine-http", "http://127.0.0.1:8765", "--engine-secret", "short")]
    [InlineData("--engine-http", "http://127.0.0.1:8765", "--engine-secret", "00112233445566778899aabbccddeefg")]
    [InlineData("--engine-http", "http://127.0.0.1:8765", "--engine-state", "")]
    public void Rejects_bad_engine_flags(params string[] args)
    {
        var error = Assert.Throws<ArgumentException>(() => Options.Parse(args));
        Assert.False(string.IsNullOrWhiteSpace(error.Message));
    }

    [Fact]
    public void Program_engine_is_external_with_engine_http()
    {
        using var dir = new TempDir();
        HostContext ctx = FakeEngine.Context(dir);
        string state = dir.Folder("engine-state");
        File.WriteAllText(Path.Combine(state, "port.json"),
            $$"""{"port": 50001, "http_port": 50002, "pid": 77, "version": "0.1.0", "token": "{{Secret}}", "secret": "ffeeddccbbaa99887766554433221100"}""");

        using var job = new JobObject();
        EngineHost withSecret = EngineHost.ForProgram(ctx, Options.Parse(["--engine-http", "http://127.0.0.1:8765",
            "--engine-secret", Secret, "--engine-state", state]), job);
        Assert.True(withSecret.IsExternal);
        Assert.Equal(new Uri("http://127.0.0.1:8765/"), withSecret.HttpTarget!.BaseAddress);
        Assert.Equal(Secret, withSecret.HttpTarget.Secret);
        Assert.Same(withSecret, ctx.Engine);
        Assert.Equal("running", ctx.EngineStatus().State);

        EngineHost fromPortFile = EngineHost.ForProgram(ctx, Options.Parse(["--engine-http", "http://127.0.0.1:8765",
            "--engine-state", state]), job);
        Assert.Equal("ffeeddccbbaa99887766554433221100", fromPortFile.HttpTarget!.Secret);

        EngineHost bare = EngineHost.ForProgram(ctx, Options.Parse(["--engine-http", "http://127.0.0.1:8765"]), job);
        Assert.Null(bare.HttpTarget!.Secret);

        EngineHost owned = EngineHost.ForProgram(ctx, Options.Parse([]), job);
        Assert.False(owned.IsExternal);
        Assert.Null(owned.HttpTarget);
        Assert.Equal("stopped", ctx.EngineStatus().State);
    }
}
