#include "check.h"
#include "zc_track.h"

// Feed one detector pulse centred on `cross`.
static void pulse(zc_track_t *z, int64_t cross, int64_t width)
{
    zc_track_edge(z, true, cross - width / 2);
    zc_track_edge(z, false, cross + width / 2);
}

static int64_t feed(zc_track_t *z, int64_t t, int n, int64_t half, int jitter)
{
    for (int i = 0; i < n; i++) {
        t += half + ((i % 2) ? jitter : -jitter);
        pulse(z, t, 1500);
    }
    return t;
}

int main(void)
{
    zc_track_t z;

    // 60 Hz: locks after 8 good half-cycles, predicts the next crossings.
    zc_track_init(&z);
    int64_t t = 1000000;
    pulse(&z, t, 1500);
    CHECK(!zc_track_locked(&z, t));
    t = feed(&z, t, 7, 8333, 0);
    CHECK(!zc_track_locked(&z, t));          // 7 intervals: not yet
    t = feed(&z, t, 1, 8333, 0);
    CHECK(zc_track_locked(&z, t + 1000));
    CHECK_NEAR(zc_track_freq_mhz(&z, t + 1000), 60002, 5);
    CHECK(zc_track_next(&z, t + 1000, t + 1) == t + 8333);
    CHECK(zc_track_next(&z, t + 1000, t + 8333) == t + 8333);
    CHECK(zc_track_next(&z, t + 1000, t + 8334) == t + 2 * 8333);
    CHECK(zc_track_next(&z, t + 1000, t - 5) == t);

    // 50 Hz
    zc_track_init(&z);
    t = feed(&z, 2000000, 20, 10000, 0);
    CHECK_NEAR(zc_track_freq_mhz(&z, t), 50000, 5);

    // Jitter of +/-200 us averages out.
    zc_track_init(&z);
    t = feed(&z, 3000000, 64, 8333, 200);
    CHECK(zc_track_locked(&z, t));
    CHECK_NEAR(z.half_us, 8333, 60);

    // Glitches: a 100 us pulse and an extra pulse mid half-cycle are ignored.
    uint32_t count = z.count;
    int64_t last = z.last_cross;
    pulse(&z, t + 4000, 100);
    CHECK(z.count == count && z.last_cross == last);
    pulse(&z, t + 4000, 1500);
    CHECK(z.count == count && z.last_cross == last);
    // An over-long pulse is not a crossing either, and is counted with its width.
    uint32_t refused = z.refused;
    t = feed(&z, t, 1, 8333, 0);
    count = z.count;
    last = z.last_cross;
    pulse(&z, t + 8333, 7000);
    CHECK(z.count == count && z.last_cross == last);
    CHECK(z.refused == refused + 1 && z.refused_width_us == 7000);
    CHECK(z.width_us == 1500);               // the last accepted pulse
    t += 8333;                               // that crossing was missed: the lock starts over
    t = feed(&z, t, 9, 8333, 0);
    CHECK(z.count == count + 9);
    CHECK(zc_track_locked(&z, t));

    // One missed crossing is a gap: the lock is dropped and rebuilt.
    t += 2 * 8333;
    pulse(&z, t, 1500);
    CHECK(!zc_track_locked(&z, t));
    t = feed(&z, t, 8, 8333, 0);

    // Mains lost: no crossing for 50 ms unlocks; prediction refuses.
    CHECK(zc_track_locked(&z, t + 40000));
    CHECK(!zc_track_locked(&z, t + 60000));
    CHECK(zc_track_next(&z, t + 60000, t + 60000) == -1);
    CHECK(zc_track_freq_mhz(&z, t + 60000) == 0);

    // Mains returns: must re-lock from scratch.
    t += 500000;
    pulse(&z, t, 1500);
    CHECK(z.good == 0 && !zc_track_locked(&z, t));
    t = feed(&z, t, 8, 8333, 0);
    CHECK(zc_track_locked(&z, t));

    // A falling edge with no rising edge (start-up mid-pulse) is harmless.
    zc_track_init(&z);
    zc_track_edge(&z, false, 100);
    CHECK(z.count == 0);

    // A weak optocoupler: pulses 3.9 ms and 5.5 ms wide still lock at 60 Hz, and
    // the crossing is still the middle of the pulse.
    for (int64_t width = 3900; width <= 5500; width += 1600) {
        zc_track_init(&z);
        t = 1000000;
        for (int i = 0; i < 12; i++) {
            t += 8333;
            pulse(&z, t, width);
        }
        CHECK(zc_track_locked(&z, t));
        CHECK(z.last_cross == t);
        CHECK(z.width_us == (uint32_t)width && z.refused == 0);
        CHECK_NEAR(zc_track_freq_mhz(&z, t), 60002, 30);
    }
    // 7 ms wide: every pulse is refused, the tracker never locks, and it shows why.
    zc_track_init(&z);
    t = 1000000;
    for (int i = 0; i < 12; i++) {
        t += 8333;
        pulse(&z, t, 7000);
    }
    CHECK(!zc_track_locked(&z, t));
    CHECK(z.count == 0 && z.refused == 12 && z.refused_width_us == 7000);

    TEST_DONE("zc_track");
    return 0;
}
