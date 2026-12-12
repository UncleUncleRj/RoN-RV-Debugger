namespace RoNRVDebugger;

/// <summary>The workspace step: the folder and its state missing|ok|outdated.</summary>
internal sealed record WorkspaceInfo(string Dir, string State);
