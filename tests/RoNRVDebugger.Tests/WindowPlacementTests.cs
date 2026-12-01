namespace RoNRVDebugger.Tests;

public sealed class WindowPlacementTests
{
    private const int ShowNormal = 1, ShowMinimized = 2, ShowMaximized = 3, RestoreToMaximized = 2;

    [Theory]
    [InlineData(ShowNormal, 0, false)]
    [InlineData(ShowMaximized, 0, true)]
    [InlineData(ShowMinimized, RestoreToMaximized, true)]
    [InlineData(ShowMinimized, 0, false)]
    public void Saved_placement_keeps_the_restore_rectangle_and_maximized_state(int showCmd, int flags, bool maximized)
    {
        var native = new DesktopWindow.NativePlacement
        {
            ShowCmd = showCmd,
            Flags = flags,
            Normal = new DesktopWindow.Rect { Left = -1200, Top = 40, Right = 200, Bottom = 940 }
        };

        Assert.Equal(new WindowPlacement(-1200, 40, 1400, 900, maximized), DesktopWindow.ToSettings(native));
    }

    [Theory]
    [InlineData(false, ShowNormal)]
    [InlineData(true, ShowMaximized)]
    public void Restored_placement_opens_normal_or_maximized(bool maximized, int showCmd)
    {
        DesktopWindow.NativePlacement native = DesktopWindow.ToNative(new WindowPlacement(10, 20, 800, 600, maximized));

        Assert.Equal(44, native.Length);
        Assert.Equal(showCmd, native.ShowCmd);
        Assert.Equal(new DesktopWindow.Rect { Left = 10, Top = 20, Right = 810, Bottom = 620 }, native.Normal);
    }
}
