// BL0937B energy meter: CF (active power) and CF1 (current / voltage, selected
// by SEL) pulse outputs through optocouplers. Requires the GPIO ISR service.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    float    power_w;        // calibrated; measured all the time
    float    voltage_v;      // measured 1 s in every 30 s
    float    current_a;      // measured the rest of the time
    uint32_t voltage_age_ms; // since the voltage was last measured (UINT32_MAX = never)
    bool     current_fresh;  // the current is being measured now (not during the voltage turn)
    bool     overcurrent;    // the chip's over-current signal is present
    uint64_t cf_pulses;      // CF pulses since boot (raw, uncalibrated energy)
    float    p_gain;         // power calibration gain in force
} bl0937_reading_t;

// sel_gpio is driven through an inverting optocoupler on this board:
// GPIO high = SEL low = current on CF1.
esp_err_t bl0937_init(int cf_gpio, int cf1_gpio, int sel_gpio);
void      bl0937_start(void);
void      bl0937_get(bl0937_reading_t *out);

// Called from the pulse task: `alive` every time a reading is published
// (meter supervision), `overcurrent` once when the chip's over-current signal
// has been present for 20 ms. Set before bl0937_start().
void      bl0937_set_hooks(void (*alive)(void), void (*overcurrent)(void));

// Test hook (CONFIG_OUTLET_TEST_HOOKS only): stop the pulse task for good.
void      bl0937_test_stall(void);

#ifdef __cplusplus
}
#endif
