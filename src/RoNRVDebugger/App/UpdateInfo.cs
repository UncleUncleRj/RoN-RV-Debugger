namespace RoNRVDebugger;

/// <summary>
/// A newer release on GitHub: its version (the tag without its v), its release page, and its program file when it has
/// one this program can install.
/// </summary>
internal sealed record UpdateInfo(string Version, string Url, AppAsset? Asset = null);
