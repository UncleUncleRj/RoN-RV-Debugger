using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace RoNRVDebugger;

/// <summary>
/// What one write of the workspace did, by manifest path (C9): <see cref="Written"/> created or updated, <see cref="Kept"/>
/// the person's files left as they are although the template's differ, <see cref="New"/> the .new files written beside
/// kept owned files, <see cref="Unchanged"/> already the same as the template's.
/// </summary>
internal sealed record WorkspaceReport(IReadOnlyList<string> Written, IReadOnlyList<string> Kept, IReadOnlyList<string> New,
    IReadOnlyList<string> Unchanged);

/// <summary>
/// Writes the agent's workspace from the template (contract C9) and tells whether a workspace is up to date. Owned files
/// are ours: overwritten while the person has not changed them, otherwise ours goes to &lt;path&gt;.new. Seeded files are
/// theirs once written. Merged files (ronplay.md) are both: ours with the lines written there since we last wrote it
/// (<see cref="NotesMerge"/>), told apart by the copy of ours kept in &lt;workspace&gt;\.rvdbg\base\.
/// &lt;workspace&gt;\.rvdbg\written.json records the hash of everything we wrote.
/// </summary>
internal static class WorkspaceWriter
{
    public const string RecordFile = ".rvdbg/written.json";

