namespace RoNRVDebugger;

/// <summary>
/// Puts a downloaded program file in the running exe's place, so that a whole program is at the exe's path at every
/// moment but the one between two renames. <see cref="StageAsync"/> copies the download to &lt;exe&gt;.new and checks it
/// there; <see cref="Commit"/> renames the exe to &lt;exe&gt;.old and the copy to the exe's name. Windows lets a running
/// exe be renamed, not overwritten.
/// </summary>
internal static class ExeSwapper
{
    private const string FolderCannotBeWritten = AppUpdateException.Prefix + "its folder cannot be written. Move " +
        AppAsset.Name + " to a folder you can write to, or download the new version from GitHub.";

    public static string OldPath(string exe) => exe + ".old";

    public static string NewPath(string exe) => exe + ".new";

    /// <summary>
    /// Copies the download to .new beside the exe and checks its size and SHA-256. Nothing else is touched, and on a
    /// failure (AppUpdateException) no .new is left. <paramref name="copy"/> replaces File.Copy.
    /// </summary>
    public static async Task StageAsync(string download, AppAsset asset, string exe, Action<string, string>? copy = null)
    {
        string staged = NewPath(exe);
        try { File.Delete(staged); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw CannotDelete(staged, e);
        }
        try
        {
            (copy ?? File.Copy)(download, staged);
            if (!await AppDownloader.MatchesAsync(staged, asset).ConfigureAwait(false))
                throw new AppUpdateException(AppUpdateException.Prefix + "the downloaded file did not match what GitHub reported.");
        }
        catch (Exception e)
        {
            Discard(exe);
            if (e is AppUpdateException) throw;
            throw Because(e);
        }
    }

    /// <summary>
    /// The two renames, after <see cref="StageAsync"/>. When the second fails the exe is put back; when that fails too
    /// the exception is <see cref="AppUpdateException.Final"/> and .old, the only whole program, stays. An .old from an
    /// earlier update is replaced: the program asking runs from the exe, so it is not needed. No .new is left.
    /// <paramref name="move"/> replaces File.Move.
    /// </summary>
    public static void Commit(string exe, Action<string, string>? move = null)
    {
        move ??= File.Move;
        string old = OldPath(exe), name = Path.GetFileName(exe);
        try
        {
            // Without a program at the exe's path, .old may be the only one there is.
            if (!File.Exists(exe)) throw new AppUpdateException(AppUpdateException.Prefix + name + " is not where it was.");
            try { File.Delete(old); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                throw CannotDelete(old, e);
            }
            try { move(exe, old); }
            catch (Exception e) { throw Because(e); }
            try { move(NewPath(exe), exe); }
            catch (Exception e)
            {
                try { move(old, exe); }
                catch (Exception back)
                {
                    HostLog.Write($"The exe could not be replaced ({e.Message}) nor put back ({back.Message}).");
                    throw new AppUpdateException(AppUpdateException.Prefix + "the old version could not be put back. " +
                        $"Close the program, delete {name} if there is a broken one, then rename {Path.GetFileName(old)} " +
                        $"to {name}.", back) { Final = true };
                }
                throw Because(e);
            }
        }
        finally
        {
            Discard(exe); // renamed away already when all went well
        }
    }

    /// <summary>Removes a .new that an interrupted or refused update left; what cannot be removed waits.</summary>
    public static void Discard(string exe)
    {
        try { File.Delete(NewPath(exe)); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            HostLog.Write($"{NewPath(exe)} is left: {e.Message}");
        }
    }

    private static AppUpdateException Because(Exception e) => e is UnauthorizedAccessException
        ? new AppUpdateException(FolderCannotBeWritten, e)
        : new AppUpdateException(AppUpdateException.Prefix + e.Message, e);

    private static AppUpdateException CannotDelete(string file, Exception inner) => new(AppUpdateException.Prefix +
        $"{Path.GetFileName(file)} from an earlier update cannot be deleted. Close what uses it, or restart the PC, " +
        "and try again.", inner);

    /// <summary>Removes the .old exe, retrying while the old process exits; true when it is gone.</summary>
    public static async Task<bool> CleanUpOldAsync(string exe, TimeSpan patience)
    {
        DateTime deadline = DateTime.UtcNow + patience;
        while (File.Exists(exe)) // without it, .old may be the only program there is
        {
            try
            {
                File.Delete(OldPath(exe));
                return true;
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                if (DateTime.UtcNow >= deadline) return false;
            }
            await Task.Delay(250).ConfigureAwait(false);
        }
        return false;
    }
}
