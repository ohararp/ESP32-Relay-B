#include "storage.h"
#include "storage_logic.h"

#include "cores.h"
#include "ds3231.h"
#include "net_wifi.h"
#include "settings.h"
#include "settings_json.h"

#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "driver/temperature_sensor.h"
#include <math.h>
#include <stdlib.h>
#include <time.h>

static const char *TAG = "storage";

#define QUEUE_LEN    64
#define EPOCH_VALID  1700000000u

typedef enum { MSG_ROW, MSG_EVENT, MSG_DAILY, MSG_FLUSH, MSG_CLOSE, MSG_JOB } msg_kind_t;

typedef struct {
    uint8_t  kind;    // msg_kind_t
    bool     urgent;
    uint32_t ticket;  // MSG_FLUSH: answered through s_done_ticket
    union {
        sd_row_t   row;
        sd_event_t event;
        sd_daily_t daily;
        struct { storage_job_t fn; void *arg; } job;
    } u;
} msg_t;

static QueueHandle_t s_queue;

// Owned by the writer task
static sd_row_t  *s_rows;
static sd_event_t s_events[STORAGE_EVENTS_MAX];
static sd_daily_t s_dailies[STORAGE_DAILY_MAX];

// Shared with the tasks that post and that read the status
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static storage_state_t s_state;
static uint32_t s_period_s = 600;
static uint32_t s_last_write;
static uint32_t s_next_ticket;
static volatile uint32_t s_done_ticket;
static volatile bool s_card_low;

// Health values for the log rows (writer task only), refreshed every 10 s.
static temperature_sensor_handle_t s_tsens;
static float s_temp_rtc = NAN, s_temp_chip = NAN;
static int64_t s_health_at;

static void health_refresh(int64_t now)
{
    if (s_health_at && now - s_health_at < 10000000) return;
    s_health_at = now;
    float t;
    s_temp_rtc = (ds3231_present() && ds3231_temperature(&t) == ESP_OK) ? t : NAN;
    s_temp_chip = (s_tsens && temperature_sensor_get_celsius(s_tsens, &t) == ESP_OK) ? t : NAN;
}

// Is the card nearly full? Asked before every write and once a minute.
static void card_space_check(void)
{
    uint64_t total = 0, free_b = 0;
    bool low = sd_log_present() && sd_log_space(&total, &free_b) == ESP_OK &&
               storage_card_low(total, free_b);
    if (low != s_card_low) {
        if (low) {
            ESP_LOGW(TAG, "SD card nearly full (%llu MB free): logging stopped until space is freed",
                     free_b >> 20);
        } else if (sd_log_present()) {
            ESP_LOGI(TAG, "SD card has space again (%llu MB free): logging resumes", free_b >> 20);
        }
    }
    s_card_low = low;
}

// The settings file on the card follows the settings in flash.
static void settings_file_write(void *arg)
{
    if (!sd_log_present()) return;
    settings_outlet_t o;
    settings_cal_t c;
    settings_sched_t sch;
    settings_get_outlet(&o);
    settings_get_cal(&c);
    settings_get_sched(&sch);
    static char text[SETTINGS_JSON_MAX];
    if (settings_json_write(text, sizeof(text), &o, &c, &sch) == 0 ||
        sd_log_write_settings(text) != ESP_OK) {
        ESP_LOGW(TAG, "settings file not written");
    }
}

// Start-up, once the card is mounted: a group with no valid record in flash
// (new outlet, damaged flash) is taken from the settings file. A group that
// has a valid record is never overwritten.
static void settings_file_restore(void)
{
    uint8_t missing = settings_missing_groups();
    const uint8_t ours = (1u << SETTINGS_OUTLET) | (1u << SETTINGS_CAL) | (1u << SETTINGS_SCHED);
    if (!(missing & ours) || !sd_log_present()) return;
    static char text[SETTINGS_JSON_MAX];
    settings_outlet_t o;
    settings_cal_t c;
    settings_sched_t sch;
    settings_get_outlet(&o);
    settings_get_cal(&c);
    settings_get_sched(&sch);
    if (sd_log_read_settings(text, sizeof(text)) != ESP_OK ||
        !settings_json_read(text, &o, &c, &sch)) {
        return; // no file, or not ours: the defaults stand
    }
    if (missing & (1u << SETTINGS_OUTLET)) settings_set_outlet(&o);
    if (missing & (1u << SETTINGS_CAL)) settings_set_cal(&c);
    if (missing & (1u << SETTINGS_SCHED)) settings_set_sched(&sch);
    settings_restored();
    ESP_LOGW(TAG, "settings restored from the SD card (groups 0x%02x had no valid record in flash)",
             missing & ours);
}

