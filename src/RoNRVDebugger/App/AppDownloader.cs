using System.Net.Http.Headers;
using System.Security.Cryptography;

namespace RoNRVDebugger;

/// <summary>
/// Downloads a release's program file into &lt;root&gt;\v&lt;version&gt;\: written as .part, and given its name only once
/// its size and SHA-256 match what GitHub reported. A download without data for <paramref name="stall"/> is given up.
/// </summary>
internal sealed class AppDownloader(HttpClient http, string root, TimeSpan? stall = null)
{
    private const string Part = ".part";

    private readonly TimeSpan stall = stall ?? TimeSpan.FromSeconds(60);

    /// <summary>
    /// The checked file's path; one left by an earlier start is used again. <paramref name="progress"/> gets the bytes
    /// so far. AppUpdateException when it fails (nothing is left behind); OperationCanceledException when cancelled.
    /// </summary>
    public async Task<string> DownloadAsync(string version, AppAsset asset, Action<long>? progress, CancellationToken cancel)
    {
        // The folder's name is made from the version's numbers, never from text of the release.
        string folder = Path.Combine(root, "v" + version);
        string file = Path.Combine(folder, AppAsset.Name), part = file + Part;
        try
        {
            if (File.Exists(file) && await MatchesAsync(file, asset, cancel).ConfigureAwait(false)) return file;
            Directory.CreateDirectory(folder);
            await FetchAsync(asset, part, progress, cancel).ConfigureAwait(false);
            if (!await MatchesAsync(part, asset, cancel).ConfigureAwait(false))
                throw new AppUpdateException("The download did not match the size and checksum GitHub reported.");
            File.Move(part, file, overwrite: true);
            return file;
        }
        catch (Exception e) when (e is HttpRequestException or IOException or UnauthorizedAccessException ||
            (e is OperationCanceledException && !cancel.IsCancellationRequested))
        {
            string why = e is OperationCanceledException ? $"No data for {stall.TotalSeconds:0} s." : e.Message;
            throw new AppUpdateException("The download broke off: " + why, e);
        }
        finally
        {
            TryDelete(part); // gone already when it was renamed
        }
    }

    private async Task FetchAsync(AppAsset asset, string part, Action<long>? progress, CancellationToken cancel)
    {
        using var quiet = CancellationTokenSource.CreateLinkedTokenSource(cancel);
        quiet.CancelAfter(stall);
        using var request = new HttpRequestMessage(HttpMethod.Get, asset.Url);
        request.Headers.UserAgent.Add(new ProductInfoHeaderValue(UpdateCheck.UserAgent, HostContext.Version));
        using HttpResponseMessage response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, quiet.Token)
            .ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
            throw new AppUpdateException($"The download failed: GitHub answered {(int)response.StatusCode}.");
        await using Stream source = await response.Content.ReadAsStreamAsync(quiet.Token).ConfigureAwait(false);
        await using var target = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None);
        byte[] buffer = new byte[81920];
        long total = 0;
        while (true)
        {
            quiet.CancelAfter(stall);
            int read = await source.ReadAsync(buffer, quiet.Token).ConfigureAwait(false);
            if (read == 0) return;
            total += read;
            if (total > asset.Size) throw new AppUpdateException("The download is larger than GitHub reported.");
            await target.WriteAsync(buffer.AsMemory(0, read), quiet.Token).ConfigureAwait(false);
            progress?.Invoke(total);
        }
    }

    /// <summary>Whether the file has the asset's size and SHA-256.</summary>
    public static async Task<bool> MatchesAsync(string file, AppAsset asset, CancellationToken cancel = default)
    {
        await using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length != asset.Size) return false;
        byte[] hash = await SHA256.HashDataAsync(stream, cancel).ConfigureAwait(false);
        return Convert.ToHexString(hash).Equals(asset.Sha256, StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>
    /// Removes partial downloads and the downloads that are not newer than <paramref name="running"/> (the one just
    /// installed among them). What cannot be removed waits for the next start.
    /// </summary>
    public static void CleanUp(string root, string running)
    {
        try
        {
            if (!Directory.Exists(root)) return;
            foreach (string part in Directory.GetFiles(root, "*" + Part, SearchOption.AllDirectories)) TryDelete(part);
            foreach (string folder in Directory.GetDirectories(root))
            {
                if (UpdateCheck.IsNewer(Path.GetFileName(folder), running)) continue;
                try { Directory.Delete(folder, recursive: true); }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException)
                {
                    HostLog.Write($"An old download is left at {folder}: {e.Message}");
                }
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            HostLog.Write($"Clearing old downloads failed: {e.Message}");
        }
    }

    private static void TryDelete(string file)
    {
        try { File.Delete(file); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }
}
