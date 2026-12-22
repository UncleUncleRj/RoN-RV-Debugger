using System.Collections.Concurrent;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace RoNRVDebugger;

/// <summary>
/// The program's window: a native Win32 window whose WebView2 shows the host's page at http://127.0.0.1:&lt;port&gt;/,
/// without WinForms or WPF. The page loads straight from the loopback server, so its streams never pass through WebView2.
/// </summary>
internal sealed class DesktopWindow : IHotKeys, IUpdateWindow
{
    public const string ClassName = "RoNRVDebuggerWindow";
    public const string RuntimeDownloadUrl = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";

    private const string Title = "RoN: Revived - Debugger";     // the title bar
    private const uint DispatchMessageId = 0x8001; // WM_APP + 1: run the queued continuations
    private static readonly Color Background = Color.FromArgb(20, 22, 25);
    private static readonly HashSet<string> EditingMenuItems = new(StringComparer.Ordinal)
    {
        "undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "pasteAsPlainText", "selectAll", "emoji", "spellCheck"
    };

    /// <summary>Run in the page by --verify-host: does the page reach the host API with its cookie, and in which mode?</summary>
    private const string VerifyScript = """
        (() => {
          const meta = document.querySelector('meta[name="rvdbg-mode"]');
          const send = (status, info) => chrome.webview.postMessage({ type: 'rvdbg-verify', status,
            mode: meta ? meta.content : null, version: info && info.version ? info.version : null });
          fetch('/host/info', { cache: 'no-store' })
            .then(r => r.ok ? r.json().then(info => send(r.status, info)) : send(r.status, null))
            .catch(() => send(0, null));
        })();
        """;

    private readonly HostServer server;
    private readonly HostContext context;
    private readonly bool verify;
    private readonly bool dev;
    private readonly string profile;
    private readonly WindowProc procedure;
    private readonly ConcurrentQueue<(SendOrPostCallback Callback, object? State)> callbacks = new();
    private CoreWebView2Controller? controller;
    private nint handle;
    private bool closed;
    private bool verified;
    private Exception? failure;
    private bool fullScreen;
    private NativePlacement placementBeforeFullScreen;
    private nint styleBeforeFullScreen;
    private DateTime lastReload = DateTime.MinValue;
    private readonly HashSet<int> hotKeysRegistered = [];

    /// <summary>Keeps the window procedure rooted for the window's whole life.</summary>
    public DesktopWindow(HostServer server, HostContext context, Options options)
    {
        this.server = server;
        this.context = context;
        verify = options.VerifyHost;
        dev = options.Dev is not null;
        // --verify-host uses a throwaway profile, deleted afterwards.
        profile = verify
            ? Path.Combine(Path.GetTempPath(), "RoN-RV-Debugger-verify-" + Guid.NewGuid().ToString("N"))
            : Path.Combine(context.Home, "webview");
        procedure = HandleMessage;
    }

    /// <summary>The installed WebView2 Runtime's version, or null with the reason when there is none.</summary>
    public static string? RuntimeVersion(out string? problem)
    {
        problem = null;
        try
        {
            string? version = CoreWebView2Environment.GetAvailableBrowserVersionString(null);
            if (!string.IsNullOrEmpty(version)) return version;
            problem = "no WebView2 Runtime is installed";
        }
        catch (Exception e)
        {
            problem = e.Message;
        }
        return null;
    }

    /// <summary>Brings a running copy's window forward. False when there is no such window (yet).</summary>
    public static bool BringExistingForward()
    {
        nint window = FindWindowW(ClassName, null);
        if (window == 0) return false;
        if (IsIconic(window)) ShowWindow(window, SwRestore);
        SetForegroundWindow(window);
        return true;
    }

