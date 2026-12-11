// Mains zero-crossing tracker: pure logic, no hardware access, so it can be
// unit-tested on the host (test/host) and inlined into the GPIO ISR.
//
// The detector output is high for about 1.5 ms centred on every zero crossing
// (twice per mains cycle). The crossing is taken as the middle of the pulse.
// Integer-only and division-free: it runs inside an interrupt handler.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define ZC_PULSE_MIN_US     300    // shorter pulses are glitches
#define ZC_PULSE_MAX_US     6000   // longer pulses are not a crossing. A weak optocoupler widens the
                                   // pulse (design value 1.5 ms); the middle is still the crossing.
#define ZC_HALF_MIN_US      7000   // 71 Hz
#define ZC_HALF_MAX_US      11500  // 43 Hz
#define ZC_LOCK_COUNT       8      // consecutive good half-cycles before the period is trusted
#define ZC_LOST_US          50000  // no crossing for this long: mains is absent

typedef struct {
    int64_t  t_rise;      // start of the current pulse (0 = none)
    int64_t  last_cross;  // time of the last accepted crossing (0 = none)
    uint32_t half_us;     // running average of the half-cycle time, 0 = unknown
    uint32_t good;        // consecutive good half-cycles
    uint32_t count;       // accepted crossings since start
    uint32_t width_us;    // width of the last accepted pulse
    uint32_t refused;     // pulses refused for their width since start
    uint32_t refused_width_us; // width of the last refused pulse
} zc_track_t;

#define ZC_INLINE static inline __attribute__((always_inline))

ZC_INLINE void zc_track_init(zc_track_t *z)
{
    z->t_rise = 0;
    z->last_cross = 0;
    z->half_us = 0;
    z->good = 0;
    z->count = 0;
    z->width_us = 0;
    z->refused = 0;
    z->refused_width_us = 0;
}

// Feed every edge of the detector output. level = pin level after the edge.
ZC_INLINE void zc_track_edge(zc_track_t *z, bool level, int64_t t_us)
{
    if (level) {
        z->t_rise = t_us;
        return;
    }
    if (z->t_rise == 0) return;
    int64_t width = t_us - z->t_rise;
    int64_t t_rise = z->t_rise;
    z->t_rise = 0;
    if (width < ZC_PULSE_MIN_US || width > ZC_PULSE_MAX_US) {
        z->refused++;
        z->refused_width_us = width > 0xFFFFFFFFLL ? 0xFFFFFFFFu : (uint32_t)width;
        return;
    }
    z->width_us = (uint32_t)width;

    int64_t cross = t_rise + (width >> 1);
    if (z->last_cross != 0) {
        int64_t dt = cross - z->last_cross;
        if (dt < ZC_HALF_MIN_US) return; // extra pulse inside a half-cycle: ignore it
        if (dt > ZC_HALF_MAX_US) {
            // A gap (missed crossings or mains returned): start over.
            z->good = 0;
            z->half_us = 0;
        } else {
            uint32_t d = (uint32_t)dt;
            z->half_us = z->half_us ? ((z->half_us * 7u + d + 4u) >> 3) : d;
            z->good++;
        }
    }
    z->last_cross = cross;
    z->count++;
}

// True when crossings are arriving and the period is trusted.
ZC_INLINE bool zc_track_locked(const zc_track_t *z, int64_t now_us)
{
    return z->good >= ZC_LOCK_COUNT && z->half_us != 0 &&
           (now_us - z->last_cross) < ZC_LOST_US;
}

// Predicted time of the first crossing at or after `after_us`.
// Returns -1 when the tracker is not locked. (Not for interrupt context.)
ZC_INLINE int64_t zc_track_next(const zc_track_t *z, int64_t now_us, int64_t after_us)
{
    if (!zc_track_locked(z, now_us)) return -1;
    if (after_us <= z->last_cross) return z->last_cross;
    int64_t n = (after_us - z->last_cross + z->half_us - 1) / z->half_us;
    return z->last_cross + n * (int64_t)z->half_us;
}

// Mains frequency in millihertz, 0 when not locked.
ZC_INLINE uint32_t zc_track_freq_mhz(const zc_track_t *z, int64_t now_us)
{
    if (!zc_track_locked(z, now_us)) return 0;
    return (uint32_t)(500000000ull / z->half_us); // 1e6 / (2 * half) Hz, in mHz
}
