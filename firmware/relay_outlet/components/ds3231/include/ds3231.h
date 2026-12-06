// Maxim DS3231M I2C real-time clock (address 0x68): minimal driver.
//
// U4 is an optional part on the ESP32-Relay-B board: it is detected at
// start-up. The RTC holds UTC and is battery-backed (coin cell), so the time
// survives a power cut; NTP corrects it. The OSF (oscillator-stop) flag tells
// whether the held time can be trusted.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <time.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DS3231_I2C_ADDR 0x68

// Probe for the chip. ESP_ERR_NOT_FOUND if it is not fitted.
esp_err_t ds3231_init(void);
bool      ds3231_present(void);

// Read/write the RTC as a Unix epoch (seconds, UTC).
esp_err_t ds3231_get_epoch(time_t *out_epoch);
esp_err_t ds3231_set_epoch(time_t epoch);

// True if the oscillator stopped since time was last set (i.e. the held time is
// NOT trustworthy — e.g. dead/removed coin cell on a cold start).
esp_err_t ds3231_time_invalid(bool *invalid);

// On-die temperature sensor (0.25 C resolution). Handy sanity signal.
esp_err_t ds3231_temperature(float *temp_c);

#ifdef __cplusplus
}
#endif
