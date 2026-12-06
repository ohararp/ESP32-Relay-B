// In-RAM ring of recent meter samples (PSRAM): the source of the web charts.
// Volatile; reloaded from the SD card logs after the first time sync.
#pragma once

#include "esp_err.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define METER_REC_RELAY_ON 0x01

// One stored sample, 16 bytes.
typedef struct __attribute__((packed)) {
    uint32_t epoch;      // Unix seconds, UTC
    uint16_t power_dw;   // active power, 0.1 W (max 6553.5 W)
    uint16_t volt_dv;    // voltage, 0.1 V
    uint16_t curr_ma;    // current, mA (max 65.5 A)
    uint8_t  flags;      // METER_REC_*
    uint8_t  pf_pct;     // power factor, percent
    uint32_t energy_wh;  // lifetime energy, Wh
} meter_rec_t;

_Static_assert(sizeof(meter_rec_t) == 16, "meter_rec_t must stay 16 bytes");

typedef void (*live_rec_cb)(void *ctx, const meter_rec_t *rec);

// Build a record from engineering units (values are clamped to the field ranges).
meter_rec_t meter_rec_make(uint32_t epoch, float power_w, float voltage_v, float current_a,
                           float pf, double energy_kwh, int relay_on);

esp_err_t live_buf_init(size_t bytes);
void      live_buf_push(const meter_rec_t *rec);
size_t    live_buf_count(void);
size_t    live_buf_capacity(void);
uint32_t  live_buf_oldest_epoch(void);

// Calls cb for every sample with start <= epoch < end, oldest first.
void      live_buf_query(uint32_t start, uint32_t end, live_rec_cb cb, void *ctx);

#ifdef __cplusplus
}
#endif