static void on_settings_change(settings_group_t group, void *ctx)
{
    if (group != SETTINGS_NET) storage_run(settings_file_write, NULL);
}

static void count_dropped(msg_kind_t kind)
{
    portENTER_CRITICAL(&s_mux);
    if (kind == MSG_ROW) s_state.dropped_rows++;
    else s_state.dropped_events++;
    portEXIT_CRITICAL(&s_mux);
}

// Never waits: a full queue drops the newcomer.
static bool post(const msg_t *m)
{
    if (s_queue && xQueueSend(s_queue, m, 0) == pdTRUE) return true;
    if (m->kind == MSG_ROW || m->kind == MSG_EVENT || m->kind == MSG_DAILY) {
        count_dropped((msg_kind_t)m->kind);
    }
    return false;
}

// Append everything that is waiting, or drop it if there is no card.
static void flush(void)
{
    portENTER_CRITICAL(&s_mux);
    storage_state_t st = s_state;
    portEXIT_CRITICAL(&s_mux);

    uint32_t rows = 0, events = 0, dailies = 0;
    card_space_check();
    if (sd_log_present() && !s_card_low) {
        if (st.rows) rows = (uint32_t)sd_log_append_rows(s_rows, st.rows);
        if (st.events) events = (uint32_t)sd_log_append_events(s_events, st.events);
        for (uint32_t i = 0; i < st.dailies; i++) {
            if (sd_log_append_daily(&s_dailies[i]) == ESP_OK) dailies++;
        }
    }
    bool wrote = rows || events || dailies;
    uint32_t lost = (st.rows - rows) + (st.events - events) + (st.dailies - dailies);
    time_t now = time(NULL);

    portENTER_CRITICAL(&s_mux);
    // Only this task adds to the waiting counts, so they are still st.*.
    storage_flushed(&s_state, rows, events, dailies);
    if (wrote && now > (time_t)EPOCH_VALID) s_last_write = (uint32_t)now;
    portEXIT_CRITICAL(&s_mux);

    if (lost) {
        ESP_LOGW(TAG, "%lu log entries dropped (%s)", (unsigned long)lost,
                 !sd_log_present() ? "no card" : (s_card_low ? "card nearly full" : "write failed"));
    }
}

// Returns true if a write was asked for.
static bool handle(const msg_t *m)
{
    bool room;
    switch ((msg_kind_t)m->kind) {
    case MSG_ROW:
        portENTER_CRITICAL(&s_mux);
        room = storage_take_row(&s_state);
        uint32_t ri = s_state.rows;
        portEXIT_CRITICAL(&s_mux);
        if (room) {
            // The health columns are filled in here, on the system core.
            health_refresh(esp_timer_get_time());
            sd_row_t *row = &s_rows[ri - 1];
            *row = m->u.row;
            row->temp_rtc_c = s_temp_rtc;
            row->temp_chip_c = s_temp_chip;
            row->uptime_s = (uint32_t)(esp_timer_get_time() / 1000000);
            row->rssi_dbm = net_wifi_is_connected() ? (int8_t)net_wifi_rssi() : 0;
        }
        return false;
    case MSG_EVENT:
        portENTER_CRITICAL(&s_mux);
        room = storage_take_event(&s_state);
        uint32_t ei = s_state.events;
        portEXIT_CRITICAL(&s_mux);
        if (room) s_events[ei - 1] = m->u.event;
        return m->urgent;
    case MSG_DAILY:
        portENTER_CRITICAL(&s_mux);
        room = storage_take_daily(&s_state);
        uint32_t di = s_state.dailies;
        portEXIT_CRITICAL(&s_mux);
        if (room) s_dailies[di - 1] = m->u.daily;
        return true; // the day is over: complete its files now
    case MSG_FLUSH:
        flush();
        s_done_ticket = m->ticket;
        return false;
    case MSG_CLOSE:
        flush();
        sd_log_unmount();
        return false;
    case MSG_JOB:
        m->u.job.fn(m->u.job.arg);
        return false;
    }
    return false;
}

