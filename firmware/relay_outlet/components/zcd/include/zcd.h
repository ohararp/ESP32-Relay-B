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

#ifdef __cplusplus
}
#endif
