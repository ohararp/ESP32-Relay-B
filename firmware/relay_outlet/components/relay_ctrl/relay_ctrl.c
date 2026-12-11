#include "relay_ctrl.h"
#include "cores.h"
#include "settings.h"
#include "zcd.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/gptimer.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include <stdint.h>
#include <string.h>
#include <time.h>

static const char *TAG = "relay";

#define MIN_TOGGLE_US   1000000  // contact protection: at most one switch per second
#define ZC_MARGIN_US    300      // time needed to arm the timer
#define EVENT_RING      1024
#define MAX_LISTENERS   6
#define EPOCH_VALID     1700000000u

// Crash-loop hold: if the firmware keeps restarting on its own (crash,
// watchdog, brown-out), the power-on setting would close the relay again on
// every start and switch the load every few seconds. After CRASH_LIMIT such
// restarts in a row the relay stays open until someone switches it. The count
// lives in memory that survives a restart but not a power cut, and is cleared
// once the firmware has run for CRASH_CLEAR_US.
#define CRASH_MAGIC     0x524c5943u
#define CRASH_LIMIT     3
#define CRASH_CLEAR_US  (5 * 60 * 1000000LL)

static RTC_NOINIT_ATTR uint32_t s_crash_magic;
static RTC_NOINIT_ATTR uint32_t s_crash_count;
static esp_timer_handle_t s_crash_timer;

static DRAM_ATTR int s_gpio = -1;
static DRAM_ATTR volatile int s_timer_level; // level the timer callback will drive
// One-shot hardware timer for the timed edge. It has its own interrupt, bound
// to the power core, so nothing on the system core (Wi-Fi, the esp_timer
// callbacks of other code) can delay the switch.
static gptimer_handle_t s_timer;   // NULL = not available: switch untimed
static bool s_timer_running;       // started and not stopped yet. Guarded by s_lock.
static int s_timer_core = -1;
static SemaphoreHandle_t s_lock;

static bool s_on;
static bool s_tripped;
static bool s_zc_synced;
static relay_src_t s_src = RELAY_SRC_BOOT;
static uint32_t s_since_epoch;
static int64_t s_last_switch_us = -MIN_TOGGLE_US;
static uint32_t s_switch_count;

static relay_event_t *s_events;
static size_t s_ev_head, s_ev_count;

static struct { relay_change_cb_t cb; void *ctx; } s_listeners[MAX_LISTENERS];
static int s_n_listeners;

static const char *const SRC_NAMES[RELAY_SRC_COUNT] = {
    "boot", "button", "web", "mqtt", "schedule", "timer", "overload",
};

const char *relay_src_str(relay_src_t src)
{
    return src < RELAY_SRC_COUNT ? SRC_NAMES[src] : "?";
}

relay_src_t relay_src_parse(const char *name)
{
    for (int i = 0; i < RELAY_SRC_COUNT; i++) {
        if (strcmp(name, SRC_NAMES[i]) == 0) return (relay_src_t)i;
    }
    return RELAY_SRC_BOOT;
}

// Runs in the timer interrupt on the power core: drive the pin at the computed instant.
static bool IRAM_ATTR timer_cb(gptimer_handle_t timer, const gptimer_alarm_event_data_t *ev, void *ctx)
{
    gpio_set_level(s_gpio, s_timer_level);
    return false; // no task to wake
}

// Called on the power core: the timer's interrupt belongs to the core that registers the callback.
static esp_err_t timer_setup(void *arg)
{
    const gptimer_config_t cfg = {
        .clk_src = GPTIMER_CLK_SRC_DEFAULT,
        .direction = GPTIMER_COUNT_UP,
        .resolution_hz = 1000000, // 1 us per count
        .intr_priority = 3,       // as the meter and zero-cross inputs
    };
    gptimer_handle_t t = NULL;
    esp_err_t err = gptimer_new_timer(&cfg, &t);
    if (err != ESP_OK) return err;
    const gptimer_event_callbacks_t cbs = { .on_alarm = timer_cb };
    err = gptimer_register_event_callbacks(t, &cbs, NULL);
    if (err == ESP_OK) err = gptimer_enable(t);
    if (err != ESP_OK) {
        gptimer_del_timer(t);
        return err;
    }
    s_timer_core = xPortGetCoreID();
    s_timer = t;
    return ESP_OK;
}

// Cancel a timed switch that has not fired yet. Caller holds s_lock.
static void timer_cancel(void)
{
    if (s_timer && s_timer_running) gptimer_stop(s_timer);
    s_timer_running = false;
}