    /// <summary>Where the template's copy of each merged file goes, as last written (tools\pull_lessons.py reads it too).</summary>
    public const string BaseDir = ".rvdbg/base/";

    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);
    private static readonly JsonSerializerOptions RecordJson = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    /// <summary>
    /// Writes or updates the workspace. Every template file is read and rendered before anything is written, so a broken
    /// template (FileNotFoundException, InvalidDataException) leaves the workspace as it was. Each file is written atomically
    /// (a temporary file, then a move); written.json goes last.
    /// </summary>
    public static WorkspaceReport Write(string templateDir, string workspaceDir, RenderValues v)
    {
        Manifest manifest = Manifest.Read(templateDir);
        Dictionary<string, byte[]> owned = manifest.Owned.ToDictionary(path => path, path => Render(templateDir, manifest, path, v));
        Dictionary<string, byte[]> seeded = manifest.Seeded.ToDictionary(path => path, path => Source(templateDir, path));
        Dictionary<string, byte[]> merged = manifest.Merged.ToDictionary(path => path, path => Source(templateDir, path));
        Dictionary<string, string> record = ReadRecord(workspaceDir)?.Files ?? new(StringComparer.Ordinal);
        var files = new Dictionary<string, string>(StringComparer.Ordinal);
        List<string> written = [], kept = [], fresh = [], unchanged = [];

        foreach ((string path, byte[] ours) in owned)
        {
            string target = Target(workspaceDir, path), hash = Hash(ours);
            files[path] = hash;
            if (!File.Exists(target))
            {
                WriteAtomic(target, ours);
                written.Add(path);
                continue;
            }
            string current = Hash(File.ReadAllBytes(target));
            if (current == hash)
                unchanged.Add(path);
            else if (record.TryGetValue(path, out string? recorded) && current == recorded)
            {
                WriteAtomic(target, ours);
                written.Add(path);
            }
            else
            {
                WriteAtomic(target + ".new", ours);
                kept.Add(path);
                fresh.Add(path + ".new");
            }
        }
        foreach ((string path, byte[] ours) in seeded)
        {
            string target = Target(workspaceDir, path);
            if (File.Exists(target))
            {
                kept.Add(path);
                files[path] = record.GetValueOrDefault(path) ?? Hash(ours);
                continue;
            }
            WriteAtomic(target, ours);
            written.Add(path);
            files[path] = Hash(ours);
        }
        foreach ((string path, byte[] ours) in merged)
        {
            string target = Target(workspaceDir, path), baseFile = Target(workspaceDir, BaseDir + path);
            files[path] = Hash(ours);
            if (!File.Exists(target))
            {
                WriteAtomic(target, ours);
                written.Add(path);
            }
            else
            {
                byte[] current = File.ReadAllBytes(target);
                string? old = File.Exists(baseFile) ? Utf8.GetString(File.ReadAllBytes(baseFile)) : null;
                byte[] next = Utf8.GetBytes(NotesMerge.Merge(Utf8.GetString(ours), Utf8.GetString(current), old, out _));
                if (next.AsSpan().SequenceEqual(current))
                    unchanged.Add(path);
                else
                {
                    WriteAtomic(target, next);
                    written.Add(path);
                }
            }
            if (!File.Exists(baseFile) || !File.ReadAllBytes(baseFile).AsSpan().SequenceEqual(ours)) WriteAtomic(baseFile, ours);
        }

        byte[] json = JsonSerializer.SerializeToUtf8Bytes(new Record(manifest.Version, files), RecordJson);
        WriteAtomic(Target(workspaceDir, RecordFile), json);
        return new WorkspaceReport(written, kept, fresh, unchanged);
    }

    /// <summary>
    /// missing: no workspace written there (no readable written.json). outdated: written by another template version, or a
    /// file is missing, or an owned file would come out different now (a new template, engine or state path). ok otherwise;
    /// the person's own edits do not count.
    /// </summary>
    public static string Inspect(string templateDir, string workspaceDir, RenderValues v)
    {
        Record? record = ReadRecord(workspaceDir);
        if (record is null) return "missing";
        Manifest manifest = Manifest.Read(templateDir);
        if (record.Version != manifest.Version) return "outdated";
        foreach (string path in manifest.Owned)
        {
            if (!File.Exists(Target(workspaceDir, path)) || !record.Files.TryGetValue(path, out string? recorded) ||
                recorded != Hash(Render(templateDir, manifest, path, v)))
                return "outdated";
        }
        return manifest.Seeded.Concat(manifest.Merged).All(path => File.Exists(Target(workspaceDir, path))) ? "ok" : "outdated";
    }

    /// <summary>A value as it goes between the double quotes of a .cmd line: each % doubled, since batch expands %...% there.</summary>
    public static string CmdEscape(string value) => value.Replace("%", "%%", StringComparison.Ordinal);

    /// <summary>An owned file: rendered from its template when the manifest names one, else the template folder's copy.</summary>
    private static byte[] Render(string templateDir, Manifest manifest, string path, RenderValues v)
    {
        if (!manifest.Rendered.TryGetValue(path, out string? template)) return Source(templateDir, path);
        string text = Utf8.GetString(Source(templateDir, template));
        Func<string, string>? escape = Path.GetExtension(path).ToLowerInvariant() switch
        {
            ".json" => RenderValues.JsonEscape,
            ".cmd" or ".bat" => CmdEscape,
            _ => null
        };
        return Utf8.GetBytes(v.Fill(text, escape));
    }

    private static byte[] Source(string templateDir, string path)
    {
        string file = Target(templateDir, path);
        try { return File.ReadAllBytes(file); }
        catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException)
        {
            throw new FileNotFoundException($"The agent template lacks {file}.", file, e);
        }
    }

    /// <summary>A manifest path (forward slashes) under <paramref name="root"/>.</summary>
    private static string Target(string root, string path) => Path.Combine(root, path.Replace('/', Path.DirectorySeparatorChar));

    private static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    private static void WriteAtomic(string target, byte[] bytes)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        string temp = target + ".rvdbg-tmp";
        File.WriteAllBytes(temp, bytes);
        File.Move(temp, target, overwrite: true);
    }

    /// <summary>written.json, or null when there is none or it cannot be read.</summary>
    private static Record? ReadRecord(string workspaceDir)
    {
        try
        {
            using var document = JsonDocument.Parse(File.ReadAllBytes(Target(workspaceDir, RecordFile)));
            JsonElement root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object ||
                !root.TryGetProperty("version", out JsonElement version) || version.ValueKind != JsonValueKind.String ||
                !root.TryGetProperty("files", out JsonElement files) || files.ValueKind != JsonValueKind.Object)
                return null;
            var hashes = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (JsonProperty file in files.EnumerateObject())
                if (file.Value.ValueKind == JsonValueKind.String) hashes[file.Name] = file.Value.GetString()!;
            return new Record(version.GetString()!, hashes);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException)
        {
            return null;
        }
    }

    /// <summary>written.json (C9): {"version", "files": {path: sha256}}.</summary>
    private sealed record Record(
        [property: System.Text.Json.Serialization.JsonPropertyName("version")] string Version,
        [property: System.Text.Json.Serialization.JsonPropertyName("files")] Dictionary<string, string> Files);

    /// <summary>agent\manifest.json (C9).</summary>
    private sealed record Manifest(string Version, IReadOnlyList<string> Owned, IReadOnlyList<string> Seeded,
        IReadOnlyList<string> Merged, IReadOnlyDictionary<string, string> Rendered)
    {
        public static Manifest Read(string templateDir)
        {
            string file = Path.Combine(templateDir, "manifest.json");
            JsonElement root;
            try
            {
                using var document = JsonDocument.Parse(Source(templateDir, "manifest.json"));
                root = document.RootElement.Clone();
            }
            catch (JsonException e)
            {
                throw new InvalidDataException($"{file} is not JSON: {e.Message}", e);
            }
            if (root.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException($"{file} is not a JSON object.");
            string version = root.TryGetProperty("version", out JsonElement v) && v.ValueKind == JsonValueKind.String
                ? v.GetString()! : throw new InvalidDataException($"{file} has no version.");
            string[] owned = Paths(file, root, "owned"), seeded = Paths(file, root, "seeded");
            var rendered = new Dictionary<string, string>(StringComparer.Ordinal);
            if (root.TryGetProperty("rendered", out JsonElement map))
            {
                if (map.ValueKind != JsonValueKind.Object) throw new InvalidDataException($"{file}: rendered must be an object.");
                foreach (JsonProperty entry in map.EnumerateObject())
                {
                    if (entry.Value.ValueKind != JsonValueKind.String)
                        throw new InvalidDataException($"{file}: rendered.{entry.Name} must name a template file.");
                    rendered[Check(file, entry.Name)] = Check(file, entry.Value.GetString()!);
                }
            }
            string[] merged = root.TryGetProperty("merged", out _) ? Paths(file, root, "merged") : [];  // optional
            if (owned.Intersect(seeded, StringComparer.OrdinalIgnoreCase).FirstOrDefault() is { } both)
                throw new InvalidDataException($"{file}: {both} is both owned and seeded.");
            if (merged.FirstOrDefault(path => owned.Concat(seeded).Contains(path, StringComparer.OrdinalIgnoreCase)) is { } twice)
                throw new InvalidDataException($"{file}: {twice} is merged and also owned or seeded.");
            return new Manifest(version, owned, seeded, merged, rendered);
        }

        private static string[] Paths(string file, JsonElement root, string name)
        {
            if (!root.TryGetProperty(name, out JsonElement list) || list.ValueKind != JsonValueKind.Array)
                throw new InvalidDataException($"{file} has no {name} list.");
            return [.. list.EnumerateArray().Select(item => item.ValueKind == JsonValueKind.String
                ? Check(file, item.GetString()!)
                : throw new InvalidDataException($"{file}: {name} must list paths."))];
        }

        /// <summary>A relative path that stays inside its folder (no drive, no root, no ..).</summary>
        private static string Check(string file, string path)
        {
            string[] parts = path.Replace('\\', '/').Split('/');
            if (path.Length == 0 || Path.IsPathRooted(path) || path.Contains(':') ||
                parts.Any(part => part is "" or "." or ".."))
                throw new InvalidDataException($"{file}: \"{path}\" must be a relative path inside the folder.");
            return path;
        }
    }
}
