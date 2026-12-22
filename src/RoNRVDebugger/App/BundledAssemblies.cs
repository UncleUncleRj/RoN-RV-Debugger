using System.Reflection;

namespace RoNRVDebugger;

/// <summary>
/// A single-file exe reads each assembly from itself, by its path, when it is first used. Once another file sits at
/// that path, a first use would read the wrong bytes, so everything the program refers to is loaded beforehand.
/// </summary>
internal static class BundledAssemblies
{
    public static void Load()
    {
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var queue = new Queue<Assembly>(AppDomain.CurrentDomain.GetAssemblies());
        while (queue.TryDequeue(out Assembly? assembly))
            foreach (AssemblyName name in assembly.GetReferencedAssemblies())
            {
                if (!seen.Add(name.FullName)) continue;
                try { queue.Enqueue(Assembly.Load(name)); }
                catch (Exception e) when (e is IOException or BadImageFormatException) { } // not shipped: never used
            }
    }
}
