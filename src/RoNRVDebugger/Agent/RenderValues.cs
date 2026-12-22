using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace RoNRVDebugger;

/// <summary>
/// The values of the template placeholders {{PYTHON}} {{ENGINE}} {{STATE}} {{WORKSPACE}} {{VERSION}} {{TOOLS}}
/// {{MODEL}}: the session files here and the workspace files fill them in. Tools is the agent's toolset, "code" or
/// "classic"; Model is the picked model as --model gets it (<see cref="ClaudeLaunch.ModelAlias"/>).
/// </summary>
internal sealed partial record RenderValues(string Python, string Engine, string State, string Workspace, string Version,
    string Tools = "code", string Model = "haiku")
{
    // Relaxed escaping keeps paths such as C:\Users\Zoë readable in the files; quotes, backslashes and controls are escaped.
    private static readonly JavaScriptEncoder Relaxed = JavaScriptEncoder.UnsafeRelaxedJsonEscaping;

    /// <summary>
    /// Replaces every placeholder in <paramref name="template"/>, passing each value through <paramref name="escape"/> first
    /// (none: the values go in as they are). A placeholder this version does not know is an InvalidDataException.
    /// </summary>
    public string Fill(string template, Func<string, string>? escape = null)
    {
        escape ??= value => value;
        return Placeholder().Replace(template, match => match.Groups[1].Value switch
        {
            "PYTHON" => escape(Python),
            "ENGINE" => escape(Engine),
            "STATE" => escape(State),
            "WORKSPACE" => escape(Workspace),
            "VERSION" => escape(Version),
            "TOOLS" => escape(Tools),
            "MODEL" => escape(Model),
            _ => throw new InvalidDataException($"The template has a placeholder this version does not know: {match.Value}")
        });
    }

    /// <summary>A value as it goes between the double quotes of a JSON string (no quotes added).</summary>
    public static string JsonEscape(string value) => JsonEncodedText.Encode(value, Relaxed).ToString();

    [GeneratedRegex(@"\{\{([A-Z_]+)\}\}")]
    private static partial Regex Placeholder();
}
