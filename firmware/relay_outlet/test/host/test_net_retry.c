#include "check.h"
#include "net_retry.h"

int main(void)
{
    // The steps: at once, 1, 2, 4, 8, 16 s, then 30 s for ever.
    const uint32_t steps[] = { 0, 1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000 };
    for (uint32_t i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
        CHECK(net_retry_step_ms(i) == steps[i]);
    }
    CHECK(net_retry_step_ms(1000) == 30000);
    CHECK(net_retry_step_ms(UINT32_MAX) == 30000); // retries never stop and never overflow

    // The first retry is never delayed, whatever the random number.
    CHECK(net_retry_delay_ms(0, 0) == 0);
    CHECK(net_retry_delay_ms(0, UINT32_MAX) == 0);

    // Every wait lies between half its step and the whole step, and reaches both ends.
    for (uint32_t r = 1; r <= 8; r++) {
        uint32_t step = net_retry_step_ms(r);
        CHECK(net_retry_delay_ms(r, 0) == step);
        CHECK(net_retry_delay_ms(r, UINT32_MAX) == step - step / 2);
        uint32_t x = 0x12345678u; // a fixed sequence stands in for the random numbers
        uint32_t lo = UINT32_MAX, hi = 0;
        for (int i = 0; i < 2000; i++) {
            x = x * 1664525u + 1013904223u;
            uint32_t d = net_retry_delay_ms(r, x);
            CHECK(d >= step / 2 && d <= step);
            if (d < lo) lo = d;
            if (d > hi) hi = d;
        }
        // The waits are spread over the range, not bunched at one end.
        CHECK(lo < step / 2 + step / 20);
        CHECK(hi > step - step / 20);
    }

    // The ceiling holds with the spread: never more than 30 s.
    CHECK(net_retry_delay_ms(50, 0) == NET_RETRY_MAX_MS);

    // Two outlets with different random numbers wait different times.
    CHECK(net_retry_delay_ms(6, 0x10000000u) != net_retry_delay_ms(6, 0xE0000000u));

    TEST_DONE("net_retry");
    return 0;
}
