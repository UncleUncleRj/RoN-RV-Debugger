namespace RoNRVDebugger.Tests;

/// <summary>A minimal agent template folder with the four session templates, made by the test.</summary>
internal static class SessionTemplates
{
    /// <summary>The first prompt: one line, full of the characters cmd.exe treats specially.</summary>
    public const string KickstartText = "Read CLAUDE.md in {{WORKSPACE}}, say \"hi & bye (100%) ^ <ok>|!\" %OS% then begin.";

    public const string ResumeText = "Welcome back: check status, then carry on.";

    /// <summary>Writes &lt;agent&gt;\templates\{mcp.json.tmpl,session-settings.json.tmpl,kickstart.txt,resume.txt}; returns <paramref name="agent"/>.</summary>
    public static string Make(string agent)
    {
        string templates = Directory.CreateDirectory(Path.Combine(agent, "templates")).FullName;
        File.WriteAllText(Path.Combine(templates, "mcp.json.tmpl"), """
            {
              "mcpServers": {
                "rvdbg": {
                  "command": "{{PYTHON}}",
                  "args": ["-P", "-E", "{{ENGINE}}\\mcp_server.py"],
                  "env": {"RVDBG_APP": "1", "RVDBG_STATE": "{{STATE}}", "RVDBG_VERSION": "{{VERSION}}", "RVDBG_TOOLS": "{{TOOLS}}"}
                }
              }
            }
            """);
        File.WriteAllText(Path.Combine(templates, "session-settings.json.tmpl"), """
            {
              "permissions": {"allow": ["mcp__rvdbg__*"], "disableAutoMode": "disable"},
              "hooks": {
                "Notification": [
                  {"hooks": [{"type": "command", "command": "{{PYTHON}}", "args": ["-P", "-E", "{{ENGINE}}\\rondbg.py", "agent-event", "--stdin"]}]}
                ]
              }
            }
            """);
        File.WriteAllText(Path.Combine(templates, "kickstart.txt"), KickstartText);
        File.WriteAllText(Path.Combine(templates, "resume.txt"), ResumeText);
        return agent;
    }
}
