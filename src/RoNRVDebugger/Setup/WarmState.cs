using System.Text.Json.Serialization;

namespace RoNRVDebugger;

/// <summary>The warm-up step (C7): state idle|running|done|failed, the cache being built, and why it failed.</summary>
internal sealed record WarmState(string State, string? Step,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Error = null)
{
    public static readonly WarmState Idle = new("idle", null);
}
