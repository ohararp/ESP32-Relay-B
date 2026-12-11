// Storage writer: the one task that writes the SD card, on the system core.
//
// The meter task (power core) and anyone who switches the relay hand over
// what is to be logged with storage_post_*(), which never wait: the row goes
// into a queue and the caller carries on. The writer keeps what it receives
// in RAM and appends it to the card in one go every log period (setting,
// 10 minutes by default), or earlier when asked. It also mounts a card that
// is put in and releases one that is pulled.
//
// No card, a closed card or a full card: logging is off, the waiting rows
// are dropped and counted, and nothing else in the firmware changes.
#pragma once

#include "sd_log.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool     running;
    uint32_t period_s;        // log period in force
    uint32_t rows_waiting;    // in RAM, not on the card yet
    uint32_t events_waiting;
    uint32_t dropped_rows;    // since start-up: no card, card full, buffer or queue full
    uint32_t dropped_events;
    uint32_t writes;          // times something was written since start-up
    uint32_t last_write;      // epoch of the last write, 0 = none yet
    bool     card_low;        // the card is nearly full: logging has stopped until space is freed
} storage_status_t;

typedef void (*storage_job_t)(void *arg);

// Start the writer. Call after sd_log_init() and before anything posts.
void storage_start(void);

// Hand over a sample row, a relay switch, a finished day. They return at
// once; false means it was dropped (and counted) because the queue was full
// or the writer is not running. `source` must stay valid (a string constant).
// `urgent` writes the event to the card straight away (an overload trip).
// A day total always brings an early write, so the day's files are complete.
bool storage_post_row(const meter_rec_t *rec, float freq_hz);
bool storage_post_event(uint32_t epoch, bool on, const char *source, bool urgent);
bool storage_post_daily(const sd_daily_t *day);

// Write what is waiting now. With wait_ms > 0 the caller waits until it is
// on the card (or dropped), at most that long; true if it finished in time.
// Not for the meter task: use wait_ms = 0 there.
bool storage_flush(uint32_t wait_ms);

// Write what is waiting and close the card (button C). Does not wait.
void storage_close_card(void);

// Run fn on the writer task, after everything posted before it. For card
// reads that must not hold up the caller (the history reload at start-up).
bool storage_run(storage_job_t fn, void *arg);

void storage_get_status(storage_status_t *out);

#ifdef __cplusplus
}
#endif
