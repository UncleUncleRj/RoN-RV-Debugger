using System.Runtime.InteropServices;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>The hub: one session at a time, the C8 state, the frames for the terminal WebSocket, no job object.</summary>
public class TerminalHubTests
{
    private static readonly TimeSpan Wait = TimeSpan.FromSeconds(10);

    [Fact]
    public async Task One_session_at_a_time_and_its_state()
    {
        var events = new HostEvents();
        using HostEvents.Subscription published = events.Subscribe();
        var hub = new TerminalHub(events, () => "own");
        Assert.Equal("none", hub.State().State);
        Assert.Equal("own", hub.State().Mode);

        AgentState running = await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        Assert.Equal("running", running.State);
        Assert.Equal("installer", running.Kind);
        Assert.True(running.Pid > 0);
        Assert.NotNull(running.StartedAt);
        Assert.Null(running.Claude);

        var busy = await Assert.ThrowsAsync<TerminalBusyException>(() => hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "no"), "agent"));
        Assert.Equal("a terminal session is running", busy.Message);

        AgentState stopped = await hub.StopAsync().WaitAsync(Wait);
        Assert.Equal("exited", stopped.State);
        Assert.Equal(running.Pid, stopped.Pid);
        Assert.NotNull(stopped.ExitCode);

        List<JsonElement> agentEvents = await Frames.ReadUntilAsync(published.Reader,
            e => e.GetProperty("type").GetString() == "agent" && e.GetProperty("state").GetString() == "exited", Wait);
        JsonElement first = agentEvents.First(e => e.GetProperty("type").GetString() == "agent");
        Assert.Equal("running", first.GetProperty("state").GetString());
        Assert.Equal("installer", first.GetProperty("kind").GetString());
        Assert.Equal("own", first.GetProperty("mode").GetString());

        // A new session may start once the last one ended.
        AgentState again = await hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "again"), "agent", new AgentClaude(@"C:\x\claude.exe", "1.2.3"));
        Assert.Equal("agent", again.Kind);
        Assert.Equal("1.2.3", again.Claude?.Version);
        await hub.StopAsync().WaitAsync(Wait);
    }

    [Fact]
    public async Task Clients_get_hello_scrollback_live_output_and_exit()
    {
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        using TerminalHub.Client early = hub.Connect();
        List<JsonElement> hello = await Frames.ReadUntilAsync(early.Frames, f => f.GetProperty("type").GetString() == "hello", Wait);
        Assert.Single(hello);
        Assert.Equal("none", hello[0].GetProperty("state").GetProperty("state").GetString());

        await hub.StartAsync(TestSpecs.Cmd("/d", "/c", "echo", "rvdbg-ok"), "installer");
        List<JsonElement> live = await Frames.ReadUntilAsync(early.Frames, f => f.GetProperty("type").GetString() == "exit", Wait);
        Assert.Contains("rvdbg-ok", Frames.Output(live));
        Assert.Equal(0, live[^1].GetProperty("code").GetInt32());

        using TerminalHub.Client late = hub.Connect();
        Assert.True(late.Frames.TryRead(out string? helloText));
        JsonElement lateHello = TestJson.Parse(helloText!);
        Assert.Equal("hello", lateHello.GetProperty("type").GetString());
        Assert.Equal("exited", lateHello.GetProperty("state").GetProperty("state").GetString());
        Assert.True(late.Frames.TryRead(out string? replay));
        JsonElement scrollback = TestJson.Parse(replay!);
        Assert.Equal("output", scrollback.GetProperty("type").GetString());
        Assert.Contains("rvdbg-ok", scrollback.GetProperty("data").GetString());
    }

    [Fact]
    public async Task Input_and_resize_go_to_the_running_session()
    {
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        hub.Input("nobody listens\r");
        hub.Resize(100, 30);
        using TerminalHub.Client client = hub.Connect();
        await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        hub.Resize(132, 43);
        hub.Input("set /a 40000+2345\r");
        await Frames.ReadUntilAsync(client.Frames, f => Frames.Output([f]).Contains("42345"), Wait);
        hub.Input("exit 3\r");
        List<JsonElement> end = await Frames.ReadUntilAsync(client.Frames, f => f.GetProperty("type").GetString() == "exit", Wait);
        Assert.Equal(3, end[^1].GetProperty("code").GetInt32());
        Assert.Equal(3, hub.State().ExitCode);
    }

    [Fact]
    public async Task The_session_process_joins_no_job_of_the_program()
    {
        // Programs Claude Code opens (a browser for /login) must outlive the program, so the terminal's process stays out of
        // the kill-on-close job: it is in a job only when this test process is (and then only through inheritance).
        var hub = new TerminalHub(new HostEvents(), () => "isolated");
        AgentState state = await hub.StartAsync(TestSpecs.Cmd("/d", "/k"), "installer");
        IntPtr child = Native.OpenProcess(Native.ProcessQueryLimitedInformation, false, state.Pid!.Value);
        Assert.NotEqual(IntPtr.Zero, child);
        try
        {
            Assert.True(Native.IsProcessInJob(child, IntPtr.Zero, out bool childInJob));
            Assert.True(Native.IsProcessInJob(Native.GetCurrentProcess(), IntPtr.Zero, out bool selfInJob));
            Assert.Equal(selfInJob, childInJob);
        }
        finally
        {
            Native.CloseHandle(child);
            await hub.StopAsync().WaitAsync(Wait);
        }
    }

    private static class Native
    {
        public const uint ProcessQueryLimitedInformation = 0x1000;
        [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
        [DllImport("kernel32.dll")] public static extern bool IsProcessInJob(IntPtr process, IntPtr job, out bool result);
        [DllImport("kernel32.dll")] public static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr handle);
    }
}