    /// <summary>Creates the window, starts WebView2 on this STA thread and pumps messages until the window is gone.</summary>
    public void Run()
    {
        try
        {
            CreateWindow();
            SynchronizationContext.SetSynchronizationContext(new WindowContext(this));
            context.PickFolder = PickFolderAsync;
            context.HotKeys = this;
            context.UpdateWindow = this;
            Show();
            InitializeWebView();
            if (verify) VerifyWithinDeadline();
            int result;
            while ((result = GetMessageW(out var message, 0, 0, 0)) > 0)
            {
                TranslateMessage(ref message);
                DispatchMessageW(ref message);
            }
            if (result < 0) throw new Win32Exception(Marshal.GetLastWin32Error());
        }
        finally
        {
            context.PickFolder = null;
            context.HotKeys = null;
            context.UpdateWindow = null;
            SynchronizationContext.SetSynchronizationContext(null);
            // No message loop is left: whoever waits for the window's thread gets the answer for a closed window.
            closed = true;
            while (callbacks.TryDequeue(out var callback)) callback.Callback(callback.State);
            if (verify) DeleteProfile();
        }
        if (failure is not null) throw new InvalidOperationException(failure.Message, failure);
        if (verify && !verified) throw new InvalidOperationException("The window closed before the check finished.");
    }

    private void CreateWindow()
    {
        nint instance = GetModuleHandleW(null);
        var windowClass = new WindowClass
        {
            Size = (uint)Marshal.SizeOf<WindowClass>(),
            Instance = instance,
            Procedure = Marshal.GetFunctionPointerForDelegate(procedure),
            ClassName = ClassName,
            Icon = LoadImageW(instance, IconResource, ImageIcon, GetSystemMetrics(SmCxIcon), GetSystemMetrics(SmCyIcon), 0),
            SmallIcon = LoadImageW(instance, IconResource, ImageIcon, GetSystemMetrics(SmCxSmIcon), GetSystemMetrics(SmCySmIcon), 0),
            Cursor = LoadCursorW(0, IdcArrow),
            Background = CreateSolidBrush(Background.R | Background.G << 8 | Background.B << 16)
        };
        if (RegisterClassExW(ref windowClass) == 0)
            throw new Win32Exception(Marshal.GetLastWin32Error());
        (int x, int y, int width, int height) = DefaultBounds();
        handle = CreateWindowExW(0, ClassName, Title, WsOverlappedWindow, x, y, width, height, 0, 0, instance, 0);
        if (handle == 0)
            throw new Win32Exception(Marshal.GetLastWin32Error());
        int dark = 1; // a dark title bar to match the page (attribute 20; 19 before Windows 10 20H1)
        if (DwmSetWindowAttribute(handle, 20, ref dark, sizeof(int)) != 0)
            DwmSetWindowAttribute(handle, 19, ref dark, sizeof(int));
    }

    /// <summary>1600x1000 at 96 DPI, at most nine tenths of the primary work area, centred on it.</summary>
    private static (int X, int Y, int Width, int Height) DefaultBounds()
    {
        int dpi = (int)GetDpiForSystem();
        if (!SystemParametersInfoW(SpiGetWorkArea, 0, out Rect work, 0))
            work = new Rect { Right = 1920, Bottom = 1080 };
        int areaWidth = work.Right - work.Left, areaHeight = work.Bottom - work.Top;
        int width = Math.Min(1600 * dpi / 96, areaWidth * 9 / 10);
        int height = Math.Min(1000 * dpi / 96, areaHeight * 9 / 10);
        return (work.Left + (areaWidth - width) / 2, work.Top + (areaHeight - height) / 2, width, height);
    }

    /// <summary>Opens where the window was last closed, or as the launcher asked; --verify-host never takes the focus.</summary>
    private void Show()
    {
        if (verify)
        {
            ShowWindow(handle, SwShowNoActivate);
            return;
        }
        if (context.Settings.Window is { } saved)
        {
            NativePlacement placement = ToNative(saved);
            if (SetWindowPlacement(handle, ref placement)) return;
        }
        ShowWindow(handle, SwShowDefault);
    }

