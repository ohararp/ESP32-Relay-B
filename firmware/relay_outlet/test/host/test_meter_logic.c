#include "check.h"
#include "meter_logic.h"

int main(void)
{
    overload_t o = {0};

    // Below the limit: never trips.
    for (int i = 0; i < 100; i++) CHECK(!overload_step(&o, 15.9f, 16.0f, 10.0f, 1.0f));
    // Exactly at the limit is not over it.
    CHECK(!overload_step(&o, 16.0f, 16.0f, 10.0f, 1.0f));

    // Above the limit: trips on the 10th second, not before.
    for (int i = 0; i < 9; i++) CHECK(!overload_step(&o, 18.0f, 16.0f, 10.0f, 1.0f));
    CHECK(overload_step(&o, 18.0f, 16.0f, 10.0f, 1.0f));
    CHECK(o.over_s == 0.0f); // re-armed

    // A break below the limit restarts the count (motor inrush does not add up).
    for (int i = 0; i < 9; i++) CHECK(!overload_step(&o, 30.0f, 16.0f, 10.0f, 1.0f));
    CHECK(!overload_step(&o, 5.0f, 16.0f, 10.0f, 1.0f));
    for (int i = 0; i < 9; i++) CHECK(!overload_step(&o, 30.0f, 16.0f, 10.0f, 1.0f));
    CHECK(overload_step(&o, 30.0f, 16.0f, 10.0f, 1.0f));

    // Limit 0 disables the cutoff.
    for (int i = 0; i < 100; i++) CHECK(!overload_step(&o, 99.0f, 0.0f, 1.0f, 1.0f));

    // Power factor
    CHECK_NEAR(power_factor(1000.0f, 120.0f, 8.333f), 1.0, 0.001);
    CHECK_NEAR(power_factor(600.0f, 120.0f, 10.0f), 0.5, 0.001);
    CHECK(power_factor(1300.0f, 120.0f, 10.0f) == 1.0f); // clamped
    CHECK(power_factor(0.5f, 120.0f, 0.005f) == 0.0f);   // too small to tell
    CHECK(power_factor(0.0f, 120.0f, 5.0f) == 0.0f);

    // SD log rows: min 5 s between power-change rows, heartbeat 300 s.
    log_state_t l = {0};
    CHECK(log_due(&l, 100.0f, true, 5, 300));              // first sample
    for (int i = 0; i < 4; i++) CHECK(!log_due(&l, 200.0f, true, 5, 300)); // changed, but < 5 s
    CHECK(log_due(&l, 200.0f, true, 5, 300));              // 5th second
    for (int i = 0; i < 10; i++) CHECK(!log_due(&l, 203.0f, true, 5, 300)); // 1.5 %: inside the band
    CHECK(log_due(&l, 204.5f, true, 5, 300));              // 2.25 %
    CHECK(log_due(&l, 204.5f, false, 5, 300));             // relay change: immediately
    for (int i = 0; i < 4; i++) CHECK(!log_due(&l, 0.0f, false, 5, 300));   // load gone, wait 5 s
    CHECK(log_due(&l, 0.0f, false, 5, 300));
    for (int i = 0; i < 20; i++) CHECK(!log_due(&l, 0.9f, false, 5, 300));  // < 1 W band at low power
    CHECK(log_due(&l, 1.0f, false, 5, 300));
    int rows = 0;                                          // steady load: one row per 300 s
    for (int i = 0; i < 3600; i++) rows += log_due(&l, 1.0f, false, 5, 300);
    CHECK(rows == 12);

    TEST_DONE("meter_logic");
    return 0;
}
