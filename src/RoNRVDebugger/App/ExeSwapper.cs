namespace RoNRVDebugger;

/// <summary>
/// Puts a downloaded program file in the running exe's place. Windows lets a running exe be renamed, not overwritten:
/// the exe becomes &lt;exe&gt;.old, which the next copy removes.
/// </summary>
internal static class ExeSwapper
{
    private const string Failed = "RoN-RV-Debugger could not be updated: ";

    private const string FolderCannotBeWritten = Failed + "its folder cannot be written. Move " + AppAsset.Name +
        " to a folder you can write to, or download the new version from GitHub.";

    public static string OldPath(string exe) => exe + ".old";

    /// <summary>
    /// Checks the download again, renames the exe to .old and copies the download to the exe's path; when the copy
    /// fails the exe is put back. AppUpdateException says what happened. <paramref name="copy"/> replaces File.Copy.
    /// </summary>
    public static async Task SwapAsync(string download, AppAsset asset, string exe, Action<string, string>? copy = null)
    {
        bool matches;
        try { matches = await AppDownloader.MatchesAsync(download, asset).ConfigureAwait(false); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new AppUpdateException(Failed + "the downloaded file cannot be read: " + e.Message, e);
        }
        if (!matches) throw new AppUpdateException(Failed + "the downloaded file did not match what GitHub reported.");

        string old = OldPath(exe);
        try { File.Delete(old); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new AppUpdateException(Failed + $"{Path.GetFileName(old)} from an earlier update cannot be deleted. " +
                "Close what uses it, or restart the PC, and try again.", e);
        }
        try { File.Move(exe, old); }
        catch (UnauthorizedAccessException e) { throw new AppUpdateException(FolderCannotBeWritten, e); }
        catch (IOException e) { throw new AppUpdateException(Failed + e.Message, e); }

        try { (copy ?? File.Copy)(download, exe); }
        catch (Exception e)
        {
            string why = e is UnauthorizedAccessException ? FolderCannotBeWritten : Failed + e.Message;
            try { File.Move(old, exe, overwrite: true); }
            catch (Exception back) when (back is IOException or UnauthorizedAccessException)
            {
                HostLog.Write($"The old exe could not be put back: {back.Message}");
                why += $" The old version could not be put back either: rename {Path.GetFileName(old)} to " +
                    $"{Path.GetFileName(exe)}.";
            }
            throw new AppUpdateException(why, e);
        }
    }

    /// <summary>Removes the .old exe, retrying while the old process exits; true when it is gone.</summary>
    public static async Task<bool> CleanUpOldAsync(string exe, TimeSpan patience)
    {
        DateTime deadline = DateTime.UtcNow + patience;
        while (true)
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
    }
}
