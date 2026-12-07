// Pure helpers for the web server's request handling (unit-tested on the host).
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#include <strings.h>

static inline int web_hex_digit(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    c |= 0x20;
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return -1;
}

// Percent-decode a form / query value in place ("%20" and "+" -> space).
// A '%' that is not followed by two hex digits is kept as it is.
// Returns the decoded length.
static inline size_t web_url_decode(char *s)
{
    char *o = s;
    for (char *p = s; *p; p++) {
        int hi, lo;
        if (*p == '+') {
            *o++ = ' ';
        } else if (*p == '%' && (hi = web_hex_digit((unsigned char)p[1])) >= 0 &&
                   (lo = web_hex_digit((unsigned char)p[2])) >= 0) {
            *o++ = (char)((hi << 4) | lo);
            p += 2;
        } else {
            *o++ = *p;
        }
    }
    *o = 0;
    return (size_t)(o - s);
}

// True if a request's Host header names this outlet directly: a numeric
// address, the hostname, or hostname.local (a port is ignored). A page on
// another site that points its own domain name at the outlet's address (DNS
// rebinding) arrives with that foreign name in Host and is refused.
static inline bool web_host_allowed(const char *host, const char *hostname)
{
    if (!host || !host[0]) return false;
    if (host[0] == '[') return true; // IPv6 literal
    size_t len = strcspn(host, ":");
    if (len == 0) return false;
    if (strspn(host, "0123456789.") == len) return true; // IPv4 literal
    if (len > 0 && host[len - 1] == '.') len--;           // "name.local."
    size_t hl = strlen(hostname);
    if (hl == 0 || len < hl || strncasecmp(host, hostname, hl) != 0) return false;
    if (len == hl) return true;
    return len == hl + 6 && strncasecmp(host + hl, ".local", 6) == 0;
}
