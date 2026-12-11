#include "check.h"
#include "storage_logic.h"

int main(void)
{
    const uint32_t P = storage_period_s(10); // the default
    CHECK(P == 600);
    CHECK(storage_period_s(0) == 60);    // never more often than once a minute
    CHECK(storage_period_s(1) == 60);
    CHECK(storage_period_s(60) == 3600);
    CHECK(storage_period_s(500) == 3600);

    // --- The period: one write every 10 minutes, with everything that waited
    storage_state_t s = {0};
    uint32_t writes = 0;
    for (uint32_t sec = 1; sec <= 3600; sec++) {
        if (sec % 5 == 0) CHECK(storage_take_row(&s)); // the fastest the row rule allows
        storage_second(&s, P);
        storage_flush_t due = storage_flush_due(&s, P, false);
        if (due != STORAGE_FLUSH_NONE) {
            CHECK(due == STORAGE_FLUSH_PERIOD);
            CHECK(sec % 600 == 0);          // only at the 10-minute marks
            CHECK(s.rows == 120);           // 10 min of rows at one per 5 s
            storage_flushed(&s, s.rows, s.events, s.dailies);
            writes++;
        }
    }
    CHECK(writes == 6);                     // 144 a day
    CHECK(s.writes == 6);
    CHECK(s.dropped_rows == 0 && s.dropped_events == 0);

    // --- Nothing waiting: no write, and the period starts again
    storage_state_t e = {0};
    for (uint32_t sec = 1; sec <= 1500; sec++) {
        storage_second(&e, P);
        CHECK(storage_flush_due(&e, P, false) == STORAGE_FLUSH_NONE);
    }
    CHECK(e.since_s == 300);                // 1500 s = two empty periods and 300 s
    CHECK(storage_take_row(&e));
    for (uint32_t sec = 0; sec < 299; sec++) {
        storage_second(&e, P);
        CHECK(storage_flush_due(&e, P, false) == STORAGE_FLUSH_NONE);
    }
    storage_second(&e, P);
    CHECK(storage_flush_due(&e, P, false) == STORAGE_FLUSH_PERIOD);

    // --- A request writes at once, also with nothing waiting (the asker gets an answer)
    storage_state_t r = {0};
    CHECK(storage_flush_due(&r, P, true) == STORAGE_FLUSH_REQUEST);
    storage_flushed(&r, 0, 0, 0);
    CHECK(r.writes == 0);                   // nothing was written
    CHECK(storage_take_row(&r));
    CHECK(storage_take_event(&r));
    CHECK(storage_flush_due(&r, P, false) == STORAGE_FLUSH_NONE);
    CHECK(storage_flush_due(&r, P, true) == STORAGE_FLUSH_REQUEST);
    storage_flushed(&r, 1, 1, 0);
    CHECK(r.writes == 1 && r.rows == 0 && r.events == 0 && r.since_s == 0);
    CHECK(r.dropped_rows == 0 && r.dropped_events == 0);

    // --- Buffer three quarters full: early write, well before anything is lost
    storage_state_t f = {0};
    for (uint32_t i = 0; i < STORAGE_ROWS_MAX * 3 / 4 - 1; i++) CHECK(storage_take_row(&f));
    CHECK(storage_flush_due(&f, 3600, false) == STORAGE_FLUSH_NONE);
    CHECK(storage_take_row(&f));
    CHECK(storage_flush_due(&f, 3600, false) == STORAGE_FLUSH_FULL);
    storage_state_t fe = {0};
    for (uint32_t i = 0; i < STORAGE_EVENTS_MAX * 3 / 4; i++) CHECK(storage_take_event(&fe));
    CHECK(storage_flush_due(&fe, 3600, false) == STORAGE_FLUSH_FULL);

    // --- Full buffer (the writer was busy): the newcomer is dropped, the old rows stay
    for (uint32_t i = f.rows; i < STORAGE_ROWS_MAX; i++) CHECK(storage_take_row(&f));
    CHECK(!storage_take_row(&f));
    CHECK(!storage_take_row(&f));
    CHECK(f.rows == STORAGE_ROWS_MAX && f.dropped_rows == 2);
    for (uint32_t i = fe.events; i < STORAGE_EVENTS_MAX; i++) CHECK(storage_take_event(&fe));
    CHECK(!storage_take_event(&fe));
    CHECK(fe.dropped_events == 1);

    // --- No card (or a closed card): everything waiting is dropped and counted, and logging
    //     carries on by itself at the next period
    storage_state_t n = {0};
    for (int period = 0; period < 3; period++) {
        for (uint32_t sec = 1; sec <= 600; sec++) {
            if (sec % 60 == 0) CHECK(storage_take_row(&n)); // never refused for lack of a card
            storage_second(&n, P);
        }
        CHECK(storage_take_event(&n));
        CHECK(storage_flush_due(&n, P, false) == STORAGE_FLUSH_PERIOD);
        storage_flushed(&n, 0, 0, 0);       // nothing reached a card
    }
    CHECK(n.dropped_rows == 30 && n.dropped_events == 3 && n.writes == 0);
    CHECK(n.rows == 0 && n.events == 0);
    // A card goes in: the next period is written in full.
    for (uint32_t sec = 1; sec <= 600; sec++) {
        if (sec % 60 == 0) CHECK(storage_take_row(&n));
        storage_second(&n, P);
    }
    CHECK(storage_flush_due(&n, P, false) == STORAGE_FLUSH_PERIOD);
    storage_flushed(&n, n.rows, n.events, n.dailies);
    CHECK(n.dropped_rows == 30 && n.writes == 1);

    // --- Card full part way through: what did not get written is counted
    storage_state_t p = {0};
    for (int i = 0; i < 10; i++) CHECK(storage_take_row(&p));
    CHECK(storage_take_event(&p));
    CHECK(storage_take_daily(&p));
    storage_flushed(&p, 4, 1, 0);
    CHECK(p.dropped_rows == 6 && p.dropped_events == 1 && p.writes == 1);
    // A count larger than what was waiting cannot make the totals run backwards.
    CHECK(storage_take_row(&p));
    storage_flushed(&p, 99, 99, 99);
    CHECK(p.dropped_rows == 6 && p.dropped_events == 1 && p.writes == 2);

    // --- Day totals: at most two wait (two midnights without a write)
    storage_state_t d = {0};
    CHECK(storage_take_daily(&d));
    CHECK(storage_take_daily(&d));
    CHECK(!storage_take_daily(&d));
    CHECK(d.dropped_events == 1);

    // --- Card nearly full: under 50 MB free, or under 5 % on a small card
    const uint64_t MB = 1024 * 1024, GB = 1024 * MB;
    CHECK(!storage_card_low(32 * GB, 31 * GB));
    CHECK(!storage_card_low(32 * GB, 50 * MB));
    CHECK(storage_card_low(32 * GB, 50 * MB - 1));
    CHECK(storage_card_low(32 * GB, 0));
    CHECK(!storage_card_low(512 * MB, 26 * MB));      // 5 % of 512 MB is 25.6 MB
    CHECK(storage_card_low(512 * MB, 25 * MB));
    CHECK(!storage_card_low(0, 0));                    // size not known: the write decides

    TEST_DONE("storage_logic");
    return 0;
}
