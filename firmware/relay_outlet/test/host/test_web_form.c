// Host tests: form value decoding and the Host header check of the web server.
#include "check.h"
#include "web_form.h"

static size_t dec(const char *in, char *out)
{
    strcpy(out, in);
    return web_url_decode(out);
}

int main(void)
{
    char b[128];

    CHECK(dec("plain", b) == 5 && strcmp(b, "plain") == 0);
    CHECK(dec("a+b%20c", b) == 5 && strcmp(b, "a b c") == 0);
    CHECK(dec("p%40ss%26w%3Drd%21", b) == 10 && strcmp(b, "p@ss&w=rd!") == 0);
    CHECK(dec("%2b%2B", b) == 2 && strcmp(b, "++") == 0);
    CHECK(dec("caf%C3%A9", b) == 5 && strcmp(b, "caf\xC3\xA9") == 0);
    CHECK(dec("", b) == 0 && b[0] == 0);
    // Malformed escapes are kept, never read past the end.
    CHECK(dec("100%", b) == 4 && strcmp(b, "100%") == 0);
    CHECK(dec("%4", b) == 2 && strcmp(b, "%4") == 0);
    CHECK(dec("%zz1", b) == 4 && strcmp(b, "%zz1") == 0);
    CHECK(dec("%%41", b) == 2 && strcmp(b, "%A") == 0);
    // A fully encoded 64-character password decodes to 64 characters.
    char enc[3 * 64 + 1] = "";
    for (int i = 0; i < 64; i++) strcat(enc, "%23");
    char big[3 * 64 + 1];
    CHECK(dec(enc, big) == 64 && big[0] == '#' && big[63] == '#');

    const char *hn = "relay-b-1a2b";
    CHECK(web_host_allowed("192.168.1.57", hn));
    CHECK(web_host_allowed("192.168.4.1:80", hn));
    CHECK(web_host_allowed("[fe80::1]:80", hn));
    CHECK(web_host_allowed("relay-b-1a2b", hn));
    CHECK(web_host_allowed("relay-b-1a2b.local", hn));
    CHECK(web_host_allowed("Relay-B-1A2B.Local:80", hn));
    CHECK(web_host_allowed("relay-b-1a2b.local.", hn));
    CHECK(!web_host_allowed("evil.example.com", hn));
    CHECK(!web_host_allowed("relay-b-1a2b.example.com", hn));
    CHECK(!web_host_allowed("relay-b-1a2b.localx", hn));
    CHECK(!web_host_allowed("relay-b-1a2bx", hn));
    CHECK(!web_host_allowed("relay-b", hn));
    CHECK(!web_host_allowed("192.168.1.57.example.com", hn));
    CHECK(!web_host_allowed("", hn));
    CHECK(!web_host_allowed(":80", hn));
    CHECK(!web_host_allowed("anything", ""));

    TEST_DONE("web_form");
    return 0;
}
