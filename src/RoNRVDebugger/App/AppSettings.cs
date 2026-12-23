using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace RoNRVDebugger;

/// <summary>
/// The host's settings, &lt;home&gt;\settings.json. Fields this version does not know are kept and written back.
/// </summary>
internal sealed class AppSettings
{
    /// <summary>The largest prefs object, as compact UTF-8 JSON.</summary>
    public const int MaxPrefsBytes = 64 * 1024;

    /// <summary>
    /// The agent's models: "haiku" (the default), "sonnet", "opus", and "default", an earlier setting's value that
    /// keeps meaning what it meant (<see cref="ClaudeLaunch.LegacyDefaultModel"/>), so a stored choice never changes.
    /// </summary>
    public static readonly IReadOnlyList<string> AgentModels = ["haiku", "sonnet", "opus", "default"];

    /// <summary>The agent's toolsets: "code" (a few tools and programs) or "classic" (one tool per function).</summary>
    public static readonly IReadOnlyList<string> AgentToolsets = ["code", "classic"];

    // Relaxed escaping keeps paths such as C:\Users\Zoë readable in the file, and measures prefs as they are stored.
    private static readonly JsonSerializerOptions CompactJson = new(JsonSerializerDefaults.Web)
    {
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };
    private static readonly JsonSerializerOptions FileJson = new(CompactJson) { WriteIndented = true };

    private readonly Lock gate = new();

    public int Schema { get; set; } = 1;
    public string? GameDir { get; set; }
    public string? WorkspaceDir { get; set; }
    public string? ClaudePath { get; set; }
    public bool SetupDone { get; set; }
    public bool StartAgentWithGame { get; set; } = true;
    public string AgentModel { get; set; } = "haiku";
    public string AgentTools { get; set; } = "code";
    public bool UseOwnClaudeSetup { get; set; }
    public bool AutoPlay { get; set; } = true;
    public WindowPlacement? Window { get; set; }

    /// <summary>The page's own preferences, a JSON object of at most 64 KiB; change it with <see cref="SetPrefs"/>.</summary>
    [JsonInclude]
    public JsonElement Prefs { get; private set; } = EmptyObject();

    [JsonExtensionData]
    public Dictionary<string, JsonElement>? Unknown { get; set; }

    [JsonIgnore]
    public string FilePath { get; private set; } = "";

    /// <summary>
    /// Reads &lt;home&gt;\settings.json. A missing file gives the defaults; an unreadable one is moved to settings.json.bad
    /// and the defaults are used; values the program cannot use are replaced by their defaults.
    /// </summary>
    public static AppSettings Load(string home)
    {
        string file = Path.Combine(home, "settings.json");
        AppSettings? settings = null;
        if (File.Exists(file))
        {
            try { settings = JsonSerializer.Deserialize<AppSettings>(File.ReadAllText(file), FileJson); }
            catch (JsonException e)
            {
                File.Move(file, file + ".bad", overwrite: true);
                HostLog.Write($"settings.json could not be read ({e.Message}); it is now settings.json.bad and the defaults apply.");
            }
        }
        settings ??= new AppSettings();
        settings.FilePath = file;
        settings.Normalize();
        return settings;
    }

