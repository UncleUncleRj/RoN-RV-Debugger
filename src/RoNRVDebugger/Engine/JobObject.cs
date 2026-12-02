using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace RoNRVDebugger;

/// <summary>
/// A Windows job object that kills every process in it when it closes (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE): the backstop
/// that ends the engine and what it starts (the game) even when the program itself is killed. The orderly way out stays
/// the engine's shutdown; this only catches what is left. The terminal's process is never put in it: everything it starts
/// would join, and closing the program would then also close a browser Claude Code opened.
/// </summary>
public sealed class JobObject : IDisposable
{
    private readonly SafeFileHandle handle;

    /// <summary>Creates the job. Win32Exception when Windows refuses.</summary>
    public JobObject()
    {
        handle = CreateJobObjectW(0, null);
        if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error(), "Creating the job object failed");
        var limits = new ExtendedLimitInformation { Basic = new BasicLimitInformation { LimitFlags = KillOnJobClose } };
        if (!SetInformationJobObject(handle, ExtendedLimitInformationClass, ref limits, Marshal.SizeOf<ExtendedLimitInformation>()))
        {
            int error = Marshal.GetLastWin32Error();
            handle.Dispose();
            throw new Win32Exception(error, "Setting kill-on-close on the job object failed");
        }
    }

    /// <summary>
    /// Puts a process in the job; the processes it starts from then on join it too. <paramref name="processHandle"/> needs
    /// PROCESS_SET_QUOTA and PROCESS_TERMINATE (a handle from CreateProcess or <see cref="Process.Handle"/> has both).
    /// </summary>
    public void Assign(nint processHandle)
    {
        ObjectDisposedException.ThrowIf(handle.IsClosed, this);
        if (!AssignProcessToJobObject(handle, processHandle))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "Putting a process in the job object failed");
    }

    /// <summary>Puts a started process in the job.</summary>
    public void Assign(Process process) => Assign(process.Handle);

    /// <summary>Closes the job, which kills every process still in it. Safe to call more than once.</summary>
    public void Dispose() => handle.Dispose();

    private const int ExtendedLimitInformationClass = 9; // JobObjectExtendedLimitInformation
    private const uint KillOnJobClose = 0x2000;          // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimitInformation
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public nuint MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public nuint Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimitInformation
    {
        public BasicLimitInformation Basic;
        public IoCounters Io;
        public nuint ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern SafeFileHandle CreateJobObjectW(nint attributes, string? name);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(SafeFileHandle job, int infoClass, ref ExtendedLimitInformation info, int length);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, nint process);
}
