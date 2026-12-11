// The access code: pure logic, host-testable (test/host/test_access_logic.c).
//
// The web page has no login. A few changes ask for more than being on the
// network: a firmware upload, a settings restore, a change of the Wi-Fi or
// MQTT settings. For those the display shows a 6-digit code (hold B on the
// Network page), good for 5 minutes, so whoever makes the change has been at
// the device. Five wrong tries cancel the code.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#define ACCESS_CODE_DIGITS 6
#define ACCESS_CODE_US     (5 * 60 * 1000000LL)
#define ACCESS_TRIES_MAX   5

typedef struct {
    char    code[ACCESS_CODE_DIGITS + 1];
    int64_t until_us; // 0 = no code
    uint8_t wrong;    // wrong tries against this code
} access_t;

// Six decimal digits from a random number, leading zeros kept.
static inline void access_new(access_t *a, uint32_t random, int64_t now_us)
{
    uint32_t v = random % 1000000u;
    for (int i = ACCESS_CODE_DIGITS - 1; i >= 0; i--) {
        a->code[i] = (char)('0' + v % 10);
        v /= 10;
    }
    a->code[ACCESS_CODE_DIGITS] = 0;
    a->until_us = now_us + ACCESS_CODE_US;
    a->wrong = 0;
}

// Seconds the code is still good for, 0 = none.
static inline uint32_t access_left_s(const access_t *a, int64_t now_us)
{
    if (a->until_us == 0 || now_us >= a->until_us) return 0;
    return (uint32_t)((a->until_us - now_us + 999999) / 1000000);
}

// True if `given` is the code and it is still good. Spaces around it are
// ignored (typed by hand). The comparison takes the same time for every code.
static inline bool access_check(access_t *a, const char *given, int64_t now_us)
{
    if (!access_left_s(a, now_us) || !given) return false;
    while (*given == ' ') given++;
    size_t len = strlen(given);
    while (len && given[len - 1] == ' ') len--;
    unsigned diff = len != ACCESS_CODE_DIGITS;
    for (size_t i = 0; i < ACCESS_CODE_DIGITS; i++) {
        char g = i < len ? given[i] : 0;
        diff |= (unsigned)(g ^ a->code[i]);
    }
    if (diff == 0) return true;
    if (++a->wrong >= ACCESS_TRIES_MAX) a->until_us = 0; // guessed at: the code is void
    return false;
}
