// Energy checkpoint record and slot selection: pure logic, host-testable.
//
// The lifetime energy counter must survive power cuts. It is written to the
// EEPROM round-robin over ENERGY_CKPT_SLOTS page-sized slots (wear levelling,
// and a write interrupted by a power cut only loses that one slot): the valid
// slot with the highest sequence number is the current one.
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ENERGY_CKPT_SLOTS 16

typedef struct __attribute__((packed)) {
    uint32_t seq;            // increases by one with every write
    uint64_t energy_mwh;     // lifetime energy, milliwatt-hours
    uint64_t day_start_mwh;  // lifetime energy at the start of `day_ymd`
    uint32_t day_ymd;        // local date as yyyymmdd, 0 = not known yet
    uint32_t on_s_today;     // seconds the relay was on during `day_ymd`
    uint32_t crc;            // over the bytes before this field
} energy_ckpt_t;

_Static_assert(sizeof(energy_ckpt_t) == 32, "one EEPROM page per checkpoint");

static inline uint32_t energy_ckpt_crc(const energy_ckpt_t *c)
{
    const uint8_t *p = (const uint8_t *)c;
    uint32_t crc = 0x5EED1E55u; // non-standard seed: blank (0x00 / 0xFF) slots never validate
    for (size_t i = 0; i < offsetof(energy_ckpt_t, crc); i++) {
        crc ^= p[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 1) ? (crc >> 1) ^ 0xEDB88320u : (crc >> 1);
        }
    }
    return ~crc;
}

static inline bool energy_ckpt_valid(const energy_ckpt_t *c)
{
    return c->crc == energy_ckpt_crc(c) && c->day_start_mwh <= c->energy_mwh;
}

// Index of the newest valid slot, or -1 if none is valid.
static inline int energy_ckpt_latest(const energy_ckpt_t *slots, int n)
{
    int best = -1;
    for (int i = 0; i < n; i++) {
        if (!energy_ckpt_valid(&slots[i])) continue;
        if (best < 0 || slots[i].seq > slots[best].seq) best = i;
    }
    return best;
}

// Slot to write next, given the newest valid slot (or -1).
static inline int energy_ckpt_next_slot(int latest, int n)
{
    return latest < 0 ? 0 : (latest + 1) % n;
}
