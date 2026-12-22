using System.Net;
using System.Security.Cryptography;

namespace RoNRVDebugger.Tests;

/// <summary>A release asset served by a handler: its bytes, what GitHub would say about them, and how the body fails.</summary>
internal sealed class FakeRelease : HttpMessageHandler
{
    public const string Url = "https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/download/v1.4.0/RoN-Debugger.exe";

    public byte[] Body { get; init; } = [.. Enumerable.Range(0, 200_000).Select(i => (byte)(i * 7))];

    /// <summary>The bytes sent before <see cref="Then"/> happens; null: the whole body.</summary>
    public int? SendOnly { get; init; }

    /// <summary>After <see cref="SendOnly"/> bytes: "cut" (the connection breaks) or "stall" (no more data).</summary>
    public string Then { get; init; } = "cut";

    /// <summary>The download answers once this completes.</summary>
    public Task Release { get; init; } = Task.CompletedTask;

    public HttpStatusCode Status { get; init; } = HttpStatusCode.OK;

    public int Requests;

    public HttpRequestMessage? Asked { get; private set; }

    public AppAsset Asset => new(Url, Body.Length, Convert.ToHexStringLower(SHA256.HashData(Body)));

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        Interlocked.Increment(ref Requests);
        Asked = request;
        await Release.WaitAsync(cancellationToken);
        HttpContent content = SendOnly is { } some
            ? new StreamContent(new Broken(Body[..some], Then == "stall"))
            : new ByteArrayContent(Body);
        return new HttpResponseMessage(Status) { Content = content };
    }

    private sealed class Broken(byte[] bytes, bool stall) : Stream
    {
        private int at;

        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            if (at == bytes.Length)
            {
                if (!stall) throw new IOException("The connection was reset.");
                await Task.Delay(Timeout.Infinite, cancellationToken);
            }
            int count = Math.Min(buffer.Length, bytes.Length - at);
            bytes.AsMemory(at, count).CopyTo(buffer);
            at += count;
            return count;
        }

        public override int Read(byte[] buffer, int offset, int count) =>
            ReadAsync(buffer.AsMemory(offset, count)).AsTask().GetAwaiter().GetResult();

        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => at; set => throw new NotSupportedException(); }
        public override void Flush() { }
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }
}