    /// <summary>Writes the file atomically (a temporary file, then a replace).</summary>
    public void Save()
    {
        lock (gate)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(FilePath)!);
            string temp = FilePath + ".tmp";
            File.WriteAllText(temp, JsonSerializer.Serialize(this, FileJson));
            File.Move(temp, FilePath, overwrite: true);
        }
    }

    /// <summary>Replaces the prefs object. Not an object, or over 64 KiB: ArgumentException, and nothing changes.</summary>
    public void SetPrefs(JsonElement prefs)
    {
        if (prefs.ValueKind != JsonValueKind.Object)
            throw new ArgumentException("prefs must be a JSON object.");
        byte[] compact = JsonSerializer.SerializeToUtf8Bytes(prefs, CompactJson);
        if (compact.Length > MaxPrefsBytes)
            throw new ArgumentException($"prefs is {compact.Length:N0} bytes; the limit is {MaxPrefsBytes:N0}.");
        using var document = JsonDocument.Parse(compact);
        lock (gate) Prefs = document.RootElement.Clone();
    }

    /// <summary>
    /// Applies a PUT /host/settings body: any settings field but window and prefs. schema and setupDone are read-only
    /// here and ignored. Every field is checked before any changes, so a bad body changes nothing (ArgumentException).
    /// </summary>
    public void Update(JsonElement patch)
    {
        if (patch.ValueKind != JsonValueKind.Object)
            throw new ArgumentException("The settings must be a JSON object.");
        var changes = new List<Action>();
        foreach (JsonProperty field in patch.EnumerateObject())
        {
            JsonElement value = field.Value;
            switch (field.Name)
            {
                case "schema" or "setupDone":
                    break;
                case "gameDir":
                    string? game = FullPathOrNull(field.Name, value);
                    changes.Add(() => GameDir = game);
                    break;
                case "workspaceDir":
                    string? workspace = FullPathOrNull(field.Name, value);
                    changes.Add(() => WorkspaceDir = workspace);
                    break;
                case "claudePath":
                    string? claude = FullPathOrNull(field.Name, value);
                    if (claude is not null && !IsClaudeFile(claude))
                        throw new ArgumentException("claudePath must be the full path of claude.exe or claude.cmd (Claude Code itself).");
                    changes.Add(() => ClaudePath = claude);
                    break;
                case "startAgentWithGame":
                    bool withGame = Flag(field.Name, value);
                    changes.Add(() => StartAgentWithGame = withGame);
                    break;
                case "useOwnClaudeSetup":
                    bool own = Flag(field.Name, value);
                    changes.Add(() => UseOwnClaudeSetup = own);
                    break;
                case "autoPlay":
                    bool autoPlay = Flag(field.Name, value);
                    changes.Add(() => AutoPlay = autoPlay);
                    break;
                case "agentModel":
                    string? model = value.ValueKind == JsonValueKind.String ? value.GetString() : null;
                    if (model is null || !AgentModels.Contains(model))
                        throw new ArgumentException($"agentModel must be one of {string.Join(", ", AgentModels)}.");
                    changes.Add(() => AgentModel = model);
                    break;
                case "agentTools":
                    string? tools = value.ValueKind == JsonValueKind.String ? value.GetString() : null;
                    if (tools is null || !AgentToolsets.Contains(tools))
                        throw new ArgumentException($"agentTools must be one of {string.Join(", ", AgentToolsets)}.");
                    changes.Add(() => AgentTools = tools);
                    break;
                case "window" or "prefs":
                    throw new ArgumentException($"{field.Name} is not a setting here (prefs: PUT /host/prefs; window: the window keeps it).");
                default:
                    throw new ArgumentException($"Unknown setting: {field.Name}");
            }
        }
        lock (gate)
            foreach (Action change in changes) change();
    }

    /// <summary>What GET/PUT /host/settings show: the fields but window and prefs, in the file's order.</summary>
    public object PublicView() => new
    {
        schema = Schema,
        gameDir = GameDir,
        workspaceDir = WorkspaceDir,
        claudePath = ClaudePath,
        setupDone = SetupDone,
        startAgentWithGame = StartAgentWithGame,
        agentModel = AgentModel,
        agentTools = AgentTools,
        useOwnClaudeSetup = UseOwnClaudeSetup,
        autoPlay = AutoPlay
    };

    private void Normalize()
    {
        GameDir = UsablePath(GameDir);
        WorkspaceDir = UsablePath(WorkspaceDir);
        ClaudePath = UsablePath(ClaudePath) is { } claude && IsClaudeFile(claude) ? claude : null;
        if (!AgentModels.Contains(AgentModel)) AgentModel = "haiku";
        if (!AgentToolsets.Contains(AgentTools)) AgentTools = "code";
        if (Window is { W: <= 0 } or { H: <= 0 }) Window = null;
        if (Prefs.ValueKind != JsonValueKind.Object || JsonSerializer.SerializeToUtf8Bytes(Prefs, CompactJson).Length > MaxPrefsBytes)
            Prefs = EmptyObject();
    }

    /// <summary>
    /// Whether <paramref name="path"/> names claude.exe or claude.cmd (any case): the setting chooses which Claude Code
    /// runs, never which program, so a changed setting cannot start anything else.
    /// </summary>
    private static bool IsClaudeFile(string path) =>
        Path.GetFileName(path) is { } name &&
        (name.Equals("claude.exe", StringComparison.OrdinalIgnoreCase) || name.Equals("claude.cmd", StringComparison.OrdinalIgnoreCase));

    private static string? UsablePath(string? path) =>
        string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ? null : path;

    /// <summary>A full path, or null (an empty string clears the setting too).</summary>
    private static string? FullPathOrNull(string name, JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Null) return null;
        if (value.ValueKind != JsonValueKind.String)
            throw new ArgumentException($"{name} must be a full path or null.");
        string path = value.GetString()!;
        if (path.Trim().Length == 0) return null;
        if (!Path.IsPathFullyQualified(path))
            throw new ArgumentException($"{name} must be a full path, such as D:\\Games\\Rise of Nations.");
        return path;
    }

    private static bool Flag(string name, JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        _ => throw new ArgumentException($"{name} must be true or false.")
    };

    private static JsonElement EmptyObject()
    {
        using var document = JsonDocument.Parse("{}");
        return document.RootElement.Clone();
    }
}
