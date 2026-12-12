namespace RoNRVDebugger;

/// <summary>
/// What POST /host/markkey answers: {ok, key, error?, severeKey, severeError?}. Ok and Error are the mark key's; the
/// severe mark key is registered beside it and refused on its own (SevereError) without turning the mark key off.
/// </summary>
internal sealed record MarkKeyResult(bool Ok, string Key, string? Error, string SevereKey, string? SevereError = null);
