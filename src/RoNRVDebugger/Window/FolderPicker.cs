using System.Runtime.InteropServices;

namespace RoNRVDebugger;

/// <summary>
/// The Windows folder dialog (IFileOpenDialog with FOS_PICKFOLDERS), modal to the window. Call it on the window's own
/// (STA) thread.
/// </summary>
internal static class FolderPicker
{
    private const uint FosNoChangeDir = 0x8, FosPickFolders = 0x20, FosForceFileSystem = 0x40, FosPathMustExist = 0x800;
    private const uint SigdnFileSysPath = 0x80058000;
    private const int ErrorCancelled = unchecked((int)0x800704C7);

    /// <summary>The chosen folder, or null when the person cancels. <paramref name="start"/> opens there when it exists.</summary>
    public static string? Show(nint owner, string title, string? start)
    {
        IFileDialog dialog = Create(title, start);
        try
        {
            int shown = dialog.Show(owner);
            if (shown == ErrorCancelled) return null;
            Marshal.ThrowExceptionForHR(shown);
            dialog.GetResult(out IShellItem item);
            return PathOf(item);
        }
        finally
        {
            Marshal.ReleaseComObject(dialog);
        }
    }

    /// <summary>For the tests: the dialog's options and start folder once set up, without showing it (an STA thread).</summary>
    internal static (bool PicksFolders, string? Folder) Inspect(string title, string? start)
    {
        IFileDialog dialog = Create(title, start);
        try
        {
            dialog.GetOptions(out uint options);
            string? folder = null;
            if (dialog.GetFolder(out IShellItem? item) == 0 && item is not null) folder = PathOf(item);
            return ((options & FosPickFolders) != 0, folder);
        }
        finally
        {
            Marshal.ReleaseComObject(dialog);
        }
    }

    private static IFileDialog Create(string title, string? start)
    {
        var dialog = (IFileDialog)new FileOpenDialog();
        try
        {
            dialog.GetOptions(out uint options);
            dialog.SetOptions(options | FosPickFolders | FosForceFileSystem | FosPathMustExist | FosNoChangeDir);
            dialog.SetTitle(title);
            if (start is not null && Directory.Exists(start) && StartItem(start) is { } folder)
            {
                try { dialog.SetFolder(folder); }
                finally { Marshal.ReleaseComObject(folder); }
            }
            return dialog;
        }
        catch
        {
            Marshal.ReleaseComObject(dialog);
            throw;
        }
    }

    /// <summary>The item's file-system path; releases the item.</summary>
    private static string? PathOf(IShellItem item)
    {
        try
        {
            item.GetDisplayName(SigdnFileSysPath, out nint name);
            try { return Marshal.PtrToStringUni(name); }
            finally { Marshal.FreeCoTaskMem(name); }
        }
        finally { Marshal.ReleaseComObject(item); }
    }

    private static IShellItem? StartItem(string folder)
    {
        Guid shellItem = typeof(IShellItem).GUID;
        return SHCreateItemFromParsingName(folder, 0, ref shellItem, out IShellItem item) == 0 ? item : null;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SHCreateItemFromParsingName(string path, nint bindContext, ref Guid riid, out IShellItem item);

    [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")]
    private class FileOpenDialog;

    /// <summary>IFileDialog in vtable order (IModalWindow's Show first); only the methods used have real signatures.</summary>
    [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IFileDialog
    {
        [PreserveSig] int Show(nint owner);
        void SetFileTypes(uint count, nint filters);
        void SetFileTypeIndex(uint index);
        void GetFileTypeIndex(out uint index);
        void Advise(nint events, out uint cookie);
        void Unadvise(uint cookie);
        void SetOptions(uint options);
        void GetOptions(out uint options);
        void SetDefaultFolder(IShellItem item);
        void SetFolder(IShellItem item);
        [PreserveSig] int GetFolder(out IShellItem? item);
        void GetCurrentSelection(out IShellItem item);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
        void GetFileName(out nint name);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
        void GetResult(out IShellItem item);
    }

    [ComImport, Guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItem
    {
        void BindToHandler(nint bindContext, ref Guid handler, ref Guid riid, out nint result);
        void GetParent(out IShellItem parent);
        void GetDisplayName(uint form, out nint name);
        void GetAttributes(uint mask, out uint attributes);
        void Compare(IShellItem other, uint hint, out int order);
    }
}