static void storage_task(void *arg)
{
    sd_log_poll(); // mount the card that is already in
    settings_file_restore();
    card_space_check();
    int64_t last_s = esp_timer_get_time();
    uint32_t seconds = 0;
    bool was_mounted = sd_log_present();

    for (;;) {
        msg_t m;
        bool asked = false;
        if (xQueueReceive(s_queue, &m, pdMS_TO_TICKS(200)) == pdTRUE) asked = handle(&m);

        // Once a second: card in or out, the period clock, the setting.
        int64_t now = esp_timer_get_time();
        while (now - last_s >= 1000000) {
            last_s += 1000000;
            if (now - last_s > 5000000) last_s = now; // after a long write or reload: do not catch up
            sd_log_poll();
            bool mounted = sd_log_present();
            if (mounted != was_mounted || ++seconds % 60 == 0) card_space_check();
            was_mounted = mounted;
            settings_outlet_t o;
            settings_get_outlet(&o);
            portENTER_CRITICAL(&s_mux);
            s_period_s = storage_period_s(o.log_period_min);
            storage_second(&s_state, s_period_s);
            portEXIT_CRITICAL(&s_mux);
        }

        portENTER_CRITICAL(&s_mux);
        storage_flush_t due = storage_flush_due(&s_state, s_period_s, asked);
        portEXIT_CRITICAL(&s_mux);
        if (due != STORAGE_FLUSH_NONE) flush();
    }
}

void storage_start(void)
{
    if (s_queue) return;
    s_rows = heap_caps_calloc(STORAGE_ROWS_MAX, sizeof(sd_row_t), MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s_rows) s_rows = calloc(STORAGE_ROWS_MAX, sizeof(sd_row_t));
    QueueHandle_t q = xQueueCreate(QUEUE_LEN, sizeof(msg_t));
    if (!s_rows || !q) {
        ESP_LOGE(TAG, "no memory: nothing will be logged to the SD card");
        return;
    }
    s_queue = q;
    temperature_sensor_config_t tcfg = TEMPERATURE_SENSOR_CONFIG_DEFAULT(-10, 80);
    if (temperature_sensor_install(&tcfg, &s_tsens) != ESP_OK ||
        temperature_sensor_enable(s_tsens) != ESP_OK) {
        s_tsens = NULL; // the column stays empty
    }
    settings_on_change(on_settings_change, NULL);
    // System core, below the buttons and the display: a card write can take a while.
    if (xTaskCreatePinnedToCore(storage_task, "storage", 6144, NULL, 2, NULL, CORE_SYSTEM) != pdPASS) {
        ESP_LOGE(TAG, "task not started: nothing will be logged to the SD card");
        s_queue = NULL;
    }
}

bool storage_post_row(const meter_rec_t *rec, float freq_hz)
{
    msg_t m = { .kind = MSG_ROW };
    m.u.row.rec = *rec;
    m.u.row.freq_hz = freq_hz;
    return post(&m);
}

bool storage_post_event(uint32_t epoch, bool on, const char *source, bool urgent)
{
    msg_t m = { .kind = MSG_EVENT, .urgent = urgent };
    m.u.event.epoch = epoch;
    m.u.event.on = on;
    m.u.event.source = source;
    return post(&m);
}

bool storage_post_daily(const sd_daily_t *day)
{
    msg_t m = { .kind = MSG_DAILY };
    m.u.daily = *day;
    return post(&m);
}

bool storage_flush(uint32_t wait_ms)
{
    if (!s_queue) return false;
    portENTER_CRITICAL(&s_mux);
    uint32_t ticket = ++s_next_ticket;
    portEXIT_CRITICAL(&s_mux);
    msg_t m = { .kind = MSG_FLUSH, .ticket = ticket };
    if (!post(&m)) return false;
    // Tickets are answered in order, so "mine or a later one" means mine is done.
    for (uint32_t waited = 0; waited < wait_ms; waited += 20) {
        if ((int32_t)(s_done_ticket - ticket) >= 0) return true;
        vTaskDelay(pdMS_TO_TICKS(20));
    }
    return (int32_t)(s_done_ticket - ticket) >= 0;
}

void storage_close_card(void)
{
    msg_t m = { .kind = MSG_CLOSE };
    if (!post(&m)) sd_log_unmount(); // writer not running: close it here
}

bool storage_run(storage_job_t fn, void *arg)
{
    if (!fn) return false;
    msg_t m = { .kind = MSG_JOB };
    m.u.job.fn = fn;
    m.u.job.arg = arg;
    return post(&m);
}

void storage_get_status(storage_status_t *out)
{
    portENTER_CRITICAL(&s_mux);
    out->running = s_queue != NULL;
    out->period_s = s_period_s;
    out->rows_waiting = s_state.rows;
    out->events_waiting = s_state.events + s_state.dailies;
    out->dropped_rows = s_state.dropped_rows;
    out->dropped_events = s_state.dropped_events;
    out->writes = s_state.writes;
    out->last_write = s_last_write;
    portEXIT_CRITICAL(&s_mux);
    out->card_low = s_card_low;
}
