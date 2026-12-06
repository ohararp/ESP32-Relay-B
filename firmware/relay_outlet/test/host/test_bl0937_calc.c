#include "check.h"
#include "bl0937_calc.h"

// Simulate a pulse train of `hz` over [t0, t1) into windows of `win_us`, feeding
// each window to the frequency estimator. Returns the last estimate.
static float run(pulse_freq_t *f, double hz, int64_t t0, int64_t t1, int64_t win_us,
                 int64_t timeout_us, double *phase)
{
    float out = f->hz;
    double period = 1e6 / hz;
    for (int64_t w0 = t0; w0 < t1; w0 += win_us) {
        pulse_win_t w = {0};
        while (*phase < (double)(w0 + win_us)) {
            pulse_win_edge(&w, (int64_t)*phase);
            *phase += period;
        }
        out = pulse_freq_update(f, &w, w0 + win_us, timeout_us);
    }
    return out;
}

int main(void)
{
    // Scale factors against the table in firmware/README.md.
    CHECK_NEAR(BL0937_HZ_PER_W, 0.605, 0.001);
    CHECK_NEAR(BL0937_HZ_PER_V, 5.95, 0.01);
    CHECK_NEAR(BL0937_HZ_PER_A, 86.0, 0.1);
    CHECK_NEAR(BL0937_J_PER_PULSE, 1.652, 0.001);
    CHECK_NEAR(100.0 * BL0937_HZ_PER_W, 60.5, 0.1);     // 100 W lamp
    CHECK_NEAR(2400.0 * BL0937_HZ_PER_W, 1452, 2);      // 2400 W
    CHECK_NEAR(120.0 * BL0937_HZ_PER_V, 714, 1);        // 120 V
    CHECK_NEAR(20.0 * BL0937_HZ_PER_A, 1721, 1);        // 20 A
    CHECK_NEAR(bl0937_watts(605.16f), 1000.0, 0.5);
    CHECK_NEAR(bl0937_volts(714.4f), 120.0, 0.1);
    CHECK_NEAR(bl0937_amps(86.03f), 1.0, 0.001);
    // 1 kWh = 3.6e6 J = about 2.18 million pulses
    CHECK_NEAR(3.6e6 / BL0937_J_PER_PULSE, 2.18e6, 0.01e6);
    CHECK_NEAR(BL0937_MWH_PER_PULSE * (3.6e6 / BL0937_J_PER_PULSE), 1e6, 1.0);

    const int64_t WIN = 250000, TMO = 5000000;
    pulse_freq_t f;
    double phase;

    // High rate: 1452 Hz (2400 W) within 0.1 %.
    pulse_freq_reset(&f);
    phase = 1000123;
    CHECK_NEAR(run(&f, 1452.0, 1000000, 3000000, WIN, TMO, &phase), 1452.0, 1.5);

    // Low rate: 0.605 Hz (1 W) -- fewer than one edge per window, still exact.
    pulse_freq_reset(&f);
    phase = 1000123;
    float hz = run(&f, 0.605, 1000000, 9000000, WIN, TMO, &phase);
    CHECK_NEAR(hz, 0.605, 0.002);
    CHECK_NEAR(bl0937_watts(hz), 1.0, 0.01);

    // First window with a single edge: no estimate yet, but it becomes the reference.
    pulse_freq_reset(&f);
    pulse_win_t one = {0};
    pulse_win_edge(&one, 5000);
    CHECK(pulse_freq_update(&f, &one, 250000, TMO) == 0.0f);
    CHECK(f.have_ref);

    // Load switched off: the estimate decays, then reaches zero at the timeout.
    pulse_freq_reset(&f);
    phase = 1000123;
    run(&f, 60.5, 1000000, 3000000, WIN, TMO, &phase);
    CHECK_NEAR(f.hz, 60.5, 0.1);
    pulse_win_t empty = {0};
    int64_t t_stop = f.t_ref;
    CHECK(pulse_freq_update(&f, &empty, t_stop + 1000000, TMO) <= 1.0001f);   // <= 1 Hz after 1 s
    CHECK(pulse_freq_update(&f, &empty, t_stop + 4000000, TMO) <= 0.2501f);
    CHECK(pulse_freq_update(&f, &empty, t_stop + 5000000, TMO) == 0.0f);
    CHECK(!f.have_ref);

    // A load step up is followed within one window.
    pulse_freq_reset(&f);
    phase = 1000123;
    run(&f, 60.5, 1000000, 2000000, WIN, TMO, &phase);
    CHECK_NEAR(run(&f, 605.0, 2000000, 2500000, WIN, TMO, &phase), 605.0, 30.0);
    CHECK_NEAR(run(&f, 605.0, 2500000, 3000000, WIN, TMO, &phase), 605.0, 1.0);

    TEST_DONE("bl0937_calc");
    return 0;
}
