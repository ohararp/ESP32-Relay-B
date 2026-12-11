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

// ---- Over-current signal ----------------------------------------------------
// Above about 36 A (1 mOhm shunt) the BL0937B stops its normal pulses and puts
// out a steady 7.8 kHz square wave. Normal pulses stay below about 1.8 kHz
// (20 A, or 277 V), so several edges in a row less than 200 us apart (above
// 5 kHz) can only be that signal. Which pin carries it is not confirmed from
// the datasheet; the detector is run on both CF and CF1.
#define BL0937_OC_PERIOD_US  200  // edges closer than this are faster than 5 kHz
#define BL0937_OC_EDGES      8    // this many in a row: about 1 ms at 7.8 kHz
#define BL0937_OC_IDLE_US    2000 // no edge for this long: the signal has stopped

typedef struct {
    int64_t t_last;  // time of the last edge
    uint8_t run;     // fast edges in a row
    bool    active;  // the over-current signal is present
} oc_detect_t;

static inline void oc_detect_reset(oc_detect_t *d)
{
    d->t_last = 0;
    d->run = 0;
    d->active = false;
}

// Feed every rising edge. True while the signal is present: such an edge is
// not a pulse of energy and must not be counted.
static inline __attribute__((always_inline)) bool oc_detect_edge(oc_detect_t *d, int64_t t_us)
{
    int64_t dt = t_us - d->t_last;
    d->t_last = t_us;
    if (dt > 0 && dt < BL0937_OC_PERIOD_US) {
        if (d->run < 255) d->run++;
        if (d->run >= BL0937_OC_EDGES) d->active = true;
    } else {
        d->run = 0;
        d->active = false;
    }
    return d->active;
}

// Call from the task: with no edges at all the detector would stay active.
static inline void oc_detect_idle(oc_detect_t *d, int64_t now_us)
{
    if (d->active && now_us - d->t_last > BL0937_OC_IDLE_US) {
        d->run = 0;
        d->active = false;
    }
}

static inline float bl0937_watts(float cf_hz)  { return (float)(cf_hz / BL0937_HZ_PER_W); }
static inline float bl0937_volts(float cf1_hz) { return (float)(cf1_hz / BL0937_HZ_PER_V); }
static inline float bl0937_amps(float cf1_hz)  { return (float)(cf1_hz / BL0937_HZ_PER_A); }
