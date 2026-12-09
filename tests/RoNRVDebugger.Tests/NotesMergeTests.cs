using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>
/// NotesMerge against tests\build\notes_merge_cases.json, the cases tools\pull_lessons.py's tests run too, so the merge
/// into the workspace (program start) and the merge into the repository (the pull) stay the same.
/// </summary>
public sealed class NotesMergeTests
{
    private static string Crlf(IEnumerable<string> lines) => string.Concat(lines.Select(line => line + "\r\n"));

    private static string[] Lines(JsonElement array) => [.. array.EnumerateArray().Select(e => e.GetString()!)];

    public static TheoryData<string> Cases()
    {
        var data = new TheoryData<string>();
        foreach (JsonElement c in Load().EnumerateArray())
        {
            // The host's merge has no skip list (lines pulled before): that is the pull's alone.
            if (c.GetProperty("skip").GetArrayLength() == 0) data.Add(c.GetProperty("name").GetString()!);
        }
        return data;
    }

    private static JsonElement Load() =>
        TestJson.Parse(File.ReadAllText(Path.Combine(SourceTree.Root, "tests", "build", "notes_merge_cases.json"))).GetProperty("cases");

    [Theory]
    [MemberData(nameof(Cases))]
    public void Shared_case(string name)
    {
        JsonElement c = Load().EnumerateArray().Single(e => e.GetProperty("name").GetString() == name);
        string? @base = c.GetProperty("base").ValueKind == JsonValueKind.Null ? null : Crlf(Lines(c.GetProperty("base")));

        string merged = NotesMerge.Merge(Crlf(Lines(c.GetProperty("target"))), Crlf(Lines(c.GetProperty("workspace"))), @base, out _);

        Assert.Equal(Crlf(Lines(c.GetProperty("expected"))), merged);
    }

    [Fact]
    public void All_but_the_skip_cases_run_here()
    {
        Assert.True(Cases().Count >= 9, "the shared cases file holds the host's cases");
    }

    [Fact]
    public void Line_endings_and_the_last_newline_are_the_templates()
    {
        Assert.Equal("## a\n- x\n- y", NotesMerge.Merge("## a\n- x", "## a\r\n- x\r\n- y\r\n", null, out int added));
        Assert.Equal(1, added);
    }

    [Fact]
    public void Nothing_added_returns_the_template_as_it_is()
    {
        const string template = "## a\r\n- x  \r\n";
        Assert.Same(template, NotesMerge.Merge(template, "## a\r\n- x\r\n", null, out int added));
        Assert.Equal(0, added);
    }
}
