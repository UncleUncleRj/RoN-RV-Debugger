using System.ComponentModel;
using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// The setup routes: GET /host/setup, POST /host/setup/{game,warm,claude,workspace,finish}, and POST /host/pick-folder
/// {"title","start"} → {"path"} (the window's folder dialog; 409 {"error":"no window"} without one).
/// Finish takes {"end_game"}: without it, another game folder while the engine runs a game is 409
/// {"error","game_running":true} and nothing is saved, so the page can ask first.
/// </summary>
internal static class SetupEndpoints
{
    private const int MaxBodyBytes = 64 * 1024;

    public static void MapSetupEndpoints(this WebApplication app, HostContext ctx, TerminalHub terminal)
    {
        var setup = new SetupService(ctx, terminal);
        int picking = 0;

        app.MapGet("/host/setup", async () => Results.Json(await setup.SnapshotAsync()));

        app.MapPost("/host/setup/game", (HttpContext http) => HandleAsync(http, async body =>
        {
            string? dir = Folder(body, "dir");
            return Results.Json(await setup.CheckGameAsync(dir));
        }));

        app.MapPost("/host/setup/warm", (HttpContext http) => HandleAsync(http, body =>
        {
            _ = setup.WarmAsync();
            return Results.Json(new { ok = true }, statusCode: StatusCodes.Status202Accepted);
        }));

        app.MapPost("/host/setup/claude", (HttpContext http) => HandleAsync(http, async body =>
        {
            switch (Text(body, "action"))
            {
                case "detect":
                    return Results.Json(await setup.DetectClaudeAsync());
                case "install":
                    await setup.InstallClaudeAsync();
                    return Results.Json(new { ok = true }, statusCode: StatusCodes.Status202Accepted);
                default:
                    throw new ArgumentException("action must be detect or install.");
            }
        }));

        app.MapPost("/host/setup/workspace", (HttpContext http) => HandleAsync(http, body =>
        {
            string? dir = Folder(body, "dir");
            return Results.Json(setup.WriteWorkspace(dir));
        }));

        app.MapPost("/host/setup/finish", (HttpContext http) => HandleAsync(http, async body =>
        {
            bool endGame = body.TryGetProperty("end_game", out JsonElement end) && end.ValueKind == JsonValueKind.True;
            try
            {
                await setup.FinishAsync(endGame);
            }
            catch (SetupGameRunningException e)
            {
                return Results.Json(new { error = e.Message, game_running = true }, statusCode: StatusCodes.Status409Conflict);
            }
            return Results.Json(new { ok = true });
        }));

        app.MapPost("/host/pick-folder", (HttpContext http) => HandleAsync(http, async body =>
        {
            string title = Text(body, "title") is { Length: > 0 } given ? given : "Choose a folder";
            string? start = Text(body, "start") is { } folder && Path.IsPathFullyQualified(folder) ? folder : null;
            if (ctx.PickFolder is not { } pick) throw new SetupConflictException("no window");
            if (Interlocked.Exchange(ref picking, 1) == 1) throw new SetupConflictException("A folder window is open already.");
            try
            {
                string? path = await pick(title, start).WaitAsync(http.RequestAborted);
                return Results.Json(new { path });
            }
            finally
            {
                Volatile.Write(ref picking, 0);
            }
        }));
    }

    /// <summary>
    /// Reads the body (empty: {}) and runs <paramref name="handle"/>. Bad input is 400, a step that cannot run now 409, a
    /// failure of the files or of setup_check 500; each with {"error"}.
    /// </summary>
    private static async Task HandleAsync(HttpContext http, Func<JsonElement, Task<IResult>> handle)
    {
        IResult result;
        if (await ReadBodyAsync(http) is not { } body)
        {
            result = Error(StatusCodes.Status400BadRequest, "The request body must be a JSON object of at most 64 KiB.");
        }
        else
        {
            try { result = await handle(body); }
            catch (ArgumentException e) { result = Error(StatusCodes.Status400BadRequest, e.Message); }
            catch (TerminalBusyException e) { result = Error(StatusCodes.Status409Conflict, e.Message); }
            catch (SetupConflictException e) { result = Error(StatusCodes.Status409Conflict, e.Message); }
            catch (Exception e) when (e is SetupCheckException or IOException or UnauthorizedAccessException or InvalidDataException
                                          or Win32Exception)
            {
                HostLog.Write($"{http.Request.Path} failed: {e}");
                result = Error(StatusCodes.Status500InternalServerError, e.Message);
            }
        }
        await result.ExecuteAsync(http);
    }

    private static Task HandleAsync(HttpContext http, Func<JsonElement, IResult> handle) =>
        HandleAsync(http, body => Task.FromResult(handle(body)));

    private static IResult Error(int status, string message) => Results.Json(new { error = message }, statusCode: status);

    /// <summary>A string property, null when absent or null; ArgumentException for any other kind.</summary>
    private static string? Text(JsonElement body, string name)
    {
        if (!body.TryGetProperty(name, out JsonElement value) || value.ValueKind == JsonValueKind.Null) return null;
        if (value.ValueKind != JsonValueKind.String) throw new ArgumentException($"{name} must be a string or null.");
        return value.GetString();
    }

    /// <summary>A folder property: a full path (normalised), or null when absent, null or blank.</summary>
    private static string? Folder(JsonElement body, string name)
    {
        string? path = Text(body, name)?.Trim();
        if (string.IsNullOrEmpty(path)) return null;
        if (!Path.IsPathFullyQualified(path))
            throw new ArgumentException($"{name} must be a full folder path, such as D:\\Games\\Rise of Nations.");
        try { return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path)); }
        catch (Exception e) when (e is NotSupportedException or PathTooLongException)
        {
            throw new ArgumentException($"{name}: \"{path}\" is not a usable folder path.", e);
        }
    }

    /// <summary>The body as a JSON object (an empty body is {}); null when it is not one or over 64 KiB.</summary>
    private static async Task<JsonElement?> ReadBodyAsync(HttpContext http)
    {
        using var buffer = new MemoryStream();
        byte[] chunk = new byte[8 * 1024];
        int read;
        while ((read = await http.Request.Body.ReadAsync(chunk, http.RequestAborted)) > 0)
        {
            if (buffer.Length + read > MaxBodyBytes) return null;
            buffer.Write(chunk, 0, read);
        }
        try
        {
            using var document = JsonDocument.Parse(buffer.Length == 0 ? "{}"u8.ToArray() : buffer.ToArray());
            return document.RootElement.ValueKind == JsonValueKind.Object ? document.RootElement.Clone() : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }
}
