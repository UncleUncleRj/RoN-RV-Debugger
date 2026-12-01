namespace RoNRVDebugger.Tests;

public sealed class OptionsTests
{
    [Fact]
    public void Defaults()
    {
        Options options = Options.Parse([]);

        Assert.Equal(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RoN-RV-Debugger"),
            options.Home);
        Assert.False(options.Browser);
        Assert.Null(options.Port);
        Assert.Null(options.Dev);
        Assert.Null(options.EngineHttp);
        Assert.False(options.VerifyHost);
    }

    [Fact]
    public void Parses_every_flag()
    {
        Options options = Options.Parse(["--home", "home dir Zoë", "--browser", "--port", "5290", "--dev", "repo",
            "--engine-http", "http://127.0.0.1:8765"]);

        Assert.Equal(Path.GetFullPath("home dir Zoë"), options.Home);
        Assert.True(options.Browser);
        Assert.Equal(5290, options.Port);
        Assert.Equal(Path.GetFullPath("repo"), options.Dev);
        Assert.Equal("http://127.0.0.1:8765", options.EngineHttp);

        Assert.True(Options.Parse(["--verify-host"]).VerifyHost);
        Assert.Equal(0, Options.Parse(["--port", "0"]).Port);
        Assert.Equal("http://localhost:8765/", Options.Parse(["--engine-http", "http://localhost:8765/"]).EngineHttp);
    }

    [Theory]
    [InlineData("--port")]
    [InlineData("--port", "80")]
    [InlineData("--port", "70000")]
    [InlineData("--port", "five")]
    [InlineData("--port", "5290", "--port", "5291")]
    [InlineData("--home")]
    [InlineData("--home", "")]
    [InlineData("--dev")]
    [InlineData("--dev", "--browser")]
    [InlineData("--engine-http", "not a url")]
    [InlineData("--engine-http", "ftp://127.0.0.1:21")]
    [InlineData("--engine-http", "http://192.168.1.5:8765")]
    [InlineData("--browser", "--verify-host")]
    [InlineData("--bogus")]
    [InlineData("repo")]
    public void Rejects_bad_arguments(params string[] args)
    {
        var error = Assert.Throws<ArgumentException>(() => Options.Parse(args));
        Assert.False(string.IsNullOrWhiteSpace(error.Message));
    }
}
