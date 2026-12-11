// The settings file on the SD card (/logs/settings.json): pure text handling,
// host-testable (test/host/test_settings_json.c).
//
// It holds the outlet settings, the calibration and the schedule; never the
// Wi-Fi or MQTT settings, so no password leaves the flash. The same text is
// offered as a download and taken as an upload by the web page, which is how
// settings are copied to a second outlet. Values are clamped by the settings
// setters afterwards, so a hand-edited file cannot store nonsense.
#pragma once

#include "settings.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SETTINGS_JSON_FORMAT "relay_outlet_settings"
#define SETTINGS_JSON_MAX    1536 // room for the whole file

// Write the file's text. Returns its length, or 0 if it does not fit.
static inline size_t settings_json_write(char *buf, size_t len, const settings_outlet_t *o,
                                         const settings_cal_t *c, const settings_sched_t *s)
{
    int n = snprintf(buf, len,
        "{\n\"format\":\"%s\",\"version\":1,\n"
        "\"power_on\":%u,\"zc_enable\":%u,\"zc_lead_on_us\":%lu,\"zc_lead_off_us\":%lu,\n"
        "\"overload_a\":%.1f,\"overload_s\":%u,\"price\":%.4f,\"log_period_min\":%u,\n"
        "\"restart_delay_s\":%u,\"min_off_s\":%u,\"expect_w\":%u,\"expect_s\":%u,\n"
        "\"v_gain\":%.5f,\"i_gain\":%.5f,\"p_gain\":%.5f",
        SETTINGS_JSON_FORMAT, o->power_on, o->zc_enable, (unsigned long)o->zc_lead_on_us,
        (unsigned long)o->zc_lead_off_us, (double)o->overload_a, o->overload_s,
        (double)o->price_per_kwh, o->log_period_min, o->restart_delay_s, o->min_off_s,
        o->expect_w, o->expect_s, (double)c->v_gain, (double)c->i_gain, (double)c->p_gain);
    if (n < 0 || (size_t)n >= len) return 0;
    size_t at = (size_t)n;
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        const sched_entry_t *e = &s->e[i];
        // enabled, days (bit 0 = Sunday), hour, minute, action (1 = on)
        n = snprintf(buf + at, len - at, ",\n\"sched%d\":\"%u,%u,%u,%u,%u\"", i, e->enabled, e->days,
                     e->hour, e->minute, e->action);
        if (n < 0 || (size_t)n >= len - at) return 0;
        at += (size_t)n;
    }
    n = snprintf(buf + at, len - at, "\n}\n");
    if (n < 0 || (size_t)n >= len - at) return 0;
    return at + (size_t)n;
}

// Start of the value of "key" in a flat JSON object, or NULL.
static inline const char *settings_json_find(const char *json, const char *key)
{
    char pat[40];
    int n = snprintf(pat, sizeof(pat), "\"%s\"", key);
    if (n < 0 || n >= (int)sizeof(pat)) return NULL;
    for (const char *p = json; (p = strstr(p, pat)) != NULL; p += n) {
        const char *q = p + n;
        while (*q == ' ' || *q == '\t' || *q == '\r' || *q == '\n') q++;
        if (*q != ':') continue; // the name appeared inside a value
        q++;
        while (*q == ' ' || *q == '\t' || *q == '\r' || *q == '\n') q++;
        return q;
    }
    return NULL;
}

static inline bool settings_json_num(const char *json, const char *key, double *out)
{
    const char *v = settings_json_find(json, key);
    if (!v) return false;
    char *end;
    double d = strtod(v, &end);
    if (end == v) return false;
    *out = d;
    return true;
}

// Read the file's text into the three groups. A value that is absent leaves
// what the caller passed in. False if the text is not a settings file of this
// firmware (then nothing is changed).
static inline bool settings_json_read(const char *json, settings_outlet_t *o, settings_cal_t *c,
                                      settings_sched_t *s)
{
    const char *fmt = settings_json_find(json, "format");
    if (!fmt || strncmp(fmt, "\"" SETTINGS_JSON_FORMAT "\"", strlen(SETTINGS_JSON_FORMAT) + 2) != 0) {
        return false;
    }
    double d;
#define NUM(key, field, type) if (settings_json_num(json, key, &d) && d >= 0) field = (type)d
    NUM("power_on", o->power_on, uint8_t);
    NUM("zc_enable", o->zc_enable, uint8_t);
    NUM("zc_lead_on_us", o->zc_lead_on_us, uint32_t);
    NUM("zc_lead_off_us", o->zc_lead_off_us, uint32_t);
    NUM("overload_a", o->overload_a, float);
    NUM("overload_s", o->overload_s, uint16_t);
    NUM("price", o->price_per_kwh, float);
    NUM("log_period_min", o->log_period_min, uint16_t);
    NUM("restart_delay_s", o->restart_delay_s, uint16_t);
    NUM("min_off_s", o->min_off_s, uint16_t);
    NUM("expect_w", o->expect_w, uint16_t);
    NUM("expect_s", o->expect_s, uint16_t);
    NUM("v_gain", c->v_gain, float);
    NUM("i_gain", c->i_gain, float);
    NUM("p_gain", c->p_gain, float);
#undef NUM
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        char key[12];
        snprintf(key, sizeof(key), "sched%d", i);
        const char *v = settings_json_find(json, key);
        unsigned en, days, hour, minute, action;
        if (v && sscanf(v, "\"%u,%u,%u,%u,%u\"", &en, &days, &hour, &minute, &action) == 5) {
            s->e[i] = (sched_entry_t){ .enabled = (uint8_t)(en != 0), .days = (uint8_t)(days & 0x7F),
                                       .hour = (uint8_t)(hour > 23 ? 23 : hour),
                                       .minute = (uint8_t)(minute > 59 ? 59 : minute),
                                       .action = (uint8_t)(action != 0) };
        }
    }
    return true;
}
