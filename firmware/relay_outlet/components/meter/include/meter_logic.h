// Meter decisions that are pure logic (host-testable).
#pragma once

#include <stdbool.h>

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
