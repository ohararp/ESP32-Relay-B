// Wi-Fi reconnect timing: pure logic, host-testable (test/host/test_net_retry.c).
//
// A lost connection is retried at once, then after steps of 1, 2, 4, 8 and
// 16 s, then every 30 s without limit. Each wait is a random 50 to 100 % of
// its step, so several outlets that lost the same router (a power cut) do not
// all return to it in the same instant.
#pragma once

#include <stdint.h>

#define NET_RETRY_MAX_MS 30000u

// The step before retry number `retries` (0 = the first retry: no wait).
static inline uint32_t net_retry_step_ms(uint32_t retries)
{
    if (retries == 0) return 0;
    uint32_t shift = retries - 1 > 5 ? 5 : retries - 1;
    uint32_t ms = 1000u << shift;
    return ms > NET_RETRY_MAX_MS ? NET_RETRY_MAX_MS : ms;
}

// The wait before retry number `retries`, given a random 32-bit number:
// between half the step and the whole step, both included.
static inline uint32_t net_retry_delay_ms(uint32_t retries, uint32_t random)
{
    uint32_t step = net_retry_step_ms(retries);
    uint32_t half = step / 2;
    return step - (uint32_t)(((uint64_t)random * (half + 1)) >> 32);
}
