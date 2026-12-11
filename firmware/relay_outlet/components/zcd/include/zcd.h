// Mains zero-crossing detector on one GPIO (LTV-814 across L-N).
// Requires the GPIO ISR service to be installed (done in app_main).
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

esp_err_t zcd_init(int gpio);

// True while crossings arrive at a plausible, stable rate.
bool zcd_mains_present(void);

// Mains frequency in Hz, 0 when mains is absent.
float zcd_freq_hz(void);

// Predicted time (esp_timer microseconds) of the first zero crossing at or
// after `after_us`; -1 when mains is absent.
int64_t zcd_next_crossing(int64_t after_us);

// Crossings seen since start.
uint32_t zcd_count(void);

// Time since the last accepted crossing, in microseconds; INT64_MAX if there
// has been none. Unlike zcd_mains_present() this does not drop out for one
// missed pulse: use it to decide that the mains has really gone.
int64_t zcd_crossing_age_us(void);

// Diagnostics of the detector pulse: the tracker refuses pulses outside 0.3 to
// 6 ms, and a board whose pulses are all refused never locks.
typedef struct {
    bool     locked;
    uint32_t count;            // accepted crossings since start
    uint32_t width_us;         // last accepted pulse
    uint32_t refused;          // pulses refused for their width since start
    uint32_t refused_width_us; // last refused pulse
} zcd_stats_t;
void zcd_get_stats(zcd_stats_t *out);

#ifdef __cplusplus
}
#endif
