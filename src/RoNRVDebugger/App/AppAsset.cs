using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>A release's program file as GitHub describes it: where it downloads from, its size and its SHA-256.</summary>
internal sealed record AppAsset(string Url, long Size, string Sha256)
{
    /// <summary>The program's file name, on disk and as the release's asset.</summary>
    public const string Name = "RoN-Debugger.exe";

    /// <summary>The only addresses an update downloads from.</summary>
    public const string UrlPrefix = UpdateCheck.ReleasesUrl + "download/";

    private const string DigestPrefix = "sha256:";

    /// <summary>
    /// The release's asset named <see cref="Name"/>, or null when it has none with a size, a SHA-256 digest and an
    /// address under <see cref="UrlPrefix"/> (as it would be requested, so no ".." leads elsewhere).
    /// </summary>
    public static AppAsset? FromRelease(JsonElement release)
    {
        if (!release.TryGetProperty("assets", out JsonElement assets) || assets.ValueKind != JsonValueKind.Array) return null;
        foreach (JsonElement asset in assets.EnumerateArray())
        {
            if (asset.ValueKind != JsonValueKind.Object || Text(asset, "name") != Name) continue;
            if (!asset.TryGetProperty("size", out JsonElement size) || size.ValueKind != JsonValueKind.Number ||
                !size.TryGetInt64(out long bytes) || bytes <= 0)
                return null;
            string? digest = Text(asset, "digest");
            if (digest is null || !digest.StartsWith(DigestPrefix, StringComparison.Ordinal)) return null;
            string hash = digest[DigestPrefix.Length..];
            if (hash.Length != 64 || !hash.All(char.IsAsciiHexDigit)) return null;
            if (!Uri.TryCreate(Text(asset, "browser_download_url"), UriKind.Absolute, out Uri? url) ||
                !url.AbsoluteUri.StartsWith(UrlPrefix, StringComparison.Ordinal))
                return null;
            return new AppAsset(url.AbsoluteUri, bytes, hash);
        }
        return null;
    }

    private static string? Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
}
