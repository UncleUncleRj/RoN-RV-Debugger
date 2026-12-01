namespace RoNRVDebugger;

/// <summary>
/// Placeholders for the routes later parts of the host serve: each answers 501 with a JSON error until its part replaces it
/// (the engine proxy, the agent and terminal endpoints, setup). Delete a method here when its real one exists.
/// </summary>
internal static class StubEndpoints
{
    /// <summary>The engine's routes, proxied with the secret header: /api/*, /stream.mjpg, /audio.pcm, /events; and the restart.</summary>
    public static void MapEngineProxy(this WebApplication app, HostContext ctx)
    {
        foreach (string pattern in new[] { "/api/{**rest}", "/stream.mjpg", "/audio.pcm", "/events" })
            app.Map(pattern, NotBuilt("The engine proxy"));
        app.MapPost("/host/engine/restart", NotBuilt("Restarting the engine"));
    }

    /// <summary>The agent session (C8): its state, start and stop, and the terminal WebSocket.</summary>
    public static void MapAgentEndpoints(this WebApplication app, HostContext ctx)
    {
        app.MapGet("/host/agent", NotBuilt("The agent session"));
        app.MapPost("/host/agent/start", NotBuilt("The agent session"));
        app.MapPost("/host/agent/stop", NotBuilt("The agent session"));
        app.Map("/host/term", NotBuilt("The terminal"));
    }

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
