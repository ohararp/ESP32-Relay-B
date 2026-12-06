// Wall-clock time from NTP, with the time zone from settings.
//
// The board has no battery-backed clock fitted (U4 is not populated), so the
// time is invalid from power-up until the first NTP sync. Nothing that needs a
// timestamp (logs, schedules) runs before sntp_time_valid() is true.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Apply the time zone from settings. Call at boot; it is re-applied
// automatically when the network settings change.
void sntp_time_setup_tz(void);

// Start the NTP client (server from settings). Safe to call before Wi-Fi is up.
void sntp_time_start(void);

// True once the clock has been set by NTP since power-up.
bool sntp_time_valid(void);

// Unix time of the last successful sync (0 = never).
uint32_t sntp_time_last_sync(void);

#ifdef __cplusplus
}
#endif
