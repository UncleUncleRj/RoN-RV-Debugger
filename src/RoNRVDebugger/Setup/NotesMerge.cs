namespace RoNRVDebugger;

/// <summary>
/// The merge of a "merged" workspace file (agent\manifest.json; ronplay.md): the template plus the lines written in the
/// workspace since the program last wrote it there (the person's lessons, the agent's own tips). Each added line goes to
/// the end of its section (its "## " heading); a section the template lacks goes at the end. tools\pull_lessons.py does
/// the same merge into the repository's template; both follow tests\build\notes_merge_cases.json.
/// </summary>
internal static class NotesMerge
{
    /// <summary>
    /// The template with the workspace's added lines: those neither the template nor the base (the template the program
    /// last wrote there; null when there is none) holds, each once, in the workspace's order. Headings and blank lines are
    /// never added. No added line: the template as it is. Line endings and the last newline are the template's.
    /// </summary>
    public static string Merge(string template, string workspace, string? @base, out int added)
    {
        (List<string> target, string newline, bool final) = Split(template);
        List<(string Section, string Line)> lines = Added(target, Split(workspace).Lines, @base is null ? null : Split(@base).Lines);
        added = lines.Count;
        if (lines.Count == 0) return template;
        return string.Join(newline, Insert(target, lines)) + (final ? newline : "");
    }

    private static string Key(string line) => line.TrimEnd();

    private static bool Structure(string key) => key.Length == 0 || key.TrimStart().StartsWith('#');

    private static bool IsHeading(string line) => Key(line).StartsWith("## ", StringComparison.Ordinal);

    /// <summary>Each line's section: the key of the last "## " heading at or above it ("" before the first).</summary>
    private static List<string> Sections(List<string> lines)
    {
        var sections = new List<string>(lines.Count);
        string current = "";
        foreach (string line in lines)
        {
            if (IsHeading(line)) current = Key(line);
            sections.Add(current);
        }
        return sections;
    }

    private static List<(string Section, string Line)> Added(List<string> target, List<string> workspace, List<string>? @base)
    {
        var known = new HashSet<string>(target.Select(Key), StringComparer.Ordinal);
        if (@base is not null) known.UnionWith(@base.Select(Key));
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var added = new List<(string, string)>();
        List<string> sections = Sections(workspace);
        for (int i = 0; i < workspace.Count; i++)
        {
            string key = Key(workspace[i]);
            if (Structure(key) || known.Contains(key) || !seen.Add(key)) continue;
            added.Add((sections[i], key));
        }
        return added;
    }

    /// <summary>(start, end) of a section's lines: its heading up to the next "## " heading; "" is the part before the first.</summary>
    private static (int Start, int End)? Span(List<string> lines, string section)
    {
        List<int> headings = [.. Enumerable.Range(0, lines.Count).Where(i => IsHeading(lines[i]))];
        if (section.Length == 0) return (0, headings.Count > 0 ? headings[0] : lines.Count);
        for (int n = 0; n < headings.Count; n++)
            if (Key(lines[headings[n]]) == section)
                return (headings[n], n + 1 < headings.Count ? headings[n + 1] : lines.Count);
        return null;
    }

    /// <summary>The target with each added line after the last non-blank line of its section; a missing section at the end.</summary>
    private static List<string> Insert(List<string> target, List<(string Section, string Line)> added)
    {
        var lines = new List<string>(target);
        foreach (string section in added.Select(a => a.Section).Distinct(StringComparer.Ordinal))
        {
            List<string> fresh = [.. added.Where(a => a.Section == section).Select(a => a.Line)];
            if (Span(lines, section) is not { } span)
            {
                if (lines.Count > 0 && Key(lines[^1]).Length > 0) lines.Add("");
                lines.Add(section);
                lines.AddRange(fresh);
                continue;
            }
            int at = span.End;      // back over trailing blank lines; a heading's own line is not blank, so it stays above
            while (at > span.Start && Key(lines[at - 1]).Length == 0) at--;
            lines.InsertRange(at, fresh);
        }
        return lines;
    }

    /// <summary>(lines without their endings, the newline the text uses, whether it ends with one).</summary>
    private static (List<string> Lines, string Newline, bool Final) Split(string text)
    {
        string newline = text.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : "\n";
        bool final = text.EndsWith('\n');
        List<string> lines = [.. text.Split('\n').Select(line => line.EndsWith('\r') ? line[..^1] : line)];
        if (final) lines.RemoveAt(lines.Count - 1);
        return (lines, newline, final);
    }
}
