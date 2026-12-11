#include "sd_log.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "driver/sdspi_host.h"
#include "driver/spi_common.h"
#include "driver/gpio.h"
#include "esp_vfs_fat.h"
#include "sdmmc_cmd.h"
#include "esp_log.h"

#include <dirent.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static const char *TAG = "sd_log";
static const char *MOUNT = "/sdcard";
static const char *LOGDIR = "/sdcard/logs";
static const char *DAILY = "/sdcard/logs/daily.csv";
static const char *EVENTS = "/sdcard/logs/events.csv";
static const char *SETTINGS_FILE = "/sdcard/logs/settings.json";

#define ROW_HEADER_OLD "epoch,iso8601,relay,power_w,voltage_v,current_a,pf,energy_kwh,freq_hz\n"
#define ROW_HEADER     "epoch,iso8601,relay,power_w,voltage_v,current_a,pf,energy_kwh,freq_hz," \
                       "temp_rtc_c,temp_chip_c,uptime_s,rssi_dbm\n"

#define TAIL_BYTES     (64 * 1024) // how much of events.csv / daily.csv is read back
#define MOUNT_RETRY_S  10

static sd_log_config_t s_cfg;
static sdmmc_card_t *s_card;
static int s_host_slot = -1;
static bool s_mounted;
static bool s_user_unmounted;  // closed by the user: do not remount until re-inserted
static int s_retry_s;
static SemaphoreHandle_t s_lock; // recursive: guards mount state and file writes

#define LOCK()   xSemaphoreTakeRecursive(s_lock, portMAX_DELAY)
#define UNLOCK() xSemaphoreGiveRecursive(s_lock)

void sd_log_init(const sd_log_config_t *cfg)
{
    s_cfg = *cfg;
    s_lock = xSemaphoreCreateRecursiveMutex();
    gpio_config_t cd = {
        .pin_bit_mask = 1ULL << s_cfg.cd,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&cd);
}

bool sd_log_card_detected(void)
{
    // TF-PUSH socket: CD is pulled low when a card is seated.
    return gpio_get_level(s_cfg.cd) == 0;
}

bool sd_log_present(void) { return s_mounted; }

esp_err_t sd_log_mount(void)
{
    LOCK();
    if (s_mounted) {
        UNLOCK();
        return ESP_OK;
    }
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    host.max_freq_khz = s_cfg.max_freq_khz;
    s_host_slot = host.slot;

    spi_bus_config_t bus = {
        .mosi_io_num = s_cfg.mosi,
        .miso_io_num = s_cfg.miso,
        .sclk_io_num = s_cfg.sck,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 4000,
    };
    esp_err_t err = spi_bus_initialize(host.slot, &bus, SDSPI_DEFAULT_DMA);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "spi_bus_initialize failed: %s", esp_err_to_name(err));
        UNLOCK();
        return err;
    }

    sdspi_device_config_t slot = SDSPI_DEVICE_CONFIG_DEFAULT();
    slot.gpio_cs = s_cfg.cs;
    slot.gpio_cd = SDSPI_SLOT_NO_CD; // polled in sd_log_poll()
    slot.host_id = host.slot;

    esp_vfs_fat_mount_config_t mcfg = {
        .format_if_mount_failed = false,
        .max_files = 5,
        .allocation_unit_size = 16 * 1024,
        .disk_status_check_enable = true,
    };

    err = esp_vfs_fat_sdspi_mount(MOUNT, &host, &slot, &mcfg, &s_card);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "mount failed (%s): is the card formatted FAT32?", esp_err_to_name(err));
        spi_bus_free(host.slot);
        s_host_slot = -1;
        UNLOCK();
        return err;
    }
    if (mkdir(LOGDIR, 0775) != 0 && errno != EEXIST) {
        ESP_LOGW(TAG, "mkdir %s failed: %d", LOGDIR, errno);
    }
    s_mounted = true;
    s_user_unmounted = false;
    ESP_LOGI(TAG, "SD mounted (%llu MB)",
             ((uint64_t)s_card->csd.capacity * s_card->csd.sector_size) >> 20);
    UNLOCK();
    return ESP_OK;
}

static esp_err_t do_unmount(void)
{
    if (!s_mounted) return ESP_OK;
    esp_err_t err = esp_vfs_fat_sdcard_unmount(MOUNT, s_card);
    if (s_host_slot >= 0) {
        spi_bus_free(s_host_slot);
        s_host_slot = -1;
    }
    s_mounted = false;
    s_card = NULL;
    ESP_LOGI(TAG, "SD unmounted");
    return err;
}

