using System.ComponentModel;
using System.Text;

namespace RoNRVDebugger.Tests;

/// <summary>The ConPTY session and its scrollback. The only program these tests start is cmd.exe.</summary>
public class TerminalSessionTests
{
    private static readonly TimeSpan Wait = TimeSpan.FromSeconds(10);

    [Fact]
    public async Task Echo_round_trip()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/c", "echo", "rvdbg-ok"), 120, 30, output.Add);
        Assert.True(session.Pid > 0);
        int code = await session.Completion.WaitAsync(Wait);
        Assert.Equal(0, code);
        Assert.Contains("rvdbg-ok", output.Text);
    }

    [Fact]
    public async Task Input_reaches_the_child_and_the_exit_code_comes_back()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 120, 30, output.Add);
        session.Write("set /a 40000+2345\r");
        await output.WaitForAsync("42345", Wait);
        session.Write("exit 7\r");
        Assert.Equal(7, await session.Completion.WaitAsync(Wait));
    }

    [Fact]
    public async Task Environment_is_added_to_and_an_empty_value_removes()
    {
        string removed = "RVDBG_TEST_GONE_" + Guid.NewGuid().ToString("N")[..8];
        Environment.SetEnvironmentVariable(removed, "still-here");
        try
        {
            var env = new Dictionary<string, string> { ["RVDBG_TEST_ADDED"] = "Zoë-value", [removed] = "" };
            LaunchSpec spec = TestSpecs.Cmd("/d", "/c", $"echo [%RVDBG_TEST_ADDED%] [%{removed}%]") with { Env = env };
            var output = new OutputCollector();
            await using TerminalSession session = TerminalSession.Start(spec, 200, 30, output.Add);
            Assert.Equal(0, await session.Completion.WaitAsync(Wait));
            Assert.Contains("[Zoë-value]", output.Text);
            Assert.Contains($"[%{removed}%]", output.Text);
            Assert.DoesNotContain("still-here", output.Text);
        }
        finally
        {
            Environment.SetEnvironmentVariable(removed, null);
        }
    }

    [Fact]
    public async Task Resize_does_not_throw()
    {
        var output = new OutputCollector();
        TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 80, 25, output.Add);
        session.Resize(100, 40);
        session.Resize(1, 1);
        session.Resize(0, -5);
        session.Resize(100_000, 100_000);
        session.Write("exit\r");
        Assert.Equal(0, await session.Completion.WaitAsync(Wait));
        session.Resize(90, 30); // after the end
        await session.DisposeAsync();
        session.Resize(90, 30); // after dispose
        session.Write("ignored");
    }

    [Fact]
    public async Task Stop_ends_a_running_session()
    {
        var output = new OutputCollector();
        await using TerminalSession session = TerminalSession.Start(TestSpecs.Cmd("/d", "/k"), 80, 25, output.Add);
        await session.StopAsync().WaitAsync(Wait);
        Assert.True(session.Completion.IsCompleted);
    }

    [Fact]
    public void A_missing_program_throws()
    {
        var spec = new LaunchSpec(@"C:\nowhere\no-such-program.exe", [], new Dictionary<string, string>(), Path.GetTempPath());
        Assert.Throws<Win32Exception>(() => TerminalSession.Start(spec, 80, 25, _ => { }));
    }

    [Fact]
    public void Scrollback_caps_at_256k()
    {
        var ring = new ScrollbackRing(TerminalHub.ScrollbackBytes);
        Assert.Equal(256 * 1024, TerminalHub.ScrollbackBytes);
        string chunk = new string('x', 999) + "\n";
        for (int i = 0; i < 300; i++) ring.Append(chunk);
        ring.Append("THE-END");
        string text = ring.Text();
        Assert.Equal(256 * 1024, Encoding.UTF8.GetByteCount(text));
        Assert.EndsWith("xx\nTHE-END", text);

        var wide = new ScrollbackRing(1000);
        for (int i = 0; i < 300; i++) wide.Append("ëë😀");
        string kept = wide.Text();
        Assert.True(Encoding.UTF8.GetByteCount(kept) <= 1000);
        Assert.True(Encoding.UTF8.GetByteCount(kept) > 990);
        Assert.Equal(kept, Encoding.UTF8.GetString(Encoding.UTF8.GetBytes(kept))); // no broken surrogate pair
        Assert.EndsWith("ëë😀", kept);

        wide.Clear();
        Assert.Equal("", wide.Text());
    }
}
