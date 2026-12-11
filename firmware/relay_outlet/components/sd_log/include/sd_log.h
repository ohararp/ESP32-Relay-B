// microSD card logs (FAT, SPI). Everything lives in /sdcard/logs:
//
//   YYYY-MM-DD.csv  one file per local day: the meter samples
//   daily.csv       one line per finished day: energy, cost, relay-on minutes
//   events.csv      every relay switch with its source
//
// The card can be removed at any time: the card-detect switch is polled and
// the card is mounted / unmounted automatically. sd_log_unmount() (button C)
// lets the user close the card cleanly first.
//
// Only the storage writer task (components/storage) writes and mounts; the
// rest of the firmware posts to it and reads through the functions below.
#pragma once

#include "esp_err.h"
#include "live_buf.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    int mosi, miso, sck, cs;
    int cd;               // card detect, low = card present
    int max_freq_khz;
} sd_log_config_t;

typedef struct {
    uint32_t ymd;         // local date, yyyymmdd
    float    energy_kwh;
    float    cost;
    uint32_t on_minutes;
} sd_daily_t;

typedef struct {
    meter_rec_t rec;
    float       freq_hz;
    // Health columns, at the end of each row so a log explains a restart or a
    // network dropout by itself. NAN / 0 = not available: the field is left empty.
    float       temp_rtc_c;   // board temperature from the clock chip
    float       temp_chip_c;  // ESP32-S3 internal sensor
    uint32_t    uptime_s;
    int8_t      rssi_dbm;     // 0 = not connected
} sd_row_t;

typedef struct {
    uint32_t    epoch;
    bool        on;
    const char *source;
} sd_event_t;

typedef void (*sd_file_cb)(void *ctx, const char *name, uint32_t size);
typedef void (*sd_event_cb)(void *ctx, uint32_t epoch, bool on, const char *source);

void      sd_log_init(const sd_log_config_t *cfg);
bool      sd_log_card_detected(void);
bool      sd_log_present(void);            // mounted
esp_err_t sd_log_mount(void);
esp_err_t sd_log_unmount(void);            // stays unmounted until the card is re-inserted

// Call about once a second: mounts a newly inserted card, unmounts a removed one.
void      sd_log_poll(void);

// Append samples (oldest first) to their day files; a file is created with a
// header line. Each file is opened and closed once, so a batch is one write
// to the card per day it touches. Returns the number of rows written.
size_t    sd_log_append_rows(const sd_row_t *rows, size_t n);
// Append relay switches to events.csv in one go. Returns the number written.
size_t    sd_log_append_events(const sd_event_t *events, size_t n);
esp_err_t sd_log_append_daily(const sd_daily_t *day);

// Samples with start <= epoch < end from the day files, oldest first.
esp_err_t sd_log_query_range(uint32_t start, uint32_t end, live_rec_cb cb, void *ctx);

// Relay events from the tail of events.csv, oldest first.
esp_err_t sd_log_read_events(sd_event_cb cb, void *ctx);

// The last `max` lines of daily.csv, oldest first. Returns the number read.
size_t    sd_log_daily_tail(sd_daily_t *out, size_t max);

esp_err_t sd_log_list_files(sd_file_cb cb, void *ctx);
// Validate a bare "*.csv" file name and build its path. False if not acceptable.
bool      sd_log_resolve(const char *name, char *path_out, size_t out_len);
esp_err_t sd_log_delete(const char *name);

// The settings file, /logs/settings.json. Write replaces it; read returns the
// text NUL-terminated (ESP_ERR_NOT_FOUND if there is none, ESP_ERR_INVALID_SIZE
// if it does not fit).
esp_err_t sd_log_write_settings(const char *text);
esp_err_t sd_log_read_settings(char *buf, size_t len);
esp_err_t sd_log_space(uint64_t *total_bytes, uint64_t *free_bytes);

#ifdef __cplusplus
}
#endif