esp_err_t sd_log_unmount(void)
{
    LOCK();
    esp_err_t err = do_unmount();
    s_user_unmounted = true;
    UNLOCK();
    return err;
}

void sd_log_poll(void)
{
    LOCK();
    bool card = sd_log_card_detected();
    if (!card) {
        s_user_unmounted = false; // removed: the next card is mounted again
        s_retry_s = 0;
        if (s_mounted) {
            ESP_LOGW(TAG, "card removed");
            do_unmount();
        }
    } else if (!s_mounted && !s_user_unmounted) {
        if (s_retry_s > 0) {
            s_retry_s--;
        } else if (sd_log_mount() != ESP_OK) {
            s_retry_s = MOUNT_RETRY_S;
        }
    }
    UNLOCK();
}

// ---------------------------------------------------------------------------
// Writing
// ---------------------------------------------------------------------------
static void iso8601(uint32_t epoch, char *buf, size_t len)
{
    time_t t = (time_t)epoch;
    struct tm lt;
    localtime_r(&t, &lt);
    strftime(buf, len, "%Y-%m-%dT%H:%M:%S%z", &lt);
}

static void day_path(time_t t, char *path, size_t len)
{
    struct tm lt;
    localtime_r(&t, &lt);
    char day[16];
    strftime(day, sizeof(day), "%Y-%m-%d", &lt);
    snprintf(path, len, "%s/%s.csv", LOGDIR, day);
}

// Open for append; write `header` first if the file is new.
static FILE *open_append(const char *path, const char *header)
{
    struct stat st;
    bool is_new = stat(path, &st) != 0 || st.st_size == 0;
    FILE *f = fopen(path, "a");
    if (f && is_new) fputs(header, f);
    return f;
}

// Does this day file have the health columns? A file started by an older
// firmware keeps its old columns to its end; a new file gets the new header.
static bool day_file_has_health(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) return true; // new file
    char head[160];
    bool health = true;
    if (fgets(head, sizeof(head), f)) health = strstr(head, "uptime_s") != NULL;
    fclose(f);
    return health;
}

size_t sd_log_append_rows(const sd_row_t *rows, size_t n)
{
    LOCK();
    if (!s_mounted) {
        UNLOCK();
        return 0;
    }
    size_t written = 0, i = 0;
    while (i < n) {
        // One open and close per day file: rows of the same day follow each other.
        char path[64];
        day_path((time_t)rows[i].rec.epoch, path, sizeof(path));
        bool health = day_file_has_health(path);
        FILE *f = open_append(path, health ? ROW_HEADER : ROW_HEADER_OLD);
        size_t first = i, ok = 0;
        for (; i < n; i++) {
            const meter_rec_t *rec = &rows[i].rec;
            char p2[64], iso[32];
            day_path((time_t)rec->epoch, p2, sizeof(p2));
            if (strcmp(p2, path) != 0) break; // next day: next file
            if (!f) continue;                 // could not open: this day's rows are lost
            iso8601(rec->epoch, iso, sizeof(iso));
            int c = fprintf(f, "%lu,%s,%d,%.1f,%.1f,%.3f,%.2f,%.3f,%.2f",
                            (unsigned long)rec->epoch, iso, (rec->flags & METER_REC_RELAY_ON) ? 1 : 0,
                            rec->power_dw / 10.0, rec->volt_dv / 10.0, rec->curr_ma / 1000.0,
                            rec->pf_pct / 100.0, rec->energy_wh / 1000.0, rows[i].freq_hz);
            if (c > 0 && health) {
                char t1[12] = "", t2[12] = "", rs[8] = "";
                if (!isnan(rows[i].temp_rtc_c)) snprintf(t1, sizeof(t1), "%.1f", rows[i].temp_rtc_c);
                if (!isnan(rows[i].temp_chip_c)) snprintf(t2, sizeof(t2), "%.1f", rows[i].temp_chip_c);
                if (rows[i].rssi_dbm != 0) snprintf(rs, sizeof(rs), "%d", rows[i].rssi_dbm);
                c = fprintf(f, ",%s,%s,%lu,%s", t1, t2, (unsigned long)rows[i].uptime_s, rs);
            }
            if (c > 0 && fputc('\n', f) != EOF) ok++;
        }
        // A failed close (card full, card pulled) loses what this file was given.
        if (f && fclose(f) == 0) written += ok;
        else if (i > first) ESP_LOGW(TAG, "day file write failed: %s", path);
    }
    UNLOCK();
    return written;
}

