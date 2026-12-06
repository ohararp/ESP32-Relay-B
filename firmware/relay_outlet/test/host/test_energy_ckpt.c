#include "check.h"
#include "energy_ckpt.h"
#include <string.h>

static energy_ckpt_t make(uint32_t seq, uint64_t energy)
{
    energy_ckpt_t c = { .seq = seq, .energy_mwh = energy, .day_start_mwh = energy / 2,
                        .day_ymd = 20261206, .on_s_today = 42 };
    c.crc = energy_ckpt_crc(&c);
    return c;
}

int main(void)
{
    energy_ckpt_t slots[ENERGY_CKPT_SLOTS];

    // Blank EEPROM (0xFF) and zeroed memory: nothing valid, first write goes to slot 0.
    memset(slots, 0xFF, sizeof(slots));
    CHECK(energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS) == -1);
    memset(slots, 0x00, sizeof(slots));
    CHECK(energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS) == -1);
    CHECK(energy_ckpt_next_slot(-1, ENERGY_CKPT_SLOTS) == 0);

    // Sequential writes: the newest wins, the next slot follows it.
    for (uint32_t i = 0; i < 5; i++) slots[i] = make(i + 1, 1000 * (i + 1));
    CHECK(energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS) == 4);
    CHECK(energy_ckpt_next_slot(4, ENERGY_CKPT_SLOTS) == 5);

    // Wrap-around: 20 writes over 16 slots, newest is seq 20 in slot 3.
    memset(slots, 0xFF, sizeof(slots));
    int latest = -1;
    for (uint32_t seq = 1; seq <= 20; seq++) {
        int slot = energy_ckpt_next_slot(latest, ENERGY_CKPT_SLOTS);
        slots[slot] = make(seq, seq * 500);
        latest = energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS);
        CHECK(latest == slot);
    }
    CHECK(latest == 3 && slots[latest].seq == 20 && slots[latest].energy_mwh == 10000);

    // Power cut during a write: the torn slot fails its CRC, the previous one is used.
    int torn = energy_ckpt_next_slot(latest, ENERGY_CKPT_SLOTS);
    slots[torn] = make(21, 10500);
    slots[torn].energy_mwh ^= 0x100; // half-written page
    CHECK(!energy_ckpt_valid(&slots[torn]));
    CHECK(energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS) == latest);

    // Any single flipped bit is caught.
    energy_ckpt_t c = make(7, 123456);
    CHECK(energy_ckpt_valid(&c));
    for (size_t bit = 0; bit < 8 * sizeof(c); bit++) {
        energy_ckpt_t d = c;
        ((uint8_t *)&d)[bit / 8] ^= (uint8_t)(1u << (bit % 8));
        CHECK(!energy_ckpt_valid(&d));
    }

    // A record whose day start is beyond the total is rejected even with a good CRC.
    energy_ckpt_t bad = { .seq = 1, .energy_mwh = 10, .day_start_mwh = 20 };
    bad.crc = energy_ckpt_crc(&bad);
    CHECK(!energy_ckpt_valid(&bad));

    TEST_DONE("energy_ckpt");
    return 0;
}
