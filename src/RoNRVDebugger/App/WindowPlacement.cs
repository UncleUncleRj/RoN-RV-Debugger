namespace RoNRVDebugger;

/// <summary>The window's normal (restored) rectangle in workspace coordinates, physical pixels, and whether it was maximized.</summary>
internal sealed record WindowPlacement(int X, int Y, int W, int H, bool Maximized);
