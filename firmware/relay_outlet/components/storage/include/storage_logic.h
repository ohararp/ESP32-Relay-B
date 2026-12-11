// When the storage writer writes, and what it does when it cannot: pure
// logic, host-testable (test/host/test_storage_logic.c).
//
// Rows, switch events and day totals wait in RAM and are appended to the SD
// card together: on a fixed period, or earlier when someone asks (button C, a
// restart, a download, the day change, an overload trip) or when the buffer
// is getting full. With no card, a closed card or a failed write, what was
// waiting is dropped and counted; nothing is retried and nobody is held up.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define STORAGE_ROWS_MAX     256  // 120 rows at the 10 minute default (one per 5 s at most)
#define STORAGE_EVENTS_MAX   32
#define STORAGE_DAILY_MAX    2
#define STORAGE_PERIOD_MIN_S 60   // never write more often than once a minute by the clock
#define STORAGE_PERIOD_MAX_S 3600

typedef enum {
    STORAGE_FLUSH_NONE = 0,
    STORAGE_FLUSH_PERIOD,   // the period has passed and something is waiting
    STORAGE_FLUSH_FULL,     // a buffer is three quarters full
    STORAGE_FLUSH_REQUEST,  // asked for
} storage_flush_t;

typedef struct {
    uint32_t rows, events, dailies;        // waiting in RAM
    uint32_t since_s;                      // seconds since the last write or the last empty period
    uint32_t dropped_rows, dropped_events; // since start-up (events include day totals)
    uint32_t writes;                       // flushes that wrote something
} storage_state_t;

// The card is "nearly full" below 50 MB free, or below 5 % on a card so small
// that 5 % is less than that. Logging then stops before a write can fail
// half way, and resumes by itself when space is freed.
#define STORAGE_LOW_BYTES (50ull * 1024 * 1024)

static inline bool storage_card_low(uint64_t total_bytes, uint64_t free_bytes)
{
    if (total_bytes == 0) return false; // size not known: let the write decide
    uint64_t limit = total_bytes / 20;
    if (limit > STORAGE_LOW_BYTES) limit = STORAGE_LOW_BYTES;
    return free_bytes < limit;
}

static inline uint32_t storage_period_s(uint32_t minutes)
{
    uint32_t s = minutes * 60u;
    if (s < STORAGE_PERIOD_MIN_S) s = STORAGE_PERIOD_MIN_S;
    if (s > STORAGE_PERIOD_MAX_S) s = STORAGE_PERIOD_MAX_S;
    return s;
}

// Room for one more? If not, the newcomer is dropped and counted: what is
// already waiting is older and is kept.
static inline bool storage_take_row(storage_state_t *s)
{
    if (s->rows >= STORAGE_ROWS_MAX) {
        s->dropped_rows++;
        return false;
    }
    s->rows++;
    return true;
}

static inline bool storage_take_event(storage_state_t *s)
{
    if (s->events >= STORAGE_EVENTS_MAX) {
        s->dropped_events++;
        return false;
    }
    s->events++;
    return true;
}

static inline bool storage_take_daily(storage_state_t *s)
{
    if (s->dailies >= STORAGE_DAILY_MAX) {
        s->dropped_events++;
        return false;
    }
    s->dailies++;
    return true;
}

static inline bool storage_waiting(const storage_state_t *s)
{
    return s->rows || s->events || s->dailies;
}

// Call once a second. An empty period is not a write: the count starts again.
static inline void storage_second(storage_state_t *s, uint32_t period_s)
{
    s->since_s++;
    if (!storage_waiting(s) && s->since_s >= period_s) s->since_s = 0;
}

// Is a write due now? A request is always honoured, also with nothing
// waiting, so whoever asked gets an answer.
static inline storage_flush_t storage_flush_due(const storage_state_t *s, uint32_t period_s,
                                                bool requested)
{
    if (requested) return STORAGE_FLUSH_REQUEST;
    if (!storage_waiting(s)) return STORAGE_FLUSH_NONE;
    if (s->rows >= STORAGE_ROWS_MAX * 3 / 4 || s->events >= STORAGE_EVENTS_MAX * 3 / 4) {
        return STORAGE_FLUSH_FULL;
    }
    return s->since_s >= period_s ? STORAGE_FLUSH_PERIOD : STORAGE_FLUSH_NONE;
}

// Account for a write attempt: how many of the waiting rows / events / day
// totals reached the card (all 0 with no card). The rest is dropped.
static inline void storage_flushed(storage_state_t *s, uint32_t rows_written,
                                   uint32_t events_written, uint32_t dailies_written)
{
    if (rows_written > s->rows) rows_written = s->rows;
    if (events_written > s->events) events_written = s->events;
    if (dailies_written > s->dailies) dailies_written = s->dailies;
    s->dropped_rows += s->rows - rows_written;
    s->dropped_events += (s->events - events_written) + (s->dailies - dailies_written);
    if (rows_written || events_written || dailies_written) s->writes++;
    s->rows = s->events = s->dailies = 0;
    s->since_s = 0;
}
