using System.Text.Json;

namespace RoNRVDebugger.Tests;

public sealed class EngineClientTests
{
    private static readonly TimeSpan Reply = TimeSpan.FromSeconds(5);

    [Fact]
    public async Task Sends_token_and_parses_reply()
    {
        using var dir = new TempDir();
        await using var engine = new EngineProcess(job: null);
        engine.Start(FakeEngine.Info(dir));
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(10));

        JsonElement status = await engine.Client.RequestAsync("status", new { }, Reply);

        Assert.Equal(JsonValueKind.Null, status.GetProperty("game").ValueKind);
        Assert.Equal("fake status", status.GetProperty("lines")[0].GetString());
        // The host's own requests are marked, so the engine never hands them the person's Talk messages.
        Assert.Equal("host", status.GetProperty("source").GetString());

        EnginePortFile port = engine.PortFile!;
        var stranger = new EngineClient(() => port with { Token = new string('0', 32) });
        var error = await Assert.ThrowsAsync<EngineException>(() => stranger.RequestAsync("status", new { }, Reply));
        Assert.Equal("bad token", error.Message);
    }

    [Fact]
    public async Task Reads_the_port_file_of_a_state_folder()
    {
        using var dir = new TempDir();
        await using var engine = new EngineProcess(job: null);
        EngineStartInfo info = FakeEngine.Info(dir);
        engine.Start(info);
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(10));

        var client = EngineClient.ForStateDir(info.StateDir);
        JsonElement status = await client.RequestAsync("status", new { }, Reply);

        Assert.Equal("fake status", status.GetProperty("lines")[0].GetString());
    }

    [Fact]
    public async Task Engine_errors_and_no_engine_are_engine_exceptions()
    {
        using var dir = new TempDir();
        var nothing = EngineClient.ForStateDir(dir.Root);
        var none = await Assert.ThrowsAsync<EngineException>(() => nothing.RequestAsync("status", new { }, Reply));
        Assert.Equal(EngineClient.NotRunning, none.Message);

        await using var engine = new EngineProcess(job: null);
        engine.Start(FakeEngine.Info(dir));
        await FakeEngine.WaitForAsync(() => engine.State, "running", TimeSpan.FromSeconds(10));
        var unknown = await Assert.ThrowsAsync<EngineException>(() => engine.Client.RequestAsync("dance", new { }, Reply));
        Assert.Equal("unknown op 'dance'", unknown.Message);

        // A port nobody listens on: the engine is gone although its port file is still there.
        EnginePortFile port = engine.PortFile!;
        var gone = new EngineClient(() => port with { Port = Ports.Free() });
        var refused = await Assert.ThrowsAsync<EngineException>(() => gone.RequestAsync("status", new { }, Reply));
        Assert.Equal(EngineClient.NotRunning, refused.Message);
    }

    [Fact]
    public void Port_file_reads_the_C3_shape_and_refuses_others()
    {
        using var dir = new TempDir();
        string file = dir.PathOf("port.json");
        File.WriteAllText(file, """{"port": 50001, "http_port": 50002, "pid": 77, "version": "0.1.0", "token": "00112233445566778899aabbccddeeff"}""");

        Assert.Equal(new EnginePortFile(50001, 50002, 77, "0.1.0", "00112233445566778899aabbccddeeff"), EnginePortFile.TryRead(file));

        foreach (string bad in new[] { "", "{", "[]", """{"port": 1, "pid": 2, "token": "x"}""", """{"port": "1", "http_port": 2, "pid": 3, "token": "x"}""" })
        {
            File.WriteAllText(file, bad);
            Assert.Null(EnginePortFile.TryRead(file));
        }
        Assert.Null(EnginePortFile.TryRead(dir.PathOf("missing.json")));
    }
}