    private async void InitializeWebView()
    {
        try
        {
            var options = new CoreWebView2EnvironmentOptions
            {
                AdditionalBrowserArguments = "--autoplay-policy=no-user-gesture-required"
            };
            var environment = await CoreWebView2Environment.CreateAsync(null, profile, options);
            if (closed) return;
            controller = await environment.CreateCoreWebView2ControllerAsync(handle);
            if (closed)
            {
                controller.Close();
                return;
            }
            controller.DefaultBackgroundColor = Background;
            CoreWebView2 view = controller.CoreWebView2;
            CoreWebView2Settings settings = view.Settings;
            settings.AreHostObjectsAllowed = false;
            settings.IsStatusBarEnabled = false;
            settings.IsZoomControlEnabled = false;
            settings.IsGeneralAutofillEnabled = false;
            settings.IsPasswordAutosaveEnabled = false;
            settings.IsSwipeNavigationEnabled = false;
            // F5, F12 and the inspector only when running from a source folder.
            settings.AreDevToolsEnabled = dev;
            settings.AreBrowserAcceleratorKeysEnabled = dev;
            view.NavigationStarting += OnNavigationStarting;
            view.NewWindowRequested += OnNewWindowRequested;
            view.PermissionRequested += OnPermissionRequested;
            view.ContextMenuRequested += OnContextMenuRequested;
            view.DownloadStarting += (_, e) =>
            {
                e.Cancel = true;
                HostLog.Write($"A download was refused: {e.DownloadOperation.Uri}");
            };
            view.ContainsFullScreenElementChanged += (_, _) => SetFullScreen(view.ContainsFullScreenElement);
            view.NavigationCompleted += OnNavigationCompleted;
            view.WebMessageReceived += OnWebMessageReceived;
            view.ProcessFailed += OnProcessFailed;
            HostLog.Write($"WebView2 {environment.BrowserVersionString} ready; opening {server.Url}");
            ResizeWebView();
            view.Navigate(server.LaunchUrl); // the token link sets the session cookie, then the page moves to the plain address
        }
        catch (Exception error)
        {
            failure = error;
            if (!closed) DestroyWindow(handle);
        }
    }

    /// <summary>Ends a --verify-host run that has not finished within 20 seconds.</summary>
    private async void VerifyWithinDeadline()
    {
        await Task.Delay(TimeSpan.FromSeconds(20));
        if (closed) return;
        failure ??= new TimeoutException("The page did not reach the host within 20 seconds.");
        DestroyWindow(handle);
    }

    /// <summary>Only this server's own pages load in the window; a link the person clicks elsewhere opens in their browser.</summary>
    private bool IsAppUri(string value) => Uri.TryCreate(value, UriKind.Absolute, out Uri? uri)
        && uri.Scheme == Uri.UriSchemeHttp && uri.Host == "127.0.0.1" && uri.Port == server.Port;

    private void OnNavigationStarting(object? sender, CoreWebView2NavigationStartingEventArgs e)
    {
        if (IsAppUri(e.Uri)) return;
        e.Cancel = true;
        if (e.IsUserInitiated) OpenInBrowser(e.Uri);
    }

    private void OnNewWindowRequested(object? sender, CoreWebView2NewWindowRequestedEventArgs e)
    {
        e.Handled = true;
        if (e.IsUserInitiated && !IsAppUri(e.Uri)) OpenInBrowser(e.Uri);
    }

