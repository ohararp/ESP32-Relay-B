// Metering: turns the BL0937B readings into power, energy (lifetime and today),
// cost and the overload cutoff, once per second.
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
    float    pf;                // power factor 0..1 (approximate: V and I are sampled in turn)
    float    freq_hz;           // mains frequency, 0 without mains
    double   energy_kwh;        // lifetime
    double   energy_today_kwh;  // since local midnight
    double   cost_today;        // energy_today_kwh x price
    uint32_t on_s_today;        // seconds the relay was on today
    bool     relay_on;
    bool     mains;             // zero crossings present
} meter_reading_t;

// Load the energy checkpoint. Call after eeprom_at24_init().
esp_err_t meter_init(void);
void      meter_start(void);
void      meter_get(meter_reading_t *out);

// Set the lifetime energy counter to zero (also clears today's figures).
void      meter_reset_energy(void);

#ifdef __cplusplus
}
#endif
