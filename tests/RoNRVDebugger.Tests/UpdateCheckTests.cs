using System.Net;
using System.Text;

namespace RoNRVDebugger.Tests;

public sealed class UpdateCheckTests
{
    [Theory]
    [InlineData("v1.0.1", "1.0.0", true)]
    [InlineData("v1.0.10", "1.0.9", true)]   // numbers, not text: 10 > 9
    [InlineData("v.1.0.10", "1.0.9", true)]
    [InlineData("1.1", "1.0.9", true)]
    [InlineData("v2.0.0", "1.9.9", true)]
    [InlineData("v1.0.0", "1.0.0", false)]
    [InlineData("v1.0", "1.0.0", false)]
    [InlineData("v0.9.0", "1.0.0", false)]
    [InlineData("v1.0.1-rc1", "1.0.0", true)]
    [InlineData("latest", "1.0.0", false)]
    [InlineData("", "1.0.0", false)]
    public void Is_newer_compares_the_numbers(string tag, string current, bool newer) =>
        Assert.Equal(newer, UpdateCheck.IsNewer(tag, current));

    [Fact]
    public async Task Check_reads_the_latest_release()
    {
        var handler = new Answer(HttpStatusCode.OK,
            """{"tag_name":"v1.0.1","html_url":"https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/tag/v1.0.1"}""");
        using var http = new HttpClient(handler);

        UpdateInfo? update = await UpdateCheck.CheckAsync(http, "1.0.0");

        Assert.Equal(new UpdateInfo("1.0.1", "https://github.com/UncleUncleRj/RoN-RV-Debugger/releases/tag/v1.0.1"), update);
        Assert.Equal(UpdateCheck.LatestUrl, handler.Asked!.RequestUri!.ToString());
        Assert.Contains("RoN-RV-Debugger", handler.Asked.Headers.UserAgent.ToString());
        Assert.Null(await UpdateCheck.CheckAsync(http, "1.0.1"));
    }

    [Fact]
    public async Task Check_finds_nothing_without_a_release_or_with_a_foreign_link()
    {
        using var none = new HttpClient(new Answer(HttpStatusCode.NotFound, """{"message":"Not Found"}"""));
        Assert.Null(await UpdateCheck.CheckAsync(none, "1.0.0"));

        using var foreign = new HttpClient(new Answer(HttpStatusCode.OK, """{"tag_name":"v1.2.0","html_url":"https://example.com/x"}"""));
        UpdateInfo? update = await UpdateCheck.CheckAsync(foreign, "1.0.0");
        Assert.Equal(UpdateCheck.ReleasesUrl + "latest", update!.Url);
    }

    private sealed class Answer(HttpStatusCode status, string json) : HttpMessageHandler
    {
        public HttpRequestMessage? Asked { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Asked = request;
            return Task.FromResult(new HttpResponseMessage(status) { Content = new StringContent(json, Encoding.UTF8, "application/json") });
        }
    }
}
