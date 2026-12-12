using System.Text;

namespace RoNRVDebugger;

/// <summary>
/// The files one Claude Code session reads, rendered into &lt;home&gt;\claude\ from the agent template's templates\
/// folder before every start: mcp.json, session-settings.json and kickstart.txt (the first prompt).
/// </summary>
internal static class SessionFiles
{
    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    /// <summary>&lt;home&gt;\claude.</summary>
    public static string Folder(string home) => Path.Combine(home, "claude");

    /// <summary>The MCP configuration for --mcp-config.</summary>
    public static string McpConfig(string home) => Path.Combine(Folder(home), "mcp.json");

    /// <summary>The session's settings for --settings.</summary>
    public static string Settings(string home) => Path.Combine(Folder(home), "session-settings.json");

    /// <summary>The first prompt: the kickstart, or the resume text when the session resumes.</summary>
    public static string Kickstart(string home) => Path.Combine(Folder(home), "kickstart.txt");

    /// <summary>
    /// Renders the three files. <paramref name="templateDir"/> is the agent template folder (the one that holds templates\).
    /// The JSON files get their values JSON-escaped, the prompt gets them as they are. Every template is read before
    /// anything is written, so a missing one (FileNotFoundException) or an unknown placeholder (InvalidDataException)
    /// leaves the last session's files as they were.
    /// </summary>
    public static void Render(string templateDir, string home, RenderValues values, bool resume)
    {
        string templates = Path.Combine(templateDir, "templates");
        (string Target, string Text)[] files =
        [
            (McpConfig(home), values.Fill(Read(templates, "mcp.json.tmpl"), RenderValues.JsonEscape)),
            (Settings(home), values.Fill(Read(templates, "session-settings.json.tmpl"), RenderValues.JsonEscape)),
            (Kickstart(home), values.Fill(Read(templates, resume ? "resume.txt" : "kickstart.txt")))
        ];
        Directory.CreateDirectory(Folder(home));
        foreach ((string target, string text) in files)
        {
            string temp = target + ".tmp";
            File.WriteAllText(temp, text, Utf8);
            File.Move(temp, target, overwrite: true);
        }
    }

    private static string Read(string templates, string name)
    {
        string file = Path.Combine(templates, name);
        try { return File.ReadAllText(file, Encoding.UTF8); }
        catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new FileNotFoundException($"The agent template lacks {file}.", file, e);
        }
    }
}
