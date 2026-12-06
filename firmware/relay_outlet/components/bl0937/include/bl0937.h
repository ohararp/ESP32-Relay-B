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
    float    power_w;     // calibrated
    float    voltage_v;
    float    current_a;
    uint64_t cf_pulses;   // CF pulses since boot (raw, uncalibrated energy)
    float    p_gain;      // power calibration gain in force
} bl0937_reading_t;

// sel_gpio is driven through an inverting optocoupler on this board:
// GPIO high = SEL low = current on CF1.
esp_err_t bl0937_init(int cf_gpio, int cf1_gpio, int sel_gpio);
void      bl0937_start(void);
void      bl0937_get(bl0937_reading_t *out);

#ifdef __cplusplus
}
#endif
