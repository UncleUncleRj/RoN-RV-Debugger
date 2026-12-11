using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;

namespace RoNRVDebugger.Tests;

/// <summary>An engine stand-in on a loopback port that records each request line and answers with <see cref="Reply"/>.</summary>
internal sealed class RecordingEngine : IDisposable
{
    private readonly TcpListener listener = new(IPAddress.Loopback, 0);
    private readonly Task serving;

    public RecordingEngine(string reply = """{"ok": true, "data": {"shot": "x.png"}}""")
    {
        Reply = reply;
        listener.Start();
        serving = Task.Run(ServeAsync);
    }

    public string Reply { get; set; }
    public List<JsonElement> Requests { get; } = [];
    public EngineClient Client => new(() => new EnginePortFile(((IPEndPoint)listener.LocalEndpoint).Port, 0, 1, "t", "secret"));

    private async Task ServeAsync()
    {
        while (true)
        {
            TcpClient client;
            try { client = await listener.AcceptTcpClientAsync(); }
            catch (Exception e) when (e is SocketException or ObjectDisposedException) { return; }
            using (client)
            {
                var reader = new StreamReader(client.GetStream(), Encoding.UTF8);
                string? line = await reader.ReadLineAsync();
                if (line is null) continue;
                lock (Requests) Requests.Add(TestJson.Parse(line));
                byte[] answer = Encoding.UTF8.GetBytes(Reply + "\n");
                await client.GetStream().WriteAsync(answer);
            }
        }
    }

    public void Dispose()
    {
        listener.Stop();
        serving.Wait(TimeSpan.FromSeconds(5));
    }
}