size_t sd_log_append_events(const sd_event_t *events, size_t n)
{
    LOCK();
    if (!s_mounted || n == 0) {
        UNLOCK();
        return 0;
    }
    size_t ok = 0;
    FILE *f = open_append(EVENTS, "epoch,iso8601,relay,source\n");
    if (f) {
        for (size_t i = 0; i < n; i++) {
            char iso[32];
            iso8601(events[i].epoch, iso, sizeof(iso));
            int c = fprintf(f, "%lu,%s,%d,%s\n", (unsigned long)events[i].epoch, iso,
                            events[i].on ? 1 : 0, events[i].source ? events[i].source : "?");
            if (c > 0) ok++;
        }
        if (fclose(f) != 0) ok = 0;
    }
    UNLOCK();
    return ok;
}

esp_err_t sd_log_append_daily(const sd_daily_t *day)
{
    LOCK();
    if (!s_mounted) {
        UNLOCK();
        return ESP_ERR_INVALID_STATE;
    }
    FILE *f = open_append(DAILY, "date,energy_kwh,cost,on_minutes\n");
    esp_err_t err = ESP_FAIL;
    if (f) {
        int n = fprintf(f, "%04lu-%02lu-%02lu,%.3f,%.2f,%lu\n",
                        (unsigned long)(day->ymd / 10000), (unsigned long)(day->ymd / 100 % 100),
                        (unsigned long)(day->ymd % 100), day->energy_kwh, day->cost,
                        (unsigned long)day->on_minutes);
        if (fclose(f) == 0 && n > 0) err = ESP_OK;
    }
    UNLOCK();
    return err;
}

// ---------------------------------------------------------------------------
// Reading
// ---------------------------------------------------------------------------
// Split a CSV line in place into up to `max` fields (empty fields allowed).
static int split_csv(char *line, char **fields, int max)
{
    int n = 0;
    char *p = line;
    while (n < max) {
        fields[n++] = p;
        char *c = strchr(p, ',');
        if (!c) break;
        *c = 0;
        p = c + 1;
    }
    return n;
}

esp_err_t sd_log_query_range(uint32_t start, uint32_t end, live_rec_cb cb, void *ctx)
{
    if (!s_mounted || !cb || end <= start) return ESP_ERR_INVALID_STATE;

    // Walk the local days from the one holding `start` to the one holding `end - 1`.
    // Stepping from local noon keeps the walk right across daylight-saving changes.
    time_t t = (time_t)start;
    struct tm lt;
    localtime_r(&t, &lt);
    lt.tm_hour = 12;
    lt.tm_min = lt.tm_sec = 0;
    lt.tm_isdst = -1;
    time_t noon = mktime(&lt);

    char line[160];
    for (int guard = 0; guard < 400; guard++, noon += 86400) {
        if (noon - 12 * 3600 - 7200 > (time_t)end) break; // this day starts after the range
        char path[64];
        day_path(noon, path, sizeof(path));
        FILE *f = fopen(path, "r");
        if (!f) continue;
        while (fgets(line, sizeof(line), f)) {
            if (line[0] < '0' || line[0] > '9') continue; // header
            char *fld[9];
            if (split_csv(line, fld, 9) < 8) continue;
            uint32_t epoch = (uint32_t)strtoul(fld[0], NULL, 10);
            if (epoch < start || epoch >= end) continue;
            meter_rec_t r = meter_rec_make(epoch, strtof(fld[3], NULL), strtof(fld[4], NULL),
                                           strtof(fld[5], NULL), strtof(fld[6], NULL),
                                           strtod(fld[7], NULL), atoi(fld[2]));
            cb(ctx, &r);
        }
        fclose(f);
    }
    return ESP_OK;
}

// Open a file positioned TAIL_BYTES before its end, at the start of a line.
static FILE *open_tail(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) return NULL;
    struct stat st;
    if (stat(path, &st) == 0 && st.st_size > TAIL_BYTES) {
        fseek(f, st.st_size - TAIL_BYTES, SEEK_SET);
        char skip[160];
        fgets(skip, sizeof(skip), f); // discard the partial line
    }
    return f;
}

