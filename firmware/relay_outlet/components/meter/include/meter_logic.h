// Meter decisions that are pure logic (host-testable).
#pragma once

#include <math.h>
#include <stdbool.h>
#include <stdint.h>

// ---- Overload cutoff -------------------------------------------------------
// Trips when the current stays above the limit for `trip_s` seconds without a
// break. A limit of 0 disables the cutoff.
typedef struct {
    float over_s; // seconds continuously above the limit
} overload_t;

static inline bool overload_step(overload_t *o, float current_a, float limit_a,
                                 float trip_s, float dt_s)
{
    if (limit_a <= 0.0f || current_a <= limit_a) {
        o->over_s = 0.0f;
        return false;
    }
    o->over_s += dt_s;
    if (o->over_s >= trip_s) {
        o->over_s = 0.0f;
        return true;
    }
    return false;
}

// ---- Power factor ----------------------------------------------------------
// Active / apparent power, 0 when the load is too small to tell.
static inline float power_factor(float power_w, float voltage_v, float current_a)
{
    float va = voltage_v * current_a;
    if (va < 1.0f || power_w <= 0.0f) return 0.0f;
    float pf = power_w / va;
    return pf > 1.0f ? 1.0f : pf;
}

// ---- When to write a row to the SD card ------------------------------------
// Call once a second. A row is due for the first sample, on a relay change, when
// the power has moved by 1 W or 2 % (whichever is larger) since the last row --
// but then at most every `min_s` seconds -- and at least every `heartbeat_s`.
typedef struct {
    bool     have;     // a row has been written
    float    power_w;  // power in the last row
    bool     relay;    // relay state in the last row
    uint32_t since_s;  // seconds since the last row
} log_state_t;

static inline bool log_due(log_state_t *s, float power_w, bool relay,
                           uint32_t min_s, uint32_t heartbeat_s)
{
    s->since_s++;
    float band = fmaxf(1.0f, 0.02f * s->power_w);
    bool due = !s->have || relay != s->relay || s->since_s >= heartbeat_s ||
               (s->since_s >= min_s && fabsf(power_w - s->power_w) >= band);
    if (due) {
        s->have = true;
        s->power_w = power_w;
        s->relay = relay;
        s->since_s = 0;
    }
    return due;
}
