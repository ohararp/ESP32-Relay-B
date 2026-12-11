// Everything the user can change, stored in NVS as versioned blobs (one per
// group). A blob with a different version or size is replaced by defaults.
// Getters copy the current values; setters clamp, save and notify listeners.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// ---- Network -------------------------------------------------------------
typedef struct {
    char ssid[33];       // empty = not set up: the device starts its setup access point
    char password[65];
    char hostname[33];   // network + mDNS name, also the MQTT device id
    char tz[48];         // POSIX TZ string
    char ntp[64];        // NTP server
    char mqtt_uri[96];   // e.g. mqtt://192.168.1.10:1883 ; empty = MQTT off
    char mqtt_user[33];
    char mqtt_pass[65];
} settings_net_t;

// ---- Outlet behaviour ----------------------------------------------------
typedef enum {
    POWER_ON_OFF = 0,     // relay off after power returns
    POWER_ON_ON = 1,      // relay on after power returns
    POWER_ON_RESTORE = 2, // relay returns to its state before the power cut
} power_on_t;

typedef struct {
    uint8_t  power_on;        // power_on_t
    uint8_t  zc_enable;       // 1 = time relay switching to the mains zero crossing
    uint16_t overload_s;      // seconds above the limit before the relay opens (1..600)
    uint32_t zc_lead_on_us;   // relay operate time: drive this long before the crossing
    uint32_t zc_lead_off_us;  // relay release time
    float    overload_a;      // current limit in amps; 0 = overload cutoff disabled
    float    price_per_kwh;   // energy price, in the user's currency
    uint16_t log_period_min;  // SD card: minutes between writes of the log (1..60)
    uint16_t restart_delay_s; // wait before the power-up rule acts after a power cut (0..600)
    uint16_t min_off_s;       // after the relay opens it stays open at least this long (0 = 1 s, ..600)
    uint16_t expect_w;        // "expect a load": minimum power while on; 0 = off, 5..2000 W
    uint16_t expect_s;        // ... below it for this long raises the "No load" alarm (5..600)
    uint16_t reserved;        // 0
} settings_outlet_t;

#define SETTINGS_LOG_PERIOD_DEFAULT    10
#define SETTINGS_RESTART_DELAY_DEFAULT 5
#define SETTINGS_EXPECT_S_DEFAULT      10
#define SETTINGS_OVERLOAD_MAX_A        20.0f // the outlet is for a 20 A branch circuit

// ---- Meter calibration ---------------------------------------------------
typedef struct {
    float v_gain; // multiplies the computed voltage (1.0 = datasheet scale)
    float i_gain;
    float p_gain;
} settings_cal_t;

// ---- Schedules -----------------------------------------------------------
#define SETTINGS_SCHED_MAX 8

typedef struct {
    uint8_t enabled;
    uint8_t days;    // bit 0 = Sunday ... bit 6 = Saturday
    uint8_t hour;    // local time
    uint8_t minute;
    uint8_t action;  // 1 = switch on, 0 = switch off
} sched_entry_t;

typedef struct {
    sched_entry_t e[SETTINGS_SCHED_MAX];
} settings_sched_t;

typedef enum {
    SETTINGS_NET,
    SETTINGS_OUTLET,
    SETTINGS_CAL,
    SETTINGS_SCHED,
} settings_group_t;

typedef void (*settings_cb_t)(settings_group_t group, void *ctx);

// Load every group (defaults for anything missing). Call after nvs_flash_init().
esp_err_t settings_init(void);

// Groups that had no valid record in flash at start-up and are running on
// defaults (bit n = settings_group_t n): a new outlet, or damaged flash. They
// may be restored from the settings file on the SD card; a group with a valid
// record never is. settings_restored() clears the bits once that is done.
uint8_t settings_missing_groups(void);
void settings_restored(void);

void settings_get_net(settings_net_t *out);
void settings_get_outlet(settings_outlet_t *out);
void settings_get_cal(settings_cal_t *out);
void settings_get_sched(settings_sched_t *out);

esp_err_t settings_set_net(const settings_net_t *in);
esp_err_t settings_set_outlet(const settings_outlet_t *in);
esp_err_t settings_set_cal(const settings_cal_t *in);
esp_err_t settings_set_sched(const settings_sched_t *in);

// Called (from the setter's task) after a group has been saved. Up to 8 listeners.
void settings_on_change(settings_cb_t cb, void *ctx);

// Last commanded relay state, for POWER_ON_RESTORE, with the wall-clock time
// of that switch (0 = the clock was not set), for the schedule catch-up.
bool settings_get_relay_last(void);
uint32_t settings_get_relay_last_epoch(void);
void settings_set_relay_last(bool on, uint32_t epoch);

// The trip latch: cause (trip_cause_t in relay_logic.h, 0 = none) and the
// current at the trip. Kept in flash so no restart can clear a trip.
void settings_get_trip(uint8_t *cause, float *amps);
void settings_set_trip(uint8_t cause, float amps);

// "Contact stuck" alarm, kept so a restart does not hide it.
bool settings_get_stuck(void);
void settings_set_stuck(bool stuck);

// One-shot request to start the Wi-Fi setup access point at the next boot
// (menu item "Wi-Fi setup"). settings_take_setup_request() reads and clears it.
void settings_set_setup_request(void);
bool settings_take_setup_request(void);

#ifdef __cplusplus
}
#endif
