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

    // --- Current for the overload cutoff: power / voltage is a floor ---------------
    CHECK_NEAR(overload_current(5.0f, 2160.0f, 120.0f, 3.0f), 18.0, 0.001);  // stale 5 A, 2160 W: 18 A
    CHECK_NEAR(overload_current(18.5f, 2160.0f, 120.0f, 3.0f), 18.5, 0.001); // the measured value is higher
    CHECK_NEAR(overload_current(10.0f, 600.0f, 120.0f, 3.0f), 10.0, 0.001);  // poor power factor: measured wins
    CHECK_NEAR(overload_current(5.0f, 2160.0f, 120.0f, 61.0f), 5.0, 0.001);  // voltage too old: no floor
    CHECK_NEAR(overload_current(5.0f, 2160.0f, 10.0f, 3.0f), 5.0, 0.001);    // no voltage: no floor
    CHECK_NEAR(overload_current(5.0f, 0.0f, 120.0f, 3.0f), 5.0, 0.001);
    // A step to 18 A while the current is not being measured trips after the delay, not later.
    overload_t ob = {0};
    int trip_s = 0;
    for (int sec = 1; sec <= 20 && !trip_s; sec++) {
        float amps = overload_current(5.0f, 2160.0f, 120.0f, 2.0f); // the old 5 A is still on show
        if (overload_step(&ob, amps, 16.0f, 10.0f, 1.0f)) trip_s = sec;
    }
    CHECK(trip_s == 10);

    // --- Contact stuck --------------------------------------------------------------
    stuck_t st = {0};
    // Relay off, 50 W: alarm on the 5th second.
    for (int i = 0; i < 4; i++) CHECK(!stuck_step(&st, true, 50.0f));
    CHECK(stuck_step(&st, true, 50.0f));
    // It stays while the power is there, and through a restart-like gap in between.
    for (int i = 0; i < 100; i++) CHECK(stuck_step(&st, true, 50.0f));
    // Relay switched on by someone: nothing can be judged, the alarm stays.
    for (int i = 0; i < 10; i++) CHECK(stuck_step(&st, false, 500.0f));
    // Open again and the power reads zero for 5 s: it clears by itself.
    for (int i = 0; i < 4; i++) CHECK(stuck_step(&st, true, 0.0f));
    CHECK(!stuck_step(&st, true, 0.0f));
    // 3 W for a minute (below the threshold): no alarm.
    for (int i = 0; i < 60; i++) CHECK(!stuck_step(&st, true, 3.0f));
    // 50 W for 3 s only, then nothing: no alarm.
    for (int i = 0; i < 3; i++) CHECK(!stuck_step(&st, true, 50.0f));
    for (int i = 0; i < 10; i++) CHECK(!stuck_step(&st, true, 0.0f));
    // Relay on and drawing: never an alarm.
    for (int i = 0; i < 100; i++) CHECK(!stuck_step(&st, false, 1500.0f));
    // The time above the threshold must be unbroken.
    for (int i = 0; i < 4; i++) CHECK(!stuck_step(&st, true, 50.0f));
    CHECK(!stuck_step(&st, true, 2.0f));
    for (int i = 0; i < 4; i++) CHECK(!stuck_step(&st, true, 50.0f));
    CHECK(stuck_step(&st, true, 50.0f));

    // --- Load seen ---------------------------------------------------------------------
    CHECK(load_seen(true, 2.0f));
    CHECK(load_seen(true, 100.0f));
    CHECK(!load_seen(true, 1.9f));
    CHECK(!load_seen(false, 100.0f));   // relay off: that is the stuck contact's business

    // --- Expect a load -------------------------------------------------------------------
    noload_t nl = {0};
    // Setting off: never.
    for (int i = 0; i < 100; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 0, 10));
    // 20 W expected, nothing drawn: alarm on the 10th second.
    for (int i = 0; i < 9; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(noload_step(&nl, true, true, 19.9f, 20, 10));
    // The load starts drawing: it clears at once.
    CHECK(!noload_step(&nl, true, true, 20.0f, 20, 10));
    // A gap shorter than the delay does not count.
    for (int i = 0; i < 5; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(!noload_step(&nl, true, true, 60.0f, 20, 10));
    for (int i = 0; i < 9; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(!noload_step(&nl, true, true, 60.0f, 20, 10));
    // Relay off: no alarm however long, and the count starts when it is switched on.
    for (int i = 0; i < 100; i++) CHECK(!noload_step(&nl, false, true, 0.0f, 20, 10));
    for (int i = 0; i < 9; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(noload_step(&nl, true, true, 0.0f, 20, 10));
    // Switching off clears it.
    CHECK(!noload_step(&nl, false, true, 0.0f, 20, 10));
    // No mains (USB power): never judged, and the count starts again when it returns.
    for (int i = 0; i < 100; i++) CHECK(!noload_step(&nl, true, false, 0.0f, 20, 10));
    for (int i = 0; i < 9; i++) CHECK(!noload_step(&nl, true, true, 0.0f, 20, 10));
    CHECK(noload_step(&nl, true, true, 0.0f, 20, 10));

    TEST_DONE("meter_logic");
    return 0;
}
