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
    // An over-long pulse is not a crossing either.
    pulse(&z, t + 4000, 5000);
    CHECK(z.count == count && z.last_cross == last);
    t = feed(&z, t, 4, 8333, 0);
    CHECK(z.count == count + 4);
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

    TEST_DONE("zc_track");
    return 0;
}
