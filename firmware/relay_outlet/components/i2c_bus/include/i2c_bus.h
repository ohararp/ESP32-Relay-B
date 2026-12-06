// Shared I2C master bus.
//
// The board has ONE I2C bus (SDA=GPIO8, SCL=GPIO9, on-board 4.7k pull-ups)
// shared by the OLED, the AT24CS32 EEPROM and the Qwiic ports. The i2c_master
// driver is thread-safe per transaction, but logical operations (e.g. EEPROM
// page-write -> ACK-poll) span several transactions and must not interleave.
// This module owns the bus handle plus a mutex; every driver brackets its
// logical op with i2c_bus_lock()/i2c_bus_unlock().
#pragma once

#include "driver/i2c_master.h"
#include "esp_err.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Initialise the shared bus. Safe to call once from app_main.
esp_err_t i2c_bus_init(int sda_gpio, int scl_gpio);

// Add a device on the shared bus. `scl_hz` is the per-device clock (Hz).
esp_err_t i2c_bus_add_device(uint16_t addr7, uint32_t scl_hz,
                             i2c_master_dev_handle_t *out_dev);

// Raw bus handle (for probing/scanning).
i2c_master_bus_handle_t i2c_bus_get(void);

// Probe for an ACK at a 7-bit address. ESP_OK if a device answers.
esp_err_t i2c_bus_probe(uint16_t addr7);

// Bracket every multi-transaction logical operation with these.
void i2c_bus_lock(void);
void i2c_bus_unlock(void);

#ifdef __cplusplus
}
#endif
