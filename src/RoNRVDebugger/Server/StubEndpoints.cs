namespace RoNRVDebugger;

/// <summary>
/// Placeholders for the routes later parts of the host serve: each answers 501 with a JSON error until its part replaces it
/// (setup). Delete a method here when its real one exists.
/// </summary>
internal static class StubEndpoints
{
    /// <summary>First-run setup (C7 /host/setup*).</summary>
    public static void MapSetupEndpoints(this WebApplication app, HostContext ctx)
    {
        app.MapGet("/host/setup", NotBuilt("Setup"));
        foreach (string step in new[] { "game", "warm", "claude", "workspace", "finish" })
            app.MapPost($"/host/setup/{step}", NotBuilt("Setup"));
    }

    private static RequestDelegate NotBuilt(string what) => http =>
    {
        http.Response.StatusCode = StatusCodes.Status501NotImplemented;
        return http.Response.WriteAsJsonAsync(new { error = $"{what} is not built yet." });
    };
}
