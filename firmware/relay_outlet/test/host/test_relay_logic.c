#include "check.h"
#include "relay_logic.h"

#define S(x) ((int64_t)(x) * 1000000LL)

int main(void)
{
    uint32_t wait = 99;

    // --- Requests ---------------------------------------------------------------
    relay_state_t off = { .on = false, .last_switch_us = S(-10) };
    relay_state_t on = { .on = true, .last_switch_us = S(-10) };

    CHECK(relay_decide(&off, true, true, S(0), 0, &wait) == RELAY_ACT_SWITCH);
    CHECK(wait == 0);
    CHECK(relay_decide(&off, false, true, S(0), 0, NULL) == RELAY_ACT_NONE);
    CHECK(relay_decide(&on, true, true, S(0), 0, NULL) == RELAY_ACT_NONE);
    CHECK(relay_decide(&on, false, true, S(0), 0, NULL) == RELAY_ACT_SWITCH);

    // One switch per second, both ways and from every source.
    relay_state_t just = { .on = true, .last_switch_us = S(0) };
    CHECK(relay_decide(&just, false, true, 999999, 0, NULL) == RELAY_ACT_REFUSE_RATE);
    CHECK(relay_decide(&just, false, false, 999999, 0, NULL) == RELAY_ACT_REFUSE_RATE);
    CHECK(relay_decide(&just, false, true, S(1), 0, NULL) == RELAY_ACT_SWITCH);

    // A trip refuses every switch-on and never a switch-off.
    relay_state_t trip_on = { .on = true, .tripped = true, .last_switch_us = S(-10) };
    relay_state_t trip_off = { .on = false, .tripped = true, .last_switch_us = S(-10) };
    CHECK(relay_decide(&trip_off, true, true, S(0), 0, NULL) == RELAY_ACT_REFUSE_TRIP);
    CHECK(relay_decide(&trip_off, true, false, S(0), 0, NULL) == RELAY_ACT_REFUSE_TRIP);
    CHECK(relay_decide(&trip_on, false, true, S(0), 0, NULL) == RELAY_ACT_SWITCH);
    CHECK(relay_decide(&trip_off, false, true, S(0), 0, NULL) == RELAY_ACT_NONE);

    // Minimum off time: counted from the moment the relay opened; refuses "on"
    // from every source with the seconds left; never delays "off".
    relay_state_t rested = { .on = false, .last_switch_us = S(100), .last_off_us = S(100), .ever_off = true };
    CHECK(relay_decide(&rested, true, true, S(101), 30, &wait) == RELAY_ACT_REFUSE_MIN_OFF);
    CHECK(wait == 29);
    CHECK(relay_decide(&rested, true, false, S(129) + 1, 30, &wait) == RELAY_ACT_REFUSE_MIN_OFF);
    CHECK(wait == 1);
    CHECK(relay_decide(&rested, true, true, S(130), 30, &wait) == RELAY_ACT_SWITCH);
    CHECK(wait == 0);
    CHECK(relay_decide(&rested, true, true, S(102), 0, &wait) == RELAY_ACT_SWITCH); // setting off
    // Never opened since start-up (the relay was off from the start): no wait.
    relay_state_t fresh = { .on = false, .last_switch_us = S(-10) };
    CHECK(relay_decide(&fresh, true, true, S(1), 600, &wait) == RELAY_ACT_SWITCH);
    // An "off" during the off time is not delayed (and is a no-op).
    CHECK(relay_decide(&rested, false, true, S(101), 30, NULL) == RELAY_ACT_NONE);

    // Start-up wait: the schedule waits for it, a person does not.
    relay_state_t starting = { .on = false, .start_wait = true, .last_switch_us = S(-10) };
    CHECK(relay_decide(&starting, true, false, S(0), 0, NULL) == RELAY_ACT_WAIT_START);
    CHECK(relay_decide(&starting, true, true, S(0), 0, NULL) == RELAY_ACT_SWITCH);
    CHECK(relay_decide(&starting, false, false, S(0), 0, NULL) == RELAY_ACT_NONE);
    // A trip outranks the wait.
    starting.tripped = true;
    CHECK(relay_decide(&starting, true, false, S(0), 0, NULL) == RELAY_ACT_REFUSE_TRIP);

    // --- State at power-up --------------------------------------------------------
    // rule: 0 stay off, 1 switch on, 2 as before
    CHECK(!relay_power_up_target(false, 0, true, false, false));
    CHECK(relay_power_up_target(false, 1, false, false, false));
    CHECK(relay_power_up_target(false, 2, true, false, false));
    CHECK(!relay_power_up_target(false, 2, false, false, false));
    // A restart that was asked for returns to the previous state whatever the rule.
    CHECK(relay_power_up_target(true, 0, true, false, false));
    CHECK(!relay_power_up_target(true, 1, false, false, false));
    // A latched trip or a restart loop holds the relay off in every case.
    for (int soft = 0; soft < 2; soft++) {
        for (int rule = 0; rule < 3; rule++) {
            for (int last = 0; last < 2; last++) {
                CHECK(!relay_power_up_target(soft, rule, last, true, false));
                CHECK(!relay_power_up_target(soft, rule, last, false, true));
            }
        }
    }

    // Restart count: three unplanned restarts in a row reach the limit; a planned
    // restart or a power cut (count not valid) starts again.
    uint32_t c = relay_crash_count(false, true, 12345);
    CHECK(c == 0);
    c = relay_crash_count(true, true, c);
    c = relay_crash_count(true, true, c);
    CHECK(c == 2 && c < RELAY_CRASH_LIMIT);
    c = relay_crash_count(true, true, c);
    CHECK(c == RELAY_CRASH_LIMIT);
    CHECK(relay_crash_count(true, false, c) == 0);
    CHECK(relay_crash_count(true, true, UINT32_MAX) == UINT32_MAX);

    // --- The wait before the rule acts ---------------------------------------------
    relay_wait_t w;
    // 10 s delay with the mains present throughout: acts at 10 s, once.
    relay_wait_begin(&w, true, S(1), S(10));
    int fired = 0;
    int64_t fired_at = 0;
    for (int64_t t = S(1); t < S(20); t += 20000) {
        if (relay_wait_step(&w, true, t)) { fired++; fired_at = t; }
    }
    CHECK(fired == 1 && fired_at == S(11) && !w.active);
    CHECK(relay_wait_left_s(&w, S(30)) == 0);

    // The countdown shown to the user.
    relay_wait_begin(&w, true, S(0), S(10));
    CHECK(relay_wait_left_s(&w, S(0)) == 10);
    CHECK(relay_wait_left_s(&w, S(9) + 1) == 1);
    CHECK(relay_wait_left_s(&w, S(12)) == 1); // still waiting (for the mains): never 0 while active

    // A mains interruption during the wait starts it again from the return.
    relay_wait_begin(&w, true, S(0), S(10));
    fired = 0;
    for (int64_t t = 0; t < S(40); t += 20000) {
        bool mains = !(t >= S(5) && t < S(7)); // gone from 5 s to 7 s
        if (relay_wait_step(&w, mains, t)) { fired++; fired_at = t; }
    }
    CHECK(fired == 1);
    CHECK(fired_at >= S(17) - 20000 && fired_at <= S(17) + 20000); // 10 s after the return at 7 s

    // Mains gone for good after having been there: never acts.
    relay_wait_begin(&w, true, S(0), S(5));
    fired = 0;
    for (int64_t t = 0; t < S(120); t += 20000) fired += relay_wait_step(&w, t < S(2), t);
    CHECK(fired == 0 && w.active);

    // USB power only, mains never seen: the wait runs out and the relay is switched untimed.
    relay_wait_begin(&w, true, S(0), S(5));
    fired = 0;
    for (int64_t t = 0; t < S(8); t += 20000) {
        if (relay_wait_step(&w, false, t)) { fired++; fired_at = t; }
    }
    CHECK(fired == 1 && fired_at == S(5));

    // After a software restart (no delay): waits for the tracker, at most 250 ms.
    relay_wait_begin(&w, true, S(0), 0);
    CHECK(!relay_wait_step(&w, false, 100000));
    CHECK(relay_wait_step(&w, true, 120000));     // locked: act at once
    relay_wait_begin(&w, true, S(0), 0);
    CHECK(!relay_wait_step(&w, false, 249000));
    CHECK(relay_wait_step(&w, false, 250000));    // no mains: act anyway
    // Not active: nothing happens.
    CHECK(!relay_wait_step(&w, true, S(100)));

    // --- Has the mains gone? -----------------------------------------------------------
    // One missed pulse: the tracker has dropped its lock, the last crossing is 17 ms old.
    CHECK(relay_mains_present(true, false, 16667));
    // Several missed in a row, up to 60 ms: still not "gone".
    CHECK(relay_mains_present(true, false, 60000));
    // No crossing for more than 60 ms: gone.
    CHECK(!relay_mains_present(true, false, 60001));
    CHECK(!relay_mains_present(true, false, INT64_MAX));
    // Back only when the tracker has locked again, not on the first pulse.
    CHECK(!relay_mains_present(false, false, 100));
    CHECK(relay_mains_present(false, true, 100));
    // Never seen (USB power): absent.
    CHECK(!relay_mains_present(false, false, INT64_MAX));

    // --- Meter supervision -----------------------------------------------------------
    CHECK(!relay_meter_stale(true, false, 100000, 0));        // nothing reported yet
    CHECK(!relay_meter_stale(true, true, 13000, 10000));      // exactly 3 s: not yet
    CHECK(relay_meter_stale(true, true, 13001, 10000));
    CHECK(!relay_meter_stale(false, true, 99000, 10000));     // relay off: nothing to protect
    CHECK(!relay_meter_stale(true, true, 500, 0xFFFFFF00u));  // the millisecond count wrapped
    CHECK(relay_meter_stale(true, true, 4000, 0xFFFFFF00u));

    // Names used in the logs and on the page.
    CHECK(trip_cause_str(TRIP_OVERLOAD)[0] == 'o');
    CHECK(trip_cause_str(TRIP_NONE)[0] == 'n');

    TEST_DONE("relay_logic");
    return 0;
}
