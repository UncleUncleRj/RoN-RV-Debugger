using System.Diagnostics.CodeAnalysis;

namespace RoNRVDebugger;

/// <summary>
/// One copy of the program at a time: a named mutex that exists while the first copy holds it.
/// It is never owned, only held open, so it can be released from any thread.
/// </summary>
internal sealed class SingleInstance : IDisposable
{
    /// <summary>The program's own name; the mutex is Local\RoN-RV-Debugger.</summary>
    public const string ProgramName = "RoN-RV-Debugger";

    private readonly Mutex mutex;

    private SingleInstance(Mutex mutex) => this.mutex = mutex;

    /// <summary>
    /// Takes the name for this process. False while another holder keeps it open (that copy is running).
    /// A name without a namespace goes in Local\ (this logon session).
    /// </summary>
    public static bool TryAcquire(string name, [NotNullWhen(true)] out SingleInstance? instance)
    {
        instance = null;
        string full = name.Contains('\\') ? name : @"Local\" + name;
        Mutex mutex;
        bool createdNew;
        try { mutex = new Mutex(initiallyOwned: false, full, out createdNew); }
        catch (Exception e) when (e is UnauthorizedAccessException or WaitHandleCannotBeOpenedException)
        {
            return false; // it exists, made by a copy that runs with other rights
        }
        if (!createdNew)
        {
            mutex.Dispose();
            return false;
        }
        instance = new SingleInstance(mutex);
        return true;
    }

    public void Dispose() => mutex.Dispose();
}
