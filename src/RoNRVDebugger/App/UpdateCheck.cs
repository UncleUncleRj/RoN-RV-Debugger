using System.Net.Http.Headers;
using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// The look for a new version at program start (the window only, not --browser or --verify-host): GitHub's latest
/// release of RoN-RV-Debugger (drafts and pre-releases are not "latest"), whose tag is the version with a v (1.0.1 =
/// v1.0.1). A tag newer than this program sets <see cref="HostContext.Update"/> and sends the host event of type
/// update. When the release has a program file and this copy can install it (<see cref="AppUpdater.CanUpdate"/>), an
/// <see cref="AppUpdater"/> downloads it at once; otherwise the page shows "Update available", which opens the release
/// page (POST /host/open {"what":"update"}). Any failure (offline, rate limit, no release) only goes to the host log.
/// </summary>
internal static class UpdateCheck
{
    public const string LatestUrl = "https://api.github.com/repos/UncleUncleRj/RoN-RV-Debugger/releases/latest";

    /// <summary>Every release page starts with this; the only kind of address the update link may open.</summary>
    public const string ReleasesUrl = "https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/";

    /// <summary>The program's name in the User-Agent of its requests to GitHub.</summary>
    public const string UserAgent = "RoN-RV-Debugger";

    /// <summary>Below the home folder: the downloaded updates.</summary>
    public const string DownloadFolder = "app-update";

    private static readonly TimeSpan Timeout = TimeSpan.FromSeconds(15);

    /// <summary>Runs the check in the background; the result reaches the page by the host event.</summary>
    public static void Start(HostContext ctx, string? dev, string? exePath) => _ = Task.Run(async () =>
    {
        try
        {
            using var http = new HttpClient { Timeout = Timeout };
            UpdateInfo? update = await CheckAsync(http, HostContext.Version).ConfigureAwait(false);
            if (update is null) return;
            ctx.Update = update;
            HostLog.Write($"Update available: {update.Version} ({update.Url}).");
            if (AppUpdater.CanUpdate(update, dev, exePath))
            {
                // No time limit on the whole download (it gives up on silence instead); the client lives with the program.
                var download = new AppDownloader(new HttpClient { Timeout = System.Threading.Timeout.InfiniteTimeSpan },
                    Path.Combine(ctx.Home, DownloadFolder));
                ctx.Updater = new AppUpdater(update, download, exePath!, () => ctx.UpdateWindow, ctx.PublishUpdateView);
                ctx.Updater.Start();
            }
            ctx.PublishUpdate();
        }
        catch (Exception e)
        {
            HostLog.Write($"The look for a new version failed: {e.Message}");
        }
    });

    /// <summary>The latest release when it is newer than <paramref name="current"/>, else null.</summary>
    public static async Task<UpdateInfo?> CheckAsync(HttpClient http, string current, CancellationToken cancel = default)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, LatestUrl);
        request.Headers.UserAgent.Add(new ProductInfoHeaderValue(UserAgent, current));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        using HttpResponseMessage response = await http.SendAsync(request, cancel).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
        {
            HostLog.Write($"The look for a new version: GitHub answered {(int)response.StatusCode}.");
            return null;
        }
        using JsonDocument release = JsonDocument.Parse(await response.Content.ReadAsStreamAsync(cancel).ConfigureAwait(false));
        return FromRelease(release.RootElement, current);
    }

    /// <summary>The release's update when its tag is newer than <paramref name="current"/>, else null.</summary>
    public static UpdateInfo? FromRelease(JsonElement release, string current)
    {
        if (release.ValueKind != JsonValueKind.Object || !release.TryGetProperty("tag_name", out JsonElement tag) ||
            tag.ValueKind != JsonValueKind.String || Parse(tag.GetString()) is not { } latest || Parse(current) is not { } now)
            return null;
        if (Compare(latest, now) <= 0) return null;
        string? page = release.TryGetProperty("html_url", out JsonElement url) && url.ValueKind == JsonValueKind.String
            ? url.GetString() : null;
        if (page is null || !page.StartsWith(ReleasesUrl, StringComparison.Ordinal)) page = ReleasesUrl + "latest";
        return new UpdateInfo(string.Join('.', latest), page, AppAsset.FromRelease(release));
    }

    /// <summary>True when <paramref name="tag"/> (v1.0.10, 1.0.10, v.1.0.10) names a newer version than <paramref name="current"/>.</summary>
    public static bool IsNewer(string tag, string current) =>
        Parse(tag) is { } a && Parse(current) is { } b && Compare(a, b) > 0;

    /// <summary>A version's numbers: v1.2.3 → [1, 2, 3]; a pre-release or build suffix (-rc1, +abc) is ignored; null when not a version.</summary>
    private static int[]? Parse(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        string v = text.Trim();
        if (v.StartsWith('v') || v.StartsWith('V')) v = v[1..];
        v = v.TrimStart('.');
        int cut = v.IndexOfAny(['-', '+', ' ']);
        if (cut >= 0) v = v[..cut];
        string[] parts = v.Split('.');
        if (parts.Length is 0 or > 4) return null;
        var numbers = new int[parts.Length];
        for (int i = 0; i < parts.Length; i++)
            if (!int.TryParse(parts[i], System.Globalization.NumberStyles.None, null, out numbers[i])) return null;
        return numbers;
    }

    /// <summary>Compares number by number; a missing number counts as 0 (1.0 = 1.0.0).</summary>
    private static int Compare(int[] a, int[] b)
    {
        for (int i = 0; i < Math.Max(a.Length, b.Length); i++)
        {
            int x = i < a.Length ? a[i] : 0, y = i < b.Length ? b[i] : 0;
            if (x != y) return x.CompareTo(y);
        }
        return 0;
    }
}
