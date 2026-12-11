namespace RoNRVDebugger;

/// <summary>Where the program's parts are: the Python that runs the engine, and the engine, page, agent template and notices folders.</summary>
/// <param name="Build">"dev" for a source folder; otherwise the payload's build id.</param>
internal sealed record RuntimePaths(string Python, string Engine, string Ui, string Agent, string Notices, string Build);
