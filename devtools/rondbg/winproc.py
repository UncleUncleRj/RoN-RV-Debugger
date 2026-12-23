"""Small Win32 helpers (ctypes): windows of a process, CPU time, alive/kill, window placement."""
import ctypes
import subprocess
import time
from ctypes import wintypes

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
STILL_ACTIVE = 259
WM_CLOSE = 0x0010
SW_MINIMIZE, SW_RESTORE, SW_SHOWNOACTIVATE = 6, 9, 4
HWND_BOTTOM, HWND_TOP = 1, 0
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x2

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_uint]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, ctypes.c_uint]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def windows_of(pid):
    """[(hwnd, title, class, visible, minimised)] of the process's top-level windows (unowned)."""
    out = []

    def cb(hwnd, _lp):
        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value == pid and not user32.GetWindow(hwnd, 4):   # GW_OWNER
            title = ctypes.create_unicode_buffer(256)
            cls = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(hwnd, title, 256)
            user32.GetClassNameW(hwnd, cls, 128)
            out.append((hwnd, title.value, cls.value, bool(user32.IsWindowVisible(hwnd)),
                        bool(user32.IsIconic(hwnd))))
        return True

    user32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


def main_window(pid):
    """The process's first visible top-level window (windows_of's tuple), or None."""
    visible = [w for w in windows_of(pid) if w[3]]
    return visible[0] if visible else None


def _open(pid, access=PROCESS_QUERY_LIMITED_INFORMATION):
    """A handle to the process with this access, or 0 when it cannot be opened."""
    return kernel32.OpenProcess(access, False, pid)


def _ticks(t):
    """A FILETIME in its own unit, 100 ns."""
    return t.dwHighDateTime << 32 | t.dwLowDateTime


def _times(pid):
    """(created, kernel, user) of the process in units of 100 ns, or None when they cannot be read."""
    h = _open(pid)
    if not h:
        return None
    try:
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(h, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel),
                                        ctypes.byref(user)):
            return None
        return _ticks(created), _ticks(kernel), _ticks(user)
    finally:
        kernel32.CloseHandle(h)


def cpu_ms(pid):
    """CPU time the process has used, kernel plus user, in ms; None when it cannot be read."""
    t = _times(pid)
    return None if t is None else (t[1] + t[2]) // 10000


def started_at(pid):
    """When the process started, in Unix seconds; None when it cannot be read."""
    t = _times(pid)
    return None if t is None else t[0] / 1e7 - 11644473600       # a FILETIME counts from 1601


def alive(pid):
    """True while the process runs (its exit code is still STILL_ACTIVE)."""
    if not pid:
        return False
    h = _open(pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD),
                ('cntThreads', wintypes.DWORD), ('th32ParentProcessID', wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]


TH32CS_SNAPPROCESS = 0x2
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD


def _parents():
    """{pid: its parent's pid} of every process that runs; {} when Windows gives no list."""
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return {}
    parent = {}
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parent[e.th32ProcessID] = e.th32ParentProcessID
            ok = kernel32.Process32NextW(snap, ctypes.byref(e))
    finally:
        kernel32.CloseHandle(snap)
    return parent


def parent(pid):
    """The pid that started process pid, which may have exited since; None when pid does not run."""
    return _parents().get(pid)


def ancestors(pid, depth=3):
    """The parent, grandparent, ... of pid (up to depth), nearest first; stops where the chain ends."""
    above = _parents()
    out = []
    while len(out) < depth:
        pid = above.get(pid)
        if not pid or pid in out or pid not in above:     # a parent that has exited is not in the list
            break
        out.append(pid)
    return out


def watch(pids):
    """Handles to the processes in pids, so a later any_exited() cannot be fooled by a reused pid. A pid that
    cannot be opened (gone already) gets None, which counts as exited; access denied is left out."""
    out = []
    for pid in pids or []:
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            continue
        h = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            out.append(h)
        elif ctypes.get_last_error() != 5:      # ERROR_ACCESS_DENIED: alive, not ours to watch
            out.append(None)
    return out


def any_exited(handles):
    """True when any process watch() opened has exited (or could not be opened)."""
    return any(h is None or kernel32.WaitForSingleObject(h, 0) == WAIT_OBJECT_0 for h in handles)


def close(handles):
    """Close the handles watch() opened."""
    for h in handles:
        if h:
            kernel32.CloseHandle(h)


kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]