// Fire timer_cb once, delay_us from now. Caller holds s_lock.
static esp_err_t timer_fire_in(uint64_t delay_us)
{
    if (!s_timer) return ESP_ERR_INVALID_STATE;
    const gptimer_alarm_config_t alarm = { .alarm_count = delay_us }; // no reload: one shot
    esp_err_t err = gptimer_set_raw_count(s_timer, 0);
    if (err == ESP_OK) err = gptimer_set_alarm_action(s_timer, &alarm);
    if (err == ESP_OK) err = gptimer_start(s_timer);
    s_timer_running = err == ESP_OK;
    return err;
}

static void ring_push(const relay_event_t *ev)
{
    if (!s_events) return;
    s_events[s_ev_head] = *ev;
    s_ev_head = (s_ev_head + 1) % EVENT_RING;
    if (s_ev_count < EVENT_RING) s_ev_count++;
}

static uint32_t now_epoch(void)
{
    time_t t = time(NULL);
    return t > (time_t)EPOCH_VALID ? (uint32_t)t : 0;
}

// Drive the pin, at a zero crossing when possible. Caller holds s_lock.
static void drive(bool on)
{
    settings_outlet_t o;
    settings_get_outlet(&o);
    timer_cancel();

    uint32_t lead = on ? o.zc_lead_on_us : o.zc_lead_off_us;
    int64_t now = esp_timer_get_time();
    int64_t cross = (o.zc_enable && s_timer) ? zcd_next_crossing(now + lead + ZC_MARGIN_US) : -1;
    if (cross < 0) {
        gpio_set_level(s_gpio, on);
        s_zc_synced = false;
        return;
    }
    s_timer_level = on;
    int64_t delay = cross - lead - esp_timer_get_time();
    if (delay < 50) delay = 50;
    if (timer_fire_in((uint64_t)delay) != ESP_OK) {
        gpio_set_level(s_gpio, on);
        s_zc_synced = false;
        return;
    }
    s_zc_synced = true;
}

// Switch and record. Caller holds s_lock. Returns the event for the listeners.
static relay_event_t do_switch(bool on, relay_src_t src)
{
    drive(on);
    s_on = on;
    s_src = src;
    s_last_switch_us = esp_timer_get_time();
    s_since_epoch = now_epoch();
    s_switch_count++;
    relay_event_t ev = { .epoch = s_since_epoch, .on = on, .src = (uint8_t)src };
    if (ev.epoch) ring_push(&ev);
    ESP_LOGI(TAG, "%s (%s%s)", on ? "ON" : "off", relay_src_str(src),
             s_zc_synced ? ", zero-cross" : "");
    return ev;
}

static void after_switch(const relay_event_t *ev)
{
    settings_set_relay_last(ev->on);
    for (int i = 0; i < s_n_listeners; i++) s_listeners[i].cb(ev, s_listeners[i].ctx);
}

static bool abnormal_reset(esp_reset_reason_t why)
{
    return why == ESP_RST_PANIC || why == ESP_RST_INT_WDT || why == ESP_RST_TASK_WDT ||
           why == ESP_RST_WDT || why == ESP_RST_BROWNOUT;
}

static void crash_clear_cb(void *arg)
{
    s_crash_count = 0;
}

// Count restarts the firmware did not ask for. True once there are too many in a row.
static bool crash_loop(esp_reset_reason_t why)
{
    if (s_crash_magic != CRASH_MAGIC || !abnormal_reset(why)) {
        s_crash_magic = CRASH_MAGIC;
        s_crash_count = 0;
    } else if (s_crash_count < UINT32_MAX) {
        s_crash_count++;
    }
    const esp_timer_create_args_t targs = { .callback = crash_clear_cb, .name = "relay_crash" };
    if (esp_timer_create(&targs, &s_crash_timer) == ESP_OK) {
        esp_timer_start_once(s_crash_timer, CRASH_CLEAR_US);
    }
    return s_crash_count >= CRASH_LIMIT;
}

esp_err_t relay_ctrl_init(int gpio)
{
    s_gpio = gpio;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << gpio,
        .mode = GPIO_MODE_OUTPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
    };
    esp_err_t err = gpio_config(&io);
    gpio_set_level(gpio, 0);
    return err;
}

