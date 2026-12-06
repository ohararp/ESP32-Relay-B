// AT24CS32 EEPROM (4 KB, 32-byte pages) on the shared I2C bus.
// Holds the energy checkpoint; the rest of the memory is free.
#pragma once

#include "energy_ckpt.h"
#include "esp_err.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define EEPROM_AT24_ADDR     0x50
#define EEPROM_AT24_SN_ADDR  0x58   // serial-number space of the AT24CS32
#define EEPROM_ENERGY_BASE   0x100  // 16 slots x 32 bytes: 0x100 .. 0x2FF

esp_err_t eeprom_at24_init(void);
bool      eeprom_at24_present(void);

esp_err_t eeprom_at24_read(uint16_t addr, void *buf, size_t len);
esp_err_t eeprom_at24_write(uint16_t addr, const void *buf, size_t len);

// 128-bit factory serial number.
esp_err_t eeprom_at24_serial(uint8_t out[16]);

// Newest valid energy checkpoint. Returns false if there is none (new or
// absent EEPROM); *out is then zeroed.
bool eeprom_energy_load(energy_ckpt_t *out);

// Write a checkpoint to the next slot. seq and crc are filled in here.
esp_err_t eeprom_energy_save(const energy_ckpt_t *in);

#ifdef __cplusplus
}
#endif