def image_name(pid):
    """The full path of the process's exe, or None."""
    h = _open(pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return None
        return buf.value
    finally:
        kernel32.CloseHandle(h)


def game_running(pid):
    """True if pid is alive and is riseofnations.exe (a reused pid of another program doesn't count)."""
    if not alive(pid):
        return False
    name = image_name(pid) or ''
    return name.lower().endswith('\\riseofnations.exe')


def kill(pid):
    """End the process at once (TerminateProcess, exit code 1) -> True when that worked."""
    h = _open(pid, PROCESS_TERMINATE | PROCESS_QUERY_LIMITED_INFORMATION)
    if not h:
        return False
    try:
        return bool(kernel32.TerminateProcess(h, 1))
    finally:
        kernel32.CloseHandle(h)


def kill_tree(pid):
    """End the process and every process below it at once (taskkill)."""
    subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def post_close(hwnd):
    """Ask a window to close (WM_CLOSE, posted; no wait)."""
    return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def short_path(path):
    """The 8.3 short form of an existing path (GetShortPathNameW), or None (no short names on that volume, or an
    error)."""
    buf = ctypes.create_unicode_buffer(1024)
    n = kernel32.GetShortPathNameW(str(path), buf, len(buf))
    return buf.value if 0 < n < len(buf) else None


def wait_exit(pid, seconds):
    """Wait up to seconds for the process to exit -> True once it has."""
    end = time.time() + seconds
    while time.time() < end:
        if not alive(pid):
            return True
        time.sleep(0.2)
    return not alive(pid)


def place(hwnd, action):
    """front (takes focus), back (bottom of the z-order, no focus change), min, restore (no activation)."""
    if action == 'front':
        # A background process may not take the foreground; joining the foreground thread's input
        # queue (AttachThreadInput) for the call is the usual way past that lock.
        user32.ShowWindow(hwnd, SW_RESTORE)
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        me = kernel32.GetCurrentThreadId()
        attached = bool(fg_tid and fg_tid != me and user32.AttachThreadInput(me, fg_tid, True))
        try:
            user32.keybd_event(VK_MENU, 0, 0, 0)
            user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(me, fg_tid, False)
        time.sleep(0.3)
        return user32.GetForegroundWindow() == hwnd
    if action == 'back':
        return bool(user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE))
    if action == 'min':
        return bool(user32.ShowWindow(hwnd, SW_MINIMIZE))
    if action == 'restore':
        return bool(user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE))
    raise ValueError('window action must be front, back, min or restore')


def foreground_is(pid):
    """True when the foreground window belongs to the process."""
    h = user32.GetForegroundWindow()
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value == pid


# -- headless checks ------------------------------------------------------------------------------
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long


def virtual_screen():
    """(x, y, w, h) of the whole desktop over every monitor, in this process's pixels."""
    g = user32.GetSystemMetrics
    return (g(SM_XVIRTUALSCREEN), g(SM_YVIRTUALSCREEN), g(SM_CXVIRTUALSCREEN), g(SM_CYVIRTUALSCREEN))


def window_rect(hwnd):
    """(x, y, w, h) of the window on the desktop, or None."""
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def is_onscreen(rect, vs):
    """True when any part of rect (x, y, w, h) lies inside the virtual screen vs (x, y, w, h)."""
    x, y, w, h = rect
    vx, vy, vw, vh = vs
    return x < vx + vw and x + w > vx and y < vy + vh and y + h > vy


def ex_style(hwnd):
    """The window's extended style bits (GWL_EXSTYLE), unsigned."""
    return user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF


BRAVE = (r'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe',
         r'C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe')


def open_in_browser(url):
    """Open url as a new tab in Brave when it is installed, else in the default browser. Returns which."""
    import os
    local = os.path.join(os.environ.get('LOCALAPPDATA', ''), r'BraveSoftware\Brave-Browser\Application\brave.exe')
    for exe in BRAVE + (local,):
        if os.path.exists(exe):
            subprocess.Popen([exe, '--new-tab', url], close_fds=True,
                             creationflags=0x00000008 | 0x00000200)   # DETACHED_PROCESS | NEW_PROCESS_GROUP
            return 'brave'
    os.startfile(url)
    return 'default browser'


_dwm = ctypes.WinDLL('dwmapi')
_dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetAncestor.restype = wintypes.HWND


def is_cloaked(hwnd):
    """DWMWA_CLOAKED (14): non-zero when DWM hides the window, whatever its position."""
    v = wintypes.DWORD()
    if _dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4) != 0:
        return None
    return v.value != 0


def hit_at_centre(hwnd):
    """True when a click at the window's centre would reach it (it must not, while headless)."""
    r = window_rect(hwnd)
    if not r:
        return None
    h = user32.WindowFromPoint(wintypes.POINT(r[0] + r[2] // 2, r[1] + r[3] // 2))
    return bool(h) and user32.GetAncestor(h, 2) == hwnd        # GA_ROOT
