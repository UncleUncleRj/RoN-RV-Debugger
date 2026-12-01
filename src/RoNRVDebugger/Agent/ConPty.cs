using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace RoNRVDebugger;

/// <summary>
/// A Windows pseudoconsole (ConPTY) with one process started in it: CreatePseudoConsole over two pipes, and CreateProcess
/// with STARTUPINFOEX and PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE (as in Microsoft's MiniTerm sample). The process starts
/// suspended, the caller's callback gets its handle (for a job object), and only then does it run.
/// </summary>
internal sealed class ConPty : IDisposable
{
    private IntPtr console;
    private int consoleClosed;

    private ConPty(IntPtr console, SafeFileHandle input, SafeFileHandle output, SafeProcessHandle process, int pid)
    {
        this.console = console;
        Input = input;
        Output = output;
        Process = process;
        Pid = pid;
    }

    /// <summary>What the process reads as its keyboard: write UTF-8 text (and VT input sequences) here.</summary>
    public SafeFileHandle Input { get; }

    /// <summary>What the process shows: UTF-8 text with VT sequences. It ends once the pseudoconsole is closed.</summary>
    public SafeFileHandle Output { get; }

    public SafeProcessHandle Process { get; }

    public int Pid { get; }

    /// <summary>
    /// Starts <paramref name="commandLine"/> in a new pseudoconsole of <paramref name="cols"/> x <paramref name="rows"/>.
    /// <paramref name="environment"/> is a whole environment block ("NAME=value\0...\0"). When the callback throws, the
    /// process is ended and the exception goes to the caller. A failed CreateProcess is a Win32Exception.
    /// </summary>
    public static ConPty Start(string commandLine, string workingDirectory, string environment, short cols, short rows,
        Action<IntPtr>? onProcessStarted)
    {
        SafeFileHandle? inputRead = null, inputWrite = null, outputRead = null, outputWrite = null;
        IntPtr console = IntPtr.Zero, attributes = IntPtr.Zero, environmentBlock = IntPtr.Zero;
        var info = default(ProcessInformation);
        bool done = false;
        try
        {
            if (!CreatePipe(out inputRead, out inputWrite, IntPtr.Zero, 0) || !CreatePipe(out outputRead, out outputWrite, IntPtr.Zero, 0))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Creating the terminal's pipes failed.");
            int result = CreatePseudoConsole(new Coord(cols, rows), inputRead, outputWrite, 0, out console);
            if (result != 0)
                throw new Win32Exception(result, $"CreatePseudoConsole failed (0x{result:X8}); it needs Windows 10 1809 or later.");

            IntPtr size = IntPtr.Zero;
            InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref size);
            attributes = Marshal.AllocHGlobal(size);
            if (!InitializeProcThreadAttributeList(attributes, 1, 0, ref size))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "InitializeProcThreadAttributeList failed.");
            if (!UpdateProcThreadAttribute(attributes, 0, (IntPtr)ProcThreadAttributePseudoConsole, console, IntPtr.Size, IntPtr.Zero, IntPtr.Zero))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "UpdateProcThreadAttribute failed.");

            var startup = new StartupInfoEx { AttributeList = attributes };
            startup.StartupInfo.Size = Marshal.SizeOf<StartupInfoEx>();
            // Without this a child can inherit the host's own redirected standard handles instead of the pseudoconsole's.
            startup.StartupInfo.Flags = StartfUseStdHandles;
            environmentBlock = Marshal.StringToHGlobalUni(environment);
            var line = new StringBuilder(commandLine, commandLine.Length + 1);
            if (!CreateProcessW(null, line, IntPtr.Zero, IntPtr.Zero, false,
                    ExtendedStartupInfoPresent | CreateUnicodeEnvironment | CreateSuspended,
                    environmentBlock, workingDirectory, ref startup, out info))
            {
                int error = Marshal.GetLastWin32Error();
                throw new Win32Exception(error, $"Starting {commandLine} in {workingDirectory} failed: {new Win32Exception(error).Message}");
            }

            var process = new SafeProcessHandle(info.Process, ownsHandle: true);
            using var thread = new SafeProcessHandle(info.Thread, ownsHandle: true); // a thread handle; closed the same way
            try
            {
                onProcessStarted?.Invoke(info.Process);
            }
            catch
            {
                TerminateProcess(process, 1);
                process.Dispose();
                throw;
            }
            if (ResumeThread(thread) == uint.MaxValue)
            {
                int error = Marshal.GetLastWin32Error();
                TerminateProcess(process, 1);
                process.Dispose();
                throw new Win32Exception(error, "The terminal's process could not be resumed.");
            }
            done = true;
            return new ConPty(console, inputWrite, outputRead, process, info.ProcessId);
        }
        finally
        {
            // The pseudoconsole keeps its own copies of its pipe ends.
            inputRead?.Dispose();
            outputWrite?.Dispose();
            if (attributes != IntPtr.Zero)
            {
                DeleteProcThreadAttributeList(attributes);
                Marshal.FreeHGlobal(attributes);
            }
            if (environmentBlock != IntPtr.Zero) Marshal.FreeHGlobal(environmentBlock);
            if (!done)
            {
                if (console != IntPtr.Zero) ClosePseudoConsole(console);
                inputWrite?.Dispose();
                outputRead?.Dispose();
            }
        }
    }

    /// <summary>Changes the console's size; false when it is closed or the call failed.</summary>
    public bool Resize(short cols, short rows)
    {
        if (Volatile.Read(ref consoleClosed) != 0) return false;
        return ResizePseudoConsole(console, new Coord(cols, rows)) == 0;
    }

    /// <summary>
    /// Closes the pseudoconsole once: the processes still attached to it are closed, and <see cref="Output"/> ends after the
    /// last output. It can block until that output is read, so call it off the reader's thread.
    /// </summary>
    public void CloseConsole()
    {
        if (Interlocked.Exchange(ref consoleClosed, 1) == 0) ClosePseudoConsole(console);
    }

    /// <summary>Waits for the process to end; false when the time ran out.</summary>
    public bool WaitForExit(uint milliseconds = Infinite) => WaitForSingleObject(Process, milliseconds) == 0;

    /// <summary>The exit code, or null while the process runs.</summary>
    public int? ExitCode() => GetExitCodeProcess(Process, out uint code) && code != StillActive ? unchecked((int)code) : null;

    /// <summary>Ends the process at once.</summary>
    public void Kill() => TerminateProcess(Process, 1);

    public void Dispose()
    {
        CloseConsole();
        Input.Dispose();
        Output.Dispose();
        Process.Dispose();
    }

    /// <summary>
    /// The host's environment with <paramref name="changes"/> applied (an empty value removes the variable), as a
    /// CreateProcess environment block sorted by name.
    /// </summary>
    public static string EnvironmentBlock(IReadOnlyDictionary<string, string> changes)
    {
        var variables = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (System.Collections.DictionaryEntry entry in Environment.GetEnvironmentVariables())
            variables[(string)entry.Key] = (string?)entry.Value ?? "";
        foreach ((string name, string value) in changes)
        {
            if (value.Length == 0) variables.Remove(name);
            else variables[name] = value;
        }
        var block = new StringBuilder();
        foreach ((string name, string value) in variables)
        {
            if (name.Length == 0 || name.Contains('\0') || value.Contains('\0')) continue;
            block.Append(name).Append('=').Append(value).Append('\0');
        }
        return block.Append('\0').ToString();
    }

    private const uint ExtendedStartupInfoPresent = 0x00080000, CreateUnicodeEnvironment = 0x00000400, CreateSuspended = 0x00000004;
    private const int StartfUseStdHandles = 0x00000100;
    private const int ProcThreadAttributePseudoConsole = 0x00020016;
    private const uint Infinite = 0xFFFFFFFF, StillActive = 259;

    [StructLayout(LayoutKind.Sequential)]
    private readonly struct Coord(short x, short y)
    {
        public readonly short X = x;
        public readonly short Y = y;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo
    {
        public int Size;
        public IntPtr Reserved, Desktop, Title;
        public int X, Y, XSize, YSize, XCountChars, YCountChars, FillAttribute, Flags;
        public short ShowWindow, Reserved2;
        public IntPtr Reserved2Pointer, StdInput, StdOutput, StdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct StartupInfoEx
    {
        public StartupInfo StartupInfo;
        public IntPtr AttributeList;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInformation
    {
        public IntPtr Process, Thread;
        public int ProcessId, ThreadId;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CreatePipe(out SafeFileHandle read, out SafeFileHandle write, IntPtr attributes, int size);

    [DllImport("kernel32.dll")]
    private static extern int CreatePseudoConsole(Coord size, SafeFileHandle input, SafeFileHandle output, uint flags, out IntPtr console);

    [DllImport("kernel32.dll")]
    private static extern int ResizePseudoConsole(IntPtr console, Coord size);

    [DllImport("kernel32.dll")]
    private static extern void ClosePseudoConsole(IntPtr console);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool InitializeProcThreadAttributeList(IntPtr list, int count, int flags, ref IntPtr size);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool UpdateProcThreadAttribute(IntPtr list, uint flags, IntPtr attribute, IntPtr value, IntPtr size,
        IntPtr previousValue, IntPtr returnSize);

    [DllImport("kernel32.dll")]
    private static extern void DeleteProcThreadAttributeList(IntPtr list);

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CreateProcessW(string? application, StringBuilder commandLine, IntPtr processAttributes,
        IntPtr threadAttributes, bool inheritHandles, uint flags, IntPtr environment, string? directory,
        ref StartupInfoEx startup, out ProcessInformation information);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint ResumeThread(SafeProcessHandle thread);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateProcess(SafeProcessHandle process, uint exitCode);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint WaitForSingleObject(SafeProcessHandle handle, uint milliseconds);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetExitCodeProcess(SafeProcessHandle process, out uint exitCode);
}