    private static void OpenInBrowser(string uri)
    {
        if (!Uri.TryCreate(uri, UriKind.Absolute, out Uri? target) ||
            (target.Scheme != Uri.UriSchemeHttps && target.Scheme != Uri.UriSchemeHttp))
            return;
        try { using var _ = Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute = true }); }
        catch (Exception e) when (e is Win32Exception or InvalidOperationException)
        {
            HostLog.Write($"Opening {target.AbsoluteUri} in the browser failed: {e.Message}");
        }
    }

    /// <summary>The page may read the clipboard (paste into the terminal) and play sound; nothing else is granted.</summary>
    private void OnPermissionRequested(object? sender, CoreWebView2PermissionRequestedEventArgs e)
    {
        bool granted = IsAppUri(e.Uri) &&
            e.PermissionKind is CoreWebView2PermissionKind.ClipboardRead or CoreWebView2PermissionKind.Autoplay;
        e.State = granted ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
    }

    /// <summary>The right-click menu keeps only the editing entries (copy, paste and the like); from a source folder, all.</summary>
    private void OnContextMenuRequested(object? sender, CoreWebView2ContextMenuRequestedEventArgs e)
    {
        if (dev) return;
        IList<CoreWebView2ContextMenuItem> items = e.MenuItems;
        for (int i = items.Count - 1; i >= 0; i--)
            if (!EditingMenuItems.Contains(items[i].Name)) items.RemoveAt(i);
        if (items.Count == 0) e.Handled = true;
    }

    private void OnNavigationCompleted(object? sender, CoreWebView2NavigationCompletedEventArgs e)
    {
        HostLog.Write(e.IsSuccess ? "The page loaded." : $"The page did not load: {e.WebErrorStatus}, HTTP {e.HttpStatusCode}.");
        if (!verify || verified || controller is null) return;
        if (!e.IsSuccess)
        {
            failure ??= new InvalidOperationException($"The page did not load: {e.WebErrorStatus}, HTTP {e.HttpStatusCode}.");
            DestroyWindow(handle);
            return;
        }
        _ = controller.CoreWebView2.ExecuteScriptAsync(VerifyScript);
    }

    private void OnWebMessageReceived(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!verify || verified || !IsAppUri(e.Source)) return;
        try
        {
            using var message = JsonDocument.Parse(e.WebMessageAsJson);
            JsonElement root = message.RootElement;
            if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("type", out JsonElement type) ||
                type.ValueKind != JsonValueKind.String || type.GetString() != "rvdbg-verify")
                return; // the page's own messages are not the check's
            int status = root.GetProperty("status").GetInt32();
            string? mode = root.GetProperty("mode").GetString();
            string? version = root.GetProperty("version").GetString();
            HostLog.Write($"Check: the page got HTTP {status} from /host/info (mode {mode ?? "none"}, version {version ?? "none"}).");
            if (status == 200 && mode == "window" && version == HostContext.Version) verified = true;
            else failure ??= new InvalidOperationException(
                $"The page reached the host with HTTP {status}, mode {mode ?? "none"} and version {version ?? "none"}.");
        }
        catch (Exception error) when (error is JsonException or InvalidOperationException or KeyNotFoundException or FormatException)
        {
            failure ??= new InvalidOperationException($"The check's answer was unreadable: {error.Message}");
        }
        DestroyWindow(handle);
    }

    private void OnProcessFailed(object? sender, CoreWebView2ProcessFailedEventArgs e)
    {
        HostLog.Write($"A WebView2 process failed: {e.ProcessFailedKind} ({e.Reason}, exit code {e.ExitCode}).");
        if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
        {
            failure ??= new InvalidOperationException("The window's WebView2 browser process ended. Open RoN-RV-Debugger again.");
            if (!closed) DestroyWindow(handle);
        }
        else if (e.ProcessFailedKind is CoreWebView2ProcessFailedKind.RenderProcessExited or CoreWebView2ProcessFailedKind.RenderProcessUnresponsive
                 && DateTime.UtcNow - lastReload > TimeSpan.FromSeconds(10))
        {
            lastReload = DateTime.UtcNow;
            controller?.CoreWebView2.Reload();
        }
    }

    /// <summary>The page's full screen (video, picture): a borderless window over the whole monitor, then back to where it was.</summary>
    private void SetFullScreen(bool on)
    {
        if (on == fullScreen || closed) return;
        if (on)
        {
            placementBeforeFullScreen = GetPlacement();
            styleBeforeFullScreen = GetWindowLongPtrW(handle, GwlStyle);
            var monitor = new MonitorInfo { Size = Marshal.SizeOf<MonitorInfo>() };
            if (!GetMonitorInfoW(MonitorFromWindow(handle, MonitorDefaultToNearest), ref monitor)) return;
            SetWindowLongPtrW(handle, GwlStyle, styleBeforeFullScreen & ~(nint)WsOverlappedWindow);
            Rect area = monitor.Monitor;
            SetWindowPos(handle, HwndTop, area.Left, area.Top, area.Right - area.Left, area.Bottom - area.Top,
                SwpNoOwnerZOrder | SwpFrameChanged);
        }
        else
        {
            SetWindowLongPtrW(handle, GwlStyle, styleBeforeFullScreen);
            NativePlacement placement = placementBeforeFullScreen;
            SetWindowPlacement(handle, ref placement);
            SetWindowPos(handle, 0, 0, 0, 0, 0, SwpNoMove | SwpNoSize | SwpNoZOrder | SwpNoOwnerZOrder | SwpFrameChanged);
        }
        fullScreen = on;
        HostLog.Write(on ? "Full screen." : "Full screen ended.");
    }

    /// <summary>Saves where the window is (the place it had before full screen, if it is in full screen) to settings.window.</summary>
    private void SavePlacement()
    {
        if (verify) return;
        context.Settings.Window = ToSettings(fullScreen ? placementBeforeFullScreen : GetPlacement());
        try { context.Settings.Save(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            HostLog.Write($"The window's place was not saved: {e.Message}");
        }
    }

    private NativePlacement GetPlacement()
    {
        var placement = new NativePlacement { Length = Marshal.SizeOf<NativePlacement>() };
        GetWindowPlacement(handle, ref placement);
        return placement;
    }

    /// <summary>Settings form of a placement: the restore rectangle, and maximized also when minimized from maximized.</summary>
    internal static WindowPlacement ToSettings(NativePlacement placement)
    {
        Rect normal = placement.Normal;
        bool maximized = placement.ShowCmd == SwShowMaximized ||
            (placement.ShowCmd == SwShowMinimized && (placement.Flags & WpfRestoreToMaximized) != 0);
        return new WindowPlacement(normal.Left, normal.Top, normal.Right - normal.Left, normal.Bottom - normal.Top, maximized);
    }

    /// <summary>The placement that reopens the window as saved (SetWindowPlacement moves it onto a monitor if needed).</summary>
    internal static NativePlacement ToNative(WindowPlacement saved) => new()
    {
        Length = Marshal.SizeOf<NativePlacement>(),
        ShowCmd = saved.Maximized ? SwShowMaximized : SwShowNormal,
        Normal = new Rect { Left = saved.X, Top = saved.Y, Right = saved.X + saved.W, Bottom = saved.Y + saved.H }
    };

    /// <summary>
    /// Asked on the window's thread when the person closes the window, with the window's handle (to own a question box):
    /// false keeps the window open. The program's shutdown order puts its first step here.
    /// </summary>
    public Func<nint, bool>? ConfirmClose { get; init; }

    /// <summary>A logoff or shutdown: the question (a game runs?) and the end (the shutdown order).</summary>
    public SessionEnd? SessionEnd { get; init; }

    private bool sessionBlocked; // a shutdown-block reason is registered for this window

    /// <summary>Closing by the person: ask (<see cref="ConfirmClose"/>), remember the place, then go.</summary>
    private void RequestClose()
    {
        if (ConfirmClose is { } confirm && !confirm(handle)) return;
        if (closed) return; // an update closed the window while the question was up
        SavePlacement();
        DestroyWindow(handle);
    }

    public Task<bool> ConfirmCloseAsync() => OnWindowThreadAsync(() => ConfirmClose?.Invoke(handle) ?? true, false);

    public Task<bool> CloseAsync() => OnWindowThreadAsync(() =>
    {
        SavePlacement();
        DestroyWindow(handle);
        return true;
    }, false);

    /// <summary>
    /// POST /host/pick-folder: the folder dialog, owned by this window, run on its thread (from any thread). Null when
    /// cancelled or when the window is gone.
    /// </summary>
    private Task<string?> PickFolderAsync(string title, string? start)
    {
        var chosen = new TaskCompletionSource<string?>(TaskCreationOptions.RunContinuationsAsynchronously);
        if (closed)
        {
            chosen.SetResult(null);
            return chosen.Task;
        }
        callbacks.Enqueue((_ =>
        {
            try { chosen.TrySetResult(closed ? null : FolderPicker.Show(handle, title, start)); }
            catch (Exception e) when (e is COMException or InvalidCastException)
            {
                HostLog.Write($"The folder window failed: {e.Message}");
                chosen.TrySetException(new IOException($"The folder window did not open: {e.Message}", e));
            }
        }, null));
        if (!PostMessageW(handle, DispatchMessageId, 0, 0)) chosen.TrySetResult(null);
        return chosen.Task;
    }

    /// <summary>
    /// POST /host/markkey: RegisterHotKey for this window as <paramref name="id"/> (the mark key or the severe mark key),
    /// on its own thread (from any thread). Null when Windows took the chord, else its reason; the window's WM_HOTKEY then
    /// asks the engine for a mark.
    /// </summary>
    public Task<string?> RegisterAsync(int id, uint mods, uint vk) => OnWindowThreadAsync<string?>(() =>
    {
        if (hotKeysRegistered.Remove(id)) UnregisterHotKey(handle, id);
        if (!RegisterHotKey(handle, id, mods, vk)) return new Win32Exception(Marshal.GetLastWin32Error()).Message;
        hotKeysRegistered.Add(id);
        return null;
    }, "the window is closed");

    /// <summary>Lets go of id's chord, on the window's thread.</summary>
    public Task UnregisterAsync(int id) => OnWindowThreadAsync<string?>(() =>
    {
        if (hotKeysRegistered.Remove(id)) UnregisterHotKey(handle, id);
        return null;
    }, null);

    /// <summary>Runs <paramref name="work"/> on the window's thread; <paramref name="whenClosed"/> when the window is gone.</summary>
    private Task<T> OnWindowThreadAsync<T>(Func<T> work, T whenClosed)
    {
        var done = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
        if (closed)
        {
            done.SetResult(whenClosed);
            return done.Task;
        }
        callbacks.Enqueue((_ =>
        {
            try { done.TrySetResult(closed ? whenClosed : work()); }
            catch (Exception e) { done.TrySetException(e); }
        }, null));
        if (!PostMessageW(handle, DispatchMessageId, 0, 0)) done.TrySetResult(whenClosed);
        return done.Task;
    }

    private void ResizeWebView()
    {
        if (controller is not null && !closed && GetClientRect(handle, out Rect rect))
            controller.Bounds = Rectangle.FromLTRB(rect.Left, rect.Top, rect.Right, rect.Bottom);
    }

    private void DeleteProfile()
    {
        // The browser process lets go of the folder shortly after the controller closes.
        for (int attempt = 0; attempt < 40 && Directory.Exists(profile); attempt++)
        {
            try { Directory.Delete(profile, recursive: true); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Thread.Sleep(250); }
        }
        if (Directory.Exists(profile)) HostLog.Write($"The check's browser profile is left at {profile}.");
    }

    /// <summary>Sizing, moving, focus, DPI, the minimum size, queued continuations, closing and the orderly end of the browser.</summary>
    private nint HandleMessage(nint window, uint message, nuint wParam, nint lParam)
    {
        switch (message)
        {
            case WmSize:
                if (controller is not null)
                {
                    bool minimized = wParam == SizeMinimized;
                    controller.IsVisible = !minimized; // less work while minimized
                    if (!minimized) ResizeWebView();
                }
                return 0;
            case WmMove or WmMoving:
                controller?.NotifyParentWindowPositionChanged(); // keeps drop-downs and tooltips in place
                return DefWindowProcW(window, message, wParam, lParam);
            case WmGetMinMaxInfo:
                int dpi = (int)GetDpiForWindow(window);
                if (dpi > 0)
                {
                    Marshal.WriteInt32(lParam, 24, 960 * dpi / 96); // MINMAXINFO.ptMinTrackSize
                    Marshal.WriteInt32(lParam, 28, 600 * dpi / 96);
                }
                return 0;
            case WmClose:
                RequestClose();
                return 0;
            case WmQueryEndSession:
                // Never refused; with a game running Windows shows why the program holds the session's end.
                if (SessionEnd?.Query() == true) sessionBlocked = ShutdownBlockReasonCreate(window, SessionEnd.Reason);
                return 1;
            case WmEndSession:
                if (wParam != 0) SessionEnd?.End(); // the process ends when this returns
                if (sessionBlocked) ShutdownBlockReasonDestroy(window);
                sessionBlocked = false;
                return 0;
            case WmSetFocus:
                controller?.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);
                return 0;
            case WmDpiChanged:
                var bounds = Marshal.PtrToStructure<Rect>(lParam);
                SetWindowPos(window, 0, bounds.Left, bounds.Top, bounds.Right - bounds.Left, bounds.Bottom - bounds.Top,
                    SwpNoZOrder | SwpNoActivate);
                return 0;
            case WmHotKey:
                // Off the window's thread: the engine takes a moment to make the mark's screenshot.
                if (wParam == MarkKeyService.HotKeyId || wParam == MarkKeyService.SevereHotKeyId)
                {
                    int id = (int)wParam;
                    _ = Task.Run(() => context.MarkKey.PressedAsync(id));
                }
                return 0;
            case DispatchMessageId:
                while (callbacks.TryDequeue(out var callback)) callback.Callback(callback.State);
                return 0;
            case WmDestroy:
                closed = true;
                foreach (int id in hotKeysRegistered) UnregisterHotKey(window, id);
                hotKeysRegistered.Clear();
                controller?.Close();
                PostQuitMessage(0);
                return 0;
            default:
                return DefWindowProcW(window, message, wParam, lParam);
        }
    }

    /// <summary>Returns WebView2's continuations to the window's thread through a private window message.</summary>
    private sealed class WindowContext(DesktopWindow owner) : SynchronizationContext
    {
        public override void Post(SendOrPostCallback callback, object? state)
        {
            if (owner.closed) return;
            owner.callbacks.Enqueue((callback, state));
            PostMessageW(owner.handle, DispatchMessageId, 0, 0);
        }
    }

    private const uint WmDestroy = 0x0002, WmMove = 0x0003, WmSize = 0x0005, WmSetFocus = 0x0007, WmClose = 0x0010,
        WmQueryEndSession = 0x0011, WmEndSession = 0x0016, WmGetMinMaxInfo = 0x0024, WmHotKey = 0x0312, WmMoving = 0x0216, WmDpiChanged = 0x02E0;
    private const uint WsOverlappedWindow = 0x00CF0000;
    private const int GwlStyle = -16, SizeMinimized = 1;
    private const int SwShowNormal = 1, SwShowMinimized = 2, SwShowMaximized = 3, SwShowNoActivate = 4, SwRestore = 9, SwShowDefault = 10;
    private const int WpfRestoreToMaximized = 2;
    private const uint SwpNoSize = 0x0001, SwpNoMove = 0x0002, SwpNoZOrder = 0x0004, SwpNoActivate = 0x0010,
        SwpFrameChanged = 0x0020, SwpNoOwnerZOrder = 0x0200;
    private const uint MonitorDefaultToNearest = 2, SpiGetWorkArea = 0x0030, ImageIcon = 1;
    private const int SmCxIcon = 11, SmCyIcon = 12, SmCxSmIcon = 49, SmCySmIcon = 50, IdcArrow = 32512;
    private const nint HwndTop = 0, IconResource = 32512; // the SDK's ApplicationIcon (mark.ico)

    /// <summary>Matches the Win32 WNDPROC ABI.</summary>
    private delegate nint WindowProc(nint window, uint message, nuint wParam, nint lParam);

    /// <summary>WNDCLASSEXW.</summary>
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WindowClass
    {
        public uint Size, Style;
        public nint Procedure;
        public int ClassExtra, WindowExtra;
        public nint Instance, Icon, Cursor, Background;
        public string? MenuName;
        public string ClassName;
        public nint SmallIcon;
    }

    /// <summary>RECT, in physical pixels.</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct Rect
    {
        public int Left, Top, Right, Bottom;
    }

    /// <summary>POINT.</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct NativePoint
    {
        public int X, Y;
    }

    /// <summary>WINDOWPLACEMENT; Normal is in workspace coordinates.</summary>
    [StructLayout(LayoutKind.Sequential)]
    internal struct NativePlacement
    {
        public int Length, Flags, ShowCmd;
        public NativePoint MinPosition, MaxPosition;
        public Rect Normal;
    }

    /// <summary>MONITORINFO.</summary>
    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo
    {
        public int Size;
        public Rect Monitor, Work;
        public uint Flags;
    }

    /// <summary>MSG.</summary>
    [StructLayout(LayoutKind.Sequential)]
    private struct Message
    {
        public nint Window;
        public uint Id;
        public nuint WParam;
        public nint LParam;
        public uint Time;
        public int X, Y;
        public uint Private;
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern ushort RegisterClassExW(ref WindowClass windowClass);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern nint CreateWindowExW(uint exStyle, string className, string title, uint style,
        int x, int y, int width, int height, nint parent, nint menu, nint instance, nint parameter);
    [DllImport("user32.dll")] private static extern nint DefWindowProcW(nint window, uint message, nuint wParam, nint lParam);
    [DllImport("user32.dll", SetLastError = true)] private static extern int GetMessageW(out Message message, nint window, uint min, uint max);
    [DllImport("user32.dll")] private static extern bool TranslateMessage(ref Message message);
    [DllImport("user32.dll")] private static extern nint DispatchMessageW(ref Message message);
    [DllImport("user32.dll")] private static extern bool PostMessageW(nint window, uint message, nuint wParam, nint lParam);
    [DllImport("user32.dll")] private static extern void PostQuitMessage(int code);
    [DllImport("user32.dll")] private static extern bool ShowWindow(nint window, int command);
    [DllImport("user32.dll")] private static extern bool DestroyWindow(nint window);
    [DllImport("user32.dll")] private static extern bool GetClientRect(nint window, out Rect rect);
    [DllImport("user32.dll")] private static extern bool SetWindowPos(nint window, nint after, int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")] private static extern bool GetWindowPlacement(nint window, ref NativePlacement placement);
    [DllImport("user32.dll")] private static extern bool SetWindowPlacement(nint window, ref NativePlacement placement);
    [DllImport("user32.dll")] private static extern nint GetWindowLongPtrW(nint window, int index);
    [DllImport("user32.dll")] private static extern nint SetWindowLongPtrW(nint window, int index, nint value);
    [DllImport("user32.dll")] private static extern nint MonitorFromWindow(nint window, uint flags);
    [DllImport("user32.dll")] private static extern bool GetMonitorInfoW(nint monitor, ref MonitorInfo info);
    [DllImport("user32.dll")] private static extern bool SystemParametersInfoW(uint action, uint param, out Rect area, uint winIni);
    [DllImport("user32.dll")] private static extern uint GetDpiForSystem();
    [DllImport("user32.dll")] private static extern uint GetDpiForWindow(nint window);
    [DllImport("user32.dll")] private static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern nint LoadImageW(nint instance, nint name, uint type, int width, int height, uint load);
    [DllImport("user32.dll")] private static extern nint LoadCursorW(nint instance, nint name);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern nint FindWindowW(string? className, string? title);
    [DllImport("user32.dll")] private static extern bool IsIconic(nint window);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(nint window);
    [DllImport("user32.dll", SetLastError = true)] private static extern bool RegisterHotKey(nint window, int id, uint modifiers, uint vk);
    [DllImport("user32.dll")] private static extern bool UnregisterHotKey(nint window, int id);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern bool ShutdownBlockReasonCreate(nint window, string reason);
    [DllImport("user32.dll")] private static extern bool ShutdownBlockReasonDestroy(nint window);
    [DllImport("gdi32.dll")] private static extern nint CreateSolidBrush(int color);
    [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(nint window, int attribute, ref int value, int size);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern nint GetModuleHandleW(string? name);
}
