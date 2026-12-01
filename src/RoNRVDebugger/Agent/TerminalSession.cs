using System.Text;

namespace RoNRVDebugger;

/// <summary>
/// One program running in a pseudoconsole: its output as UTF-8 text (a streaming decoder, so a character split between
/// two reads arrives whole), input, resize, stop, and the exit code once the last output has been delivered.
/// </summary>
internal sealed class TerminalSession : IAsyncDisposable
{
    public const int MaxCols = 2000, MaxRows = 500;

    /// <summary>How long a stop waits for the program to close by itself before it is ended.</summary>
    private static readonly TimeSpan StopGrace = TimeSpan.FromSeconds(3);

    /// <summary>After the program ends: output that is still on its way gets this long (while it keeps coming) before the console closes.</summary>
    private static readonly TimeSpan QuietBeforeClose = TimeSpan.FromMilliseconds(100), MaxDrain = TimeSpan.FromSeconds(1);

    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    private readonly ConPty pty;
    private readonly Action<string> onOutput;
    private readonly FileStream input;
    private readonly Lock inputGate = new();
    private readonly TaskCompletionSource<int> completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly Thread reader;
    private long lastOutputTicks;
    private int disposed;

    private TerminalSession(ConPty pty, Action<string> onOutput)
    {
        this.pty = pty;
        this.onOutput = onOutput;
        input = new FileStream(pty.Input, FileAccess.Write, bufferSize: 0);
        reader = new Thread(ReadOutput) { IsBackground = true, Name = "terminal output" };
    }

    public int Pid => pty.Pid;

    /// <summary>The exit code; it completes after the last output went to the callback.</summary>
    public Task<int> Completion => completion.Task;

    /// <summary>
    /// Starts <paramref name="spec"/> in a pseudoconsole. <paramref name="onOutput"/> gets the output text in order, on one
    /// background thread. <paramref name="onProcessStarted"/> gets the process handle before the process runs (a job
    /// object takes it there); null skips it. A program that cannot start is a Win32Exception.
    /// </summary>
    public static TerminalSession Start(LaunchSpec spec, int cols, int rows, Action<string> onOutput, Action<IntPtr>? onProcessStarted = null)
    {
        ConPty pty = ConPty.Start(spec.CommandLine, spec.WorkingDirectory, ConPty.EnvironmentBlock(spec.Env),
            ClampCols(cols), ClampRows(rows), onProcessStarted);
        var session = new TerminalSession(pty, onOutput);
        session.reader.Start();
        new Thread(session.WaitForEnd) { IsBackground = true, Name = "terminal exit" }.Start();
        return session;
    }

    /// <summary>Types <paramref name="text"/> into the program; ignored once it has ended.</summary>
    public void Write(string text)
    {
        if (text.Length == 0) return;
        byte[] bytes = Utf8.GetBytes(text);
        lock (inputGate)
        {
            if (Volatile.Read(ref disposed) != 0 || completion.Task.IsCompleted) return;
            try
            {
                input.Write(bytes);
                input.Flush();
            }
            catch (Exception e) when (e is IOException or ObjectDisposedException) { }
        }
    }

    /// <summary>Changes the console's size (clamped to 1..2000 columns, 1..500 rows); ignored once it has ended.</summary>
    public void Resize(int cols, int rows)
    {
        lock (inputGate)
        {
            if (Volatile.Read(ref disposed) != 0 || completion.Task.IsCompleted) return;
            pty.Resize(ClampCols(cols), ClampRows(rows));
        }
    }

    /// <summary>
    /// Ends the program: the console closes (which closes the programs attached to it), and after 3 s the process is
    /// ended outright. Returns once <see cref="Completion"/> has completed.
    /// </summary>
    public async Task StopAsync()
    {
        if (completion.Task.IsCompleted) return;
        _ = Task.Run(pty.CloseConsole);
        if (await Task.WhenAny(completion.Task, Task.Delay(StopGrace)) != completion.Task)
        {
            HostLog.Write($"The terminal's process {Pid} did not close within {StopGrace.TotalSeconds:0} s; ending it.");
            pty.Kill();
        }
        await completion.Task;
    }

    public async ValueTask DisposeAsync()
    {
        await StopAsync();
        lock (inputGate)
        {
            if (Interlocked.Exchange(ref disposed, 1) != 0) return;
            input.Dispose();
            pty.Dispose();
        }
    }

    private void ReadOutput()
    {
        Decoder decoder = Utf8.GetDecoder();
        byte[] bytes = new byte[16 * 1024];
        char[] chars = new char[Utf8.GetMaxCharCount(bytes.Length)];
        using var output = new FileStream(pty.Output, FileAccess.Read, bufferSize: 0);
        while (true)
        {
            int read;
            try { read = output.Read(bytes, 0, bytes.Length); }
            catch (IOException) { read = 0; }
            int count = decoder.GetChars(bytes, 0, read, chars, 0, flush: read == 0);
            if (count > 0) Deliver(new string(chars, 0, count));
            if (read == 0) return;
            Interlocked.Exchange(ref lastOutputTicks, Environment.TickCount64);
        }
    }

    private void Deliver(string text)
    {
        try { onOutput(text); }
        catch (Exception e) { HostLog.Write($"The terminal's output handler failed: {e}"); }
    }

    private void WaitForEnd()
    {
        int code = -1;
        try
        {
            pty.WaitForExit();
            // Let output that is still in the console's pipe arrive, then close the console so that the output ends.
            long exited = Environment.TickCount64;
            while (Environment.TickCount64 - Math.Max(exited, Interlocked.Read(ref lastOutputTicks)) < QuietBeforeClose.TotalMilliseconds &&
                   Environment.TickCount64 - exited < MaxDrain.TotalMilliseconds)
                Thread.Sleep(20);
            pty.CloseConsole();
            reader.Join();
            code = pty.ExitCode() ?? -1;
        }
        catch (Exception e)
        {
            HostLog.Write($"Waiting for the terminal's process {Pid} failed: {e}");
        }
        finally
        {
            completion.TrySetResult(code);
        }
    }

    private static short ClampCols(int cols) => (short)Math.Clamp(cols, 1, MaxCols);
    private static short ClampRows(int rows) => (short)Math.Clamp(rows, 1, MaxRows);
}

/// <summary>The last output of a terminal, at most a fixed number of UTF-8 bytes, cut only between characters.</summary>
internal sealed class ScrollbackRing(int capacityBytes)
{
    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    private readonly LinkedList<string> chunks = new();
    private long bytes;

    public void Append(string text)
    {
        if (text.Length == 0) return;
        chunks.AddLast(text);
        bytes += Utf8.GetByteCount(text);
        while (bytes > capacityBytes)
        {
            string first = chunks.First!.Value;
            int firstBytes = Utf8.GetByteCount(first);
            if (bytes - firstBytes >= capacityBytes)
            {
                chunks.RemoveFirst();
                bytes -= firstBytes;
                continue;
            }
            long excess = bytes - capacityBytes;
            int cut = 0, removed = 0;
            while (removed < excess)
            {
                int step = char.IsHighSurrogate(first[cut]) && cut + 1 < first.Length && char.IsLowSurrogate(first[cut + 1]) ? 2 : 1;
                removed += Utf8.GetByteCount(first.AsSpan(cut, step));
                cut += step;
            }
            chunks.First.Value = first[cut..];
            bytes -= removed;
        }
    }

    public string Text() => string.Concat(chunks);

    public void Clear()
    {
        chunks.Clear();
        bytes = 0;
    }
}
