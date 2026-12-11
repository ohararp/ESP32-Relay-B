#include "storage.h"
#include "storage_logic.h"

#include "cores.h"
#include "settings.h"

#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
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
    if (sd_log_present()) {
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
                 sd_log_present() ? "write failed: card full?" : "no card");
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
        if (room) s_rows[ri - 1] = m->u.row;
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
    int64_t last_s = esp_timer_get_time();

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
}
