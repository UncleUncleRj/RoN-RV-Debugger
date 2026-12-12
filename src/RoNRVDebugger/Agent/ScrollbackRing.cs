using System.Text;

namespace RoNRVDebugger;

/// <summary>The last output of a terminal, at most a fixed number of UTF-8 bytes, cut only between characters.</summary>
internal sealed class ScrollbackRing(int capacityBytes)
{
    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    private readonly LinkedList<string> chunks = new();
    private long bytes;

    public void Append(string text)
    {
        if (text.Length == 0) return;
        chunks.AddLast(text);
        bytes += Utf8.GetByteCount(text);
        while (bytes > capacityBytes)
        {
            string first = chunks.First!.Value;
            int firstBytes = Utf8.GetByteCount(first);
            if (bytes - firstBytes >= capacityBytes)
            {
                chunks.RemoveFirst();
                bytes -= firstBytes;
                continue;
            }
            long excess = bytes - capacityBytes;
            int cut = 0, removed = 0;
            while (removed < excess)
            {
                int step = char.IsHighSurrogate(first[cut]) && cut + 1 < first.Length && char.IsLowSurrogate(first[cut + 1]) ? 2 : 1;
                removed += Utf8.GetByteCount(first.AsSpan(cut, step));
                cut += step;
            }
            chunks.First.Value = first[cut..];
            bytes -= removed;
        }
    }

    public string Text() => string.Concat(chunks);

    public void Clear()
    {
        chunks.Clear();
        bytes = 0;
    }
}