void relay_ctrl_start(void)
{
    s_lock = xSemaphoreCreateMutex();
    s_events = heap_caps_calloc(EVENT_RING, sizeof(relay_event_t),
                                MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (!s_events) s_events = calloc(EVENT_RING, sizeof(relay_event_t));

    esp_err_t terr = cores_run_on(CORE_POWER, timer_setup, NULL);
    if (terr != ESP_OK) {
        // The relay still works; it is switched at once instead of at a zero crossing.
        ESP_LOGE(TAG, "relay timer: %s. Switching will not be timed.", esp_err_to_name(terr));
    } else {
        ESP_LOGI(TAG, "relay timer on core %d", s_timer_core);
    }

    settings_outlet_t o;
    settings_get_outlet(&o);
    // After a software restart (firmware upload, settings change) the relay
    // returns to its previous state whatever the power-on setting says.
    esp_reset_reason_t why = esp_reset_reason();
    bool soft = why == ESP_RST_SW;
    bool on = soft ? settings_get_relay_last()
                   : (o.power_on == POWER_ON_ON ||
                      (o.power_on == POWER_ON_RESTORE && settings_get_relay_last()));
    if (crash_loop(why) && on) {
        ESP_LOGE(TAG, "restarted %lu times in a row without being asked to: relay stays off",
                 (unsigned long)s_crash_count);
        on = false;
    }
    if (on) {
        // Give the zero-cross tracker time to lock (8 half-cycles) before closing.
        for (int i = 0; i < 20 && !zcd_mains_present(); i++) vTaskDelay(pdMS_TO_TICKS(10));
        xSemaphoreTake(s_lock, portMAX_DELAY);
        relay_event_t ev = do_switch(true, RELAY_SRC_BOOT);
        xSemaphoreGive(s_lock);
        after_switch(&ev);
    }
}

esp_err_t relay_ctrl_request(bool on, relay_src_t src)
{
    if (!s_lock) return ESP_ERR_INVALID_STATE;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (on && s_tripped) {
        xSemaphoreGive(s_lock);
        return ESP_ERR_INVALID_STATE;
    }
    if (on == s_on) {
        xSemaphoreGive(s_lock);
        return ESP_OK;
    }
    if (esp_timer_get_time() - s_last_switch_us < MIN_TOGGLE_US) {
        xSemaphoreGive(s_lock);
        return ESP_ERR_NOT_FINISHED;
    }
    relay_event_t ev = do_switch(on, src);
    xSemaphoreGive(s_lock);
    after_switch(&ev);
    return ESP_OK;
}

esp_err_t relay_ctrl_toggle(relay_src_t src)
{
    return relay_ctrl_request(!relay_ctrl_is_on(), src);
}

bool relay_ctrl_is_on(void) { return s_on; }

int relay_ctrl_timer_core(void) { return s_timer_core; }

void relay_ctrl_get_status(relay_status_t *out)
{
    memset(out, 0, sizeof(*out));
    if (!s_lock) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    out->on = s_on;
    out->tripped = s_tripped;
    out->zc_synced = s_zc_synced;
    out->src = s_src;
    out->since_epoch = s_since_epoch;
    out->since_s = (uint32_t)((esp_timer_get_time() - s_last_switch_us) / 1000000);
    out->switch_count = s_switch_count;
    xSemaphoreGive(s_lock);
}

void relay_ctrl_trip(void)
{
    if (!s_lock) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_tripped = true;
    bool was_on = s_on;
    relay_event_t ev = {0};
    if (was_on) ev = do_switch(false, RELAY_SRC_OVERLOAD); // ignores the 1 s limit
    xSemaphoreGive(s_lock);
    ESP_LOGW(TAG, "overload trip");
    if (was_on) after_switch(&ev);
}

void relay_ctrl_clear_trip(void)
{
    if (!s_lock) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_tripped = false;
    xSemaphoreGive(s_lock);
}

void relay_ctrl_on_change(relay_change_cb_t cb, void *ctx)
{
    if (!cb || s_n_listeners >= MAX_LISTENERS) return;
    s_listeners[s_n_listeners].cb = cb;
    s_listeners[s_n_listeners].ctx = ctx;
    s_n_listeners++;
}

void relay_ctrl_seed_event(const relay_event_t *ev)
{
    if (!s_lock || !ev->epoch) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    ring_push(ev);
    xSemaphoreGive(s_lock);
}

size_t relay_ctrl_events_since(uint32_t since, relay_event_t *out, size_t max, bool *on_at_since)
{
    size_t n = 0;
    bool state = false;
    if (!s_lock || !s_events) {
        if (on_at_since) *on_at_since = false;
        return 0;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    size_t start = (s_ev_head + EVENT_RING - s_ev_count) % EVENT_RING;
    for (size_t i = 0; i < s_ev_count; i++) {
        const relay_event_t *e = &s_events[(start + i) % EVENT_RING];
        if (e->epoch <= since) {
            state = e->on;
        } else if (n < max) {
            out[n++] = *e;
        }
    }
    xSemaphoreGive(s_lock);
    if (on_at_since) *on_at_since = state;
    return n;
}
