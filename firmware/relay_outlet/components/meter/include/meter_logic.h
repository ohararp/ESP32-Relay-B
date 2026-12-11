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

// ---- Current used by the overload cutoff -------------------------------------
// CF1 is shared: the current is not measured while the voltage is. Active
// power is measured all the time, and the real current cannot be less than
// power / voltage, so that is a floor for it. The floor needs a voltage that
// is not too old.
#define METER_VOLT_MAX_AGE_S  60.0f
#define METER_VOLT_MIN_V      50.0f

static inline float overload_current(float current_a, float power_w, float voltage_v, float voltage_age_s)
{
    if (voltage_v < METER_VOLT_MIN_V || voltage_age_s > METER_VOLT_MAX_AGE_S || power_w <= 0.0f) {
        return current_a;
    }
    float floor_a = power_w / voltage_v;
    return floor_a > current_a ? floor_a : current_a;
}

// ---- Contact stuck -----------------------------------------------------------
// The relay is told to be open and the load still draws power: the contact
// has welded. An alarm, not a trip: there is nothing left to open. It clears
// by itself once the power has read zero with the relay open.
#define STUCK_POWER_W   5.0f   // well clear of what the snubber leaks (almost no active power)
#define STUCK_ZERO_W    1.0f
#define STUCK_S         5

typedef struct {
    uint32_t above_s, zero_s;
    bool     active;
} stuck_t;

// Call once a second. `open` = the relay drive is off. Returns the alarm state.
static inline bool stuck_step(stuck_t *s, bool open, float power_w)
{
    if (!open) { // drawing power is what "on" is for; an alarm already raised stays
        s->above_s = s->zero_s = 0;
        return s->active;
    }
    if (power_w >= STUCK_POWER_W) {
        s->zero_s = 0;
        if (++s->above_s >= STUCK_S) s->active = true;
    } else if (power_w < STUCK_ZERO_W) {
        s->above_s = 0;
        if (++s->zero_s >= STUCK_S) s->active = false;
    } else {
        s->above_s = s->zero_s = 0;
    }
    return s->active;
}

// ---- Load seen, and "expect a load" ------------------------------------------
// With the relay on, power at or above LOAD_SEEN_W shows that the contact has
// closed and the load draws. Nothing drawn proves nothing: the load may be
// off. For a load that always draws when on (expect_w > 0), power below
// expect_w for expect_s seconds raises "No load": the relay did not close, or
// the load has failed or is unplugged. Not judged without mains.
#define LOAD_SEEN_W  2.0f

static inline bool load_seen(bool relay_on, float power_w)
{
    return relay_on && power_w >= LOAD_SEEN_W;
}

typedef struct {
    uint32_t below_s;
    bool     active;
} noload_t;

// Call once a second. Returns the alarm state.
static inline bool noload_step(noload_t *n, bool relay_on, bool mains, float power_w,
                               uint32_t expect_w, uint32_t expect_s)
{
    if (!expect_w || !relay_on || !mains || power_w >= (float)expect_w) {
        n->below_s = 0;
        n->active = false;
        return false;
    }
    if (++n->below_s >= expect_s) n->active = true;
    return n->active;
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
