// On-board SK6805 RGB LED (WS2812 timing): single-pixel status indicator.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

esp_err_t rgb_init(int gpio);
bool      rgb_ready(void);
void      rgb_set(uint8_t r, uint8_t g, uint8_t b); // 0..255 per channel
void      rgb_off(void);

#ifdef __cplusplus
}
#endif
