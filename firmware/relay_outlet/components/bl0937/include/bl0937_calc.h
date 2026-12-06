// BL0937B pulse maths: pure logic, host-testable, usable from an ISR.
//
// Board values (firmware/README.md): 1 mOhm shunt in Neutral, voltage divider
// 5 x 470k / 1k = 2351:1, BL0937B reference 1.1 V (the older BL0937 has 1.218 V).
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define BL0937_VREF        1.1
#define BL0937_SHUNT_OHM   0.001
#define BL0937_DIVIDER     2351.0

// Datasheet: F_CF = 1721506 * V(V) * V(I) / Vref^2, F_CF1(V) = 15397 * V(V) / Vref,
// F_CF1(I) = 94638 * V(I) / Vref, with V(V) = Vmains / divider, V(I) = I * shunt.
#define BL0937_HZ_PER_W  (1721506.0 * BL0937_SHUNT_OHM / BL0937_DIVIDER / (BL0937_VREF * BL0937_VREF)) // 0.605
#define BL0937_HZ_PER_V  (15397.0 / BL0937_DIVIDER / BL0937_VREF)                                      // 5.95
#define BL0937_HZ_PER_A  (94638.0 * BL0937_SHUNT_OHM / BL0937_VREF)                                    // 86.0
#define BL0937_J_PER_PULSE     (1.0 / BL0937_HZ_PER_W)             // 1.652 J per CF pulse
#define BL0937_MWH_PER_PULSE   (BL0937_J_PER_PULSE / 3.6)          // 0.459 mWh per CF pulse

// ---- Edge window, filled by the ISR ---------------------------------------
typedef struct {
    uint32_t edges;    // rising edges in this window
    int64_t  t_first;  // time of the first edge
    int64_t  t_last;   // time of the last edge
} pulse_win_t;

static inline __attribute__((always_inline)) void pulse_win_edge(pulse_win_t *w, int64_t t_us)
{
    if (w->edges == 0) w->t_first = t_us;
    w->t_last = t_us;
    w->edges++;
}

// ---- Frequency from successive windows ------------------------------------
// Period measurement across windows: the frequency is the number of edges in
// a window divided by the time from the last edge of the previous window to
// the last edge of this one. This stays accurate at a fraction of a hertz
// (1 W is 0.6 Hz) as well as at kilohertz.
typedef struct {
    bool    have_ref;
    int64_t t_ref;  // last edge seen so far
    float   hz;
} pulse_freq_t;

static inline void pulse_freq_reset(pulse_freq_t *f)
{
    f->have_ref = false;
    f->t_ref = 0;
    f->hz = 0.0f;
}

// Feed one window. `timeout_us` without an edge means the signal has stopped (0 Hz).
static inline float pulse_freq_update(pulse_freq_t *f, const pulse_win_t *w,
                                      int64_t now_us, int64_t timeout_us)
{
    if (w->edges > 0) {
        if (f->have_ref && w->t_last > f->t_ref) {
            f->hz = (float)(w->edges * 1e6 / (double)(w->t_last - f->t_ref));
        } else if (w->edges >= 2 && w->t_last > w->t_first) {
            f->hz = (float)((w->edges - 1) * 1e6 / (double)(w->t_last - w->t_first));
        }
        f->t_ref = w->t_last;
        f->have_ref = true;
    } else if (f->have_ref) {
        int64_t gap = now_us - f->t_ref;
        if (gap >= timeout_us) {
            f->hz = 0.0f;
            f->have_ref = false;
        } else if (f->hz > 0.0f && gap > 0 && 1e6f / (float)gap < f->hz) {
            // No edge for longer than one period: the frequency has dropped at least this far.
            f->hz = 1e6f / (float)gap;
        }
    }
    return f->hz;
}

static inline float bl0937_watts(float cf_hz)  { return (float)(cf_hz / BL0937_HZ_PER_W); }
static inline float bl0937_volts(float cf1_hz) { return (float)(cf1_hz / BL0937_HZ_PER_V); }
static inline float bl0937_amps(float cf1_hz)  { return (float)(cf1_hz / BL0937_HZ_PER_A); }
