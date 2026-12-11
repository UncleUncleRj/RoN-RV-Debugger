namespace RoNRVDebugger;

/// <summary>
/// What one write of the workspace did, by manifest path (C9): <see cref="Written"/> created or updated, <see cref="Kept"/>
/// the person's files left as they are although the template's differ, <see cref="New"/> the .new files written beside
/// kept owned files, <see cref="Unchanged"/> already the same as the template's.
/// </summary>
internal sealed record WorkspaceReport(IReadOnlyList<string> Written, IReadOnlyList<string> Kept, IReadOnlyList<string> New,
    IReadOnlyList<string> Unchanged);