esp_err_t sd_log_read_events(sd_event_cb cb, void *ctx)
{
    if (!s_mounted || !cb) return ESP_ERR_INVALID_STATE;
    FILE *f = open_tail(EVENTS);
    if (!f) return ESP_ERR_NOT_FOUND;
    char line[160];
    while (fgets(line, sizeof(line), f)) {
        if (line[0] < '0' || line[0] > '9') continue;
        line[strcspn(line, "\r\n")] = 0;
        char *fld[4];
        if (split_csv(line, fld, 4) < 4) continue;
        cb(ctx, (uint32_t)strtoul(fld[0], NULL, 10), atoi(fld[2]) != 0, fld[3]);
    }
    fclose(f);
    return ESP_OK;
}

size_t sd_log_daily_tail(sd_daily_t *out, size_t max)
{
    if (!s_mounted || !out || !max) return 0;
    FILE *f = open_tail(DAILY);
    if (!f) return 0;
    size_t n = 0;
    char line[96];
    while (fgets(line, sizeof(line), f)) {
        int y, m, d;
        float kwh, cost;
        unsigned long on_min;
        if (sscanf(line, "%d-%d-%d,%f,%f,%lu", &y, &m, &d, &kwh, &cost, &on_min) != 6) continue;
        sd_daily_t day = { .ymd = (uint32_t)(y * 10000 + m * 100 + d), .energy_kwh = kwh,
                           .cost = cost, .on_minutes = (uint32_t)on_min };
        if (n == max) { // keep the newest `max`
            memmove(out, out + 1, (max - 1) * sizeof(*out));
            n--;
        }
        out[n++] = day;
    }
    fclose(f);
    return n;
}

// ---------------------------------------------------------------------------
// Files
// ---------------------------------------------------------------------------
esp_err_t sd_log_list_files(sd_file_cb cb, void *ctx)
{
    if (!s_mounted) return ESP_ERR_INVALID_STATE;
    DIR *d = opendir(LOGDIR);
    if (!d) return ESP_ERR_NOT_FOUND;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        size_t len = strlen(e->d_name);
        if (len < 4 || strcmp(e->d_name + len - 4, ".csv") != 0) continue;
        char path[300];
        snprintf(path, sizeof(path), "%s/%s", LOGDIR, e->d_name);
        struct stat st;
        uint32_t sz = (stat(path, &st) == 0) ? (uint32_t)st.st_size : 0;
        if (cb) cb(ctx, e->d_name, sz);
    }
    closedir(d);
    return ESP_OK;
}

bool sd_log_resolve(const char *name, char *path_out, size_t out_len)
{
    if (!name || !name[0]) return false;
    size_t len = strlen(name);
    if (len < 4 || len > 100 || strcmp(name + len - 4, ".csv") != 0) return false;
    // Bare file name only: no path separators or parent references.
    if (strchr(name, '/') || strchr(name, '\\') || strstr(name, "..")) return false;
    snprintf(path_out, out_len, "%s/%s", LOGDIR, name);
    return true;
}

esp_err_t sd_log_delete(const char *name)
{
    char path[160];
    if (!sd_log_resolve(name, path, sizeof(path))) return ESP_ERR_INVALID_ARG;
    LOCK();
    esp_err_t err = !s_mounted ? ESP_ERR_INVALID_STATE
                  : (unlink(path) == 0 ? ESP_OK : ESP_ERR_NOT_FOUND);
    UNLOCK();
    return err;
}

esp_err_t sd_log_space(uint64_t *total_bytes, uint64_t *free_bytes)
{
    if (total_bytes) *total_bytes = 0;
    if (free_bytes) *free_bytes = 0;
    if (!s_mounted) return ESP_ERR_INVALID_STATE;
    return esp_vfs_fat_info(MOUNT, total_bytes, free_bytes);
}

esp_err_t sd_log_write_settings(const char *text)
{
    LOCK();
    esp_err_t err = ESP_ERR_INVALID_STATE;
    if (s_mounted) {
        FILE *f = fopen(SETTINGS_FILE, "w");
        err = ESP_FAIL;
        if (f) {
            bool ok = fputs(text, f) >= 0;
            if (fclose(f) == 0 && ok) err = ESP_OK;
        }
    }
    UNLOCK();
    return err;
}

esp_err_t sd_log_read_settings(char *buf, size_t len)
{
    if (!len) return ESP_ERR_INVALID_SIZE;
    buf[0] = 0;
    if (!s_mounted) return ESP_ERR_INVALID_STATE;
    FILE *f = fopen(SETTINGS_FILE, "r");
    if (!f) return ESP_ERR_NOT_FOUND;
    size_t n = fread(buf, 1, len, f);
    fclose(f);
    if (n >= len) {
        buf[0] = 0;
        return ESP_ERR_INVALID_SIZE;
    }
    buf[n] = 0;
    return ESP_OK;
}
