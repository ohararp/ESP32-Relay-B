// Metering: turns the BL0937B readings into power, energy (lifetime and today),
// cost, the overload cutoff and the two alarms (contact stuck, no load), once
// per second.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool     time_valid;        // wall clock has been set by NTP
    uint32_t epoch;             // Unix time of this reading (0 if !time_valid)
    float    power_w;
    float    voltage_v;
    float    current_a;
    float    pf;                // power factor 0..1, from a current and a voltage of the same cycle
    float    freq_hz;           // mains frequency, 0 without mains
    double   energy_kwh;        // lifetime
    double   energy_today_kwh;  // since local midnight
    double   cost_today;        // energy_today_kwh x price
    uint32_t on_s_today;        // seconds the relay was on today
    bool     relay_on;
    bool     mains;             // zero crossings present
    bool     load_seen;         // relay on and the load draws power: the contact has closed
    bool     alarm_stuck;       // relay off and the load still draws: contact stuck
    bool     alarm_no_load;     // "expect a load" is set and nothing is drawn
    bool     warn_zero_cross;   // mains voltage is there but the zero-cross detector has not locked
} meter_reading_t;

// Load the energy checkpoint. Call after eeprom_at24_init().
esp_err_t meter_init(void);
void      meter_start(void);
void      meter_get(meter_reading_t *out);

// Set the lifetime energy counter to zero (also clears today's figures).
void      meter_reset_energy(void);

// Test hook (CONFIG_OUTLET_TEST_HOOKS only): stop the meter task for good.
void      meter_test_stall(void);

#ifdef __cplusplus
}
#endif
