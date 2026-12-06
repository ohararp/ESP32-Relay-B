// Wall-clock time, with the time zone from settings. Three sources:
//
//   RTC      the optional DS3231 (U4), read at start-up if it is fitted and
//            holds a trustworthy time; every NTP sync is written back to it.
//   NTP      whenever the outlet has internet access.
//   browser  a web browser that opens the page hands over its own time when
//            the outlet has none (works in setup mode, without internet).
//
// Without any of them the time is "not set": nothing that needs a timestamp
// (logs, schedules) runs, everything else does. The time is never guessed.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    CLOCK_NONE = 0, // not set
    CLOCK_RTC,
    CLOCK_NTP,
    CLOCK_BROWSER,
} clock_source_t;

// Apply the time zone from settings. Call at boot; it is re-applied
// automatically when the network settings change.
void sntp_time_setup_tz(void);

// Set the system clock from the RTC if one is fitted and its time is good.
// Call after ds3231_init() and before anything that needs the time.
void sntp_time_bootstrap_from_rtc(void);

// Start the NTP client (server from settings). Safe to call before Wi-Fi is up.
void sntp_time_start(void);

// Set the clock by hand (Unix seconds, UTC), e.g. from a browser; also writes
// the RTC. Without `force` it is refused (ESP_ERR_INVALID_STATE) when the
// clock is already set.
esp_err_t sntp_time_set_manual(uint32_t epoch, bool force);

// True once the clock has been set from any source since power-up.
bool sntp_time_valid(void);

clock_source_t sntp_time_source(void);
const char    *sntp_time_source_str(void); // "not set", "RTC", "NTP", "browser"

// Unix time of the last successful NTP sync (0 = never).
uint32_t sntp_time_last_sync(void);

#ifdef __cplusplus
}
#endif
