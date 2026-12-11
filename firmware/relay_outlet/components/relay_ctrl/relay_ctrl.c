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
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include <stdint.h>
#include <string.h>
#include <time.h>

static const char *TAG = "relay";

#define ZC_MARGIN_US    300      // time needed to arm the timer
#define EVENT_RING      1024
#define MAX_LISTENERS   6
#define EPOCH_VALID     1700000000u
#define SUP_PERIOD_MS   20       // supervisor: mains loss is acted on within 60 + 20 ms
#define START_JITTER_MS 2000     // random part of the restart delay: outlets do not all close together

// Crash-loop hold: if the firmware keeps restarting on its own (crash,
// watchdog, brown-out), the power-on setting would close the relay again on
// every start and switch the load every few seconds. After RELAY_CRASH_LIMIT
// such restarts in a row the relay stays open until someone switches it. The
// count lives in memory that survives a restart but not a power cut, and is
// cleared once the firmware has run for CRASH_CLEAR_US.
#define CRASH_MAGIC     0x524c5943u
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

// All below guarded by s_lock unless noted.
static bool s_on;
static trip_cause_t s_trip = TRIP_NONE;
static float s_trip_amps;
static bool s_crash_hold;
static bool s_zc_synced;
static relay_src_t s_src = RELAY_SRC_BOOT;
static uint32_t s_since_epoch;
static int64_t s_last_switch_us = -RELAY_MIN_TOGGLE_US;
static int64_t s_last_off_us;
static bool s_ever_off;
static uint32_t s_switch_count;
static relay_wait_t s_wait;        // the power-up rule (or the return of the mains) waiting to act

// Meter supervision: written by the pulse task, read by the supervisor (single words).
static volatile uint32_t s_meter_ms;
static volatile bool s_meter_reported;

static relay_event_t *s_events;
static size_t s_ev_head, s_ev_count;

static struct { relay_change_cb_t cb; void *ctx; } s_listeners[MAX_LISTENERS];
static int s_n_listeners;

static const char *const SRC_NAMES[RELAY_SRC_COUNT] = {
    "boot", "button", "web", "mqtt", "schedule", "timer", "overload",
    "over-current", "meter-fault", "mains-lost", "mains-back",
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

// Someone at the outlet or its page: overrides the start-up wait.
static bool by_hand(relay_src_t src)
{
    return src == RELAY_SRC_BUTTON || src == RELAY_SRC_WEB || src == RELAY_SRC_MQTT ||
           src == RELAY_SRC_TIMER;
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
    if (!on) {
        s_last_off_us = s_last_switch_us;
        s_ever_off = true;
    }
    s_since_epoch = now_epoch();
    s_switch_count++;
    relay_event_t ev = { .epoch = s_since_epoch, .on = on, .src = (uint8_t)src };
    if (ev.epoch) ring_push(&ev);
    ESP_LOGI(TAG, "%s (%s%s)", on ? "ON" : "off", relay_src_str(src),
             s_zc_synced ? ", zero-cross" : "");
    return ev;
}

// Tell the listeners; remember the state for "as before". Not under s_lock.
static void after_switch(const relay_event_t *ev)
{
    // An interruption of the mains is not a decision to switch off: what is
    // remembered stays the state that was asked for.
    if (ev->src == RELAY_SRC_BOOT) {
        // The power-up rule restores; it is not a new decision. The time of the
        // last real switch is kept: the schedule catch-up goes by it.
        settings_set_relay_last(ev->on, settings_get_relay_last_epoch());
    } else if (ev->src != RELAY_SRC_MAINS_LOST && ev->src != RELAY_SRC_MAINS_BACK) {
        settings_set_relay_last(ev->on, ev->epoch);
    }
    for (int i = 0; i < s_n_listeners; i++) s_listeners[i].cb(ev, s_listeners[i].ctx);
}

static bool unplanned_reset(esp_reset_reason_t why)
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
    s_crash_count = relay_crash_count(s_crash_magic == CRASH_MAGIC, unplanned_reset(why), s_crash_count);
    s_crash_magic = CRASH_MAGIC;
    const esp_timer_create_args_t targs = { .callback = crash_clear_cb, .name = "relay_crash" };
    if (esp_timer_create(&targs, &s_crash_timer) == ESP_OK) {
        esp_timer_start_once(s_crash_timer, CRASH_CLEAR_US);
    }
    return s_crash_count >= RELAY_CRASH_LIMIT;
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

// Restart delay in microseconds: the setting plus a random part.
static int64_t restart_delay_us(void)
{
    settings_outlet_t o;
    settings_get_outlet(&o);
    return (int64_t)o.restart_delay_s * 1000000LL + (int64_t)(esp_random() % START_JITTER_MS) * 1000LL;
}

// ---------------------------------------------------------------------------
// Supervisor: the start-up wait, the mains going and coming back, a silent meter
// ---------------------------------------------------------------------------
static void supervisor_task(void *arg)
{
    bool mains_was = false;
    bool mains_seen = false; // at least once since start-up: only then can it be "lost"
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(SUP_PERIOD_MS));
        int64_t now = esp_timer_get_time();
        // Not the tracker's lock alone: that drops out for a single missed pulse.
        bool mains = relay_mains_present(mains_was, zcd_mains_present(), zcd_crossing_age_us());
        relay_event_t ev = {0};
        bool notify = false;

        xSemaphoreTake(s_lock, portMAX_DELAY);

        // 1. The mains has gone while the processor keeps running (USB power, or
        //    a short interruption). Open the drive so the contact cannot close
        //    on returning power at an unknown point of the cycle, and handle
        //    the return like a start-up: power-up rule, restart delay.
        if (mains_seen && mains_was && !mains) {
            bool was_on = s_on;
            if (was_on) {
                ev = do_switch(false, RELAY_SRC_MAINS_LOST);
            } else {
                ev = (relay_event_t){ .epoch = now_epoch(), .on = 0, .src = RELAY_SRC_MAINS_LOST };
                if (ev.epoch) ring_push(&ev);
            }
            notify = true;
            ESP_LOGW(TAG, "mains lost%s", was_on ? ": relay drive opened" : "");
            settings_outlet_t o;
            settings_get_outlet(&o);
            bool target = relay_power_up_target(false, o.power_on, was_on, s_trip != TRIP_NONE, false);
            // A wait that was already running keeps its target (the relay was not on yet).
            if (!s_wait.active && target) {
                relay_wait_begin(&s_wait, true, now, restart_delay_us());
                s_wait.mains_seen = true; // it restarts from the return of the mains
            }
        } else if (mains_seen && !mains_was && mains) {
            ev = (relay_event_t){ .epoch = now_epoch(), .on = s_on, .src = RELAY_SRC_MAINS_BACK };
            if (ev.epoch) ring_push(&ev);
            notify = true;
            ESP_LOGI(TAG, "mains back");
        }
        if (mains) mains_seen = true;
        mains_was = mains;

        // 2. The wait before the power-up rule acts.
        if (!notify && relay_wait_step(&s_wait, mains, now)) {
            if (s_wait.target_on && !s_on && s_trip == TRIP_NONE) {
                ev = do_switch(true, RELAY_SRC_BOOT);
                notify = true;
            }
        }

        // 3. Relay on and the meter has stopped reporting: the overload cutoff is blind.
        bool stale = !notify && relay_meter_stale(s_on, s_meter_reported,
                                                  (uint32_t)(now / 1000), s_meter_ms);
        xSemaphoreGive(s_lock);

        if (notify) after_switch(&ev);
        if (stale) relay_ctrl_trip(TRIP_METER_FAULT, 0.0f);
    }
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

    // A trip that was latched before the restart is still latched.
    uint8_t cause = 0;
    settings_get_trip(&cause, &s_trip_amps);
    s_trip = cause < TRIP_COUNT ? (trip_cause_t)cause : TRIP_OVERLOAD;
    if (s_trip != TRIP_NONE) {
        ESP_LOGW(TAG, "starting tripped (%s, %.1f A): relay stays off until cleared",
                 trip_cause_str(s_trip), s_trip_amps);
    }

    settings_outlet_t o;
    settings_get_outlet(&o);
    esp_reset_reason_t why = esp_reset_reason();
    bool soft = why == ESP_RST_SW;
    s_crash_hold = crash_loop(why);
    bool last_on = settings_get_relay_last();
    if (s_crash_hold && relay_power_up_target(soft, o.power_on, last_on, s_trip != TRIP_NONE, false)) {
        ESP_LOGE(TAG, "restarted %lu times in a row without being asked to: relay stays off",
                 (unsigned long)s_crash_count);
    }
    bool target = relay_power_up_target(soft, o.power_on, last_on, s_trip != TRIP_NONE, s_crash_hold);
    if (target) {
        // After a restart that was asked for the relay was open for two
        // seconds only: no delay beyond the zero-cross tracker locking.
        int64_t delay = soft ? 0 : restart_delay_us();
        relay_wait_begin(&s_wait, true, esp_timer_get_time(), delay);
        if (delay) ESP_LOGI(TAG, "relay on in %lld ms (restart delay)", (long long)(delay / 1000));
    }
    xTaskCreatePinnedToCore(supervisor_task, "relay_sup", 4096, NULL, 7, NULL, CORE_SYSTEM);
}

esp_err_t relay_ctrl_request_ex(bool on, relay_src_t src, uint32_t *wait_s)
{
    if (wait_s) *wait_s = 0;
    if (!s_lock) return ESP_ERR_INVALID_STATE;
    settings_outlet_t o;
    settings_get_outlet(&o);

    xSemaphoreTake(s_lock, portMAX_DELAY);
    relay_state_t st = {
        .on = s_on,
        .tripped = s_trip != TRIP_NONE,
        .start_wait = s_wait.active,
        .last_switch_us = s_last_switch_us,
        .last_off_us = s_last_off_us,
        .ever_off = s_ever_off,
    };
    int64_t now = esp_timer_get_time();
    relay_act_t act = relay_decide(&st, on, by_hand(src), now, o.min_off_s, wait_s);
    if (act == RELAY_ACT_WAIT_START && wait_s) *wait_s = relay_wait_left_s(&s_wait, now);
    // Anyone who gets through, or asks for "off", settles what the start-up wait was for.
    if (act == RELAY_ACT_SWITCH || act == RELAY_ACT_NONE ||
        (!on && act != RELAY_ACT_REFUSE_RATE)) {
        s_wait.active = false;
    }
    if (act == RELAY_ACT_SWITCH) s_crash_hold = false;
    relay_event_t ev = {0};
    if (act == RELAY_ACT_SWITCH) ev = do_switch(on, src);
    xSemaphoreGive(s_lock);

    switch (act) {
    case RELAY_ACT_SWITCH:
        after_switch(&ev);
        return ESP_OK;
    case RELAY_ACT_NONE:
        return ESP_OK;
    case RELAY_ACT_REFUSE_TRIP:
        return ESP_ERR_INVALID_STATE;
    default:
        return ESP_ERR_NOT_FINISHED;
    }
}

esp_err_t relay_ctrl_request(bool on, relay_src_t src)
{
    return relay_ctrl_request_ex(on, src, NULL);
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
    settings_outlet_t o;
    settings_get_outlet(&o);
    xSemaphoreTake(s_lock, portMAX_DELAY);
    int64_t now = esp_timer_get_time();
    out->on = s_on;
    out->tripped = s_trip != TRIP_NONE;
    out->trip_cause = s_trip;
    out->trip_amps = s_trip_amps;
    out->zc_synced = s_zc_synced;
    out->src = s_src;
    out->since_epoch = s_since_epoch;
    out->since_s = (uint32_t)((now - s_last_switch_us) / 1000000);
    out->switch_count = s_switch_count;
    out->start_wait_s = relay_wait_left_s(&s_wait, now);
    out->start_target = s_wait.active && s_wait.target_on;
    out->crash_hold = s_crash_hold;
    if (!s_on && s_ever_off && o.min_off_s) {
        int64_t left = (int64_t)o.min_off_s * 1000000LL - (now - s_last_off_us);
        if (left > 0) out->min_off_left_s = (uint32_t)((left + 999999) / 1000000);
    }
    xSemaphoreGive(s_lock);
}

void relay_ctrl_trip(trip_cause_t cause, float amps)
{
    if (!s_lock || cause == TRIP_NONE) return;
    static const relay_src_t SRC[TRIP_COUNT] = {
        [TRIP_OVERLOAD] = RELAY_SRC_OVERLOAD,
        [TRIP_OVERCURRENT] = RELAY_SRC_OVERCURRENT,
        [TRIP_METER_FAULT] = RELAY_SRC_FAULT,
    };
    xSemaphoreTake(s_lock, portMAX_DELAY);
    bool first = s_trip == TRIP_NONE; // a second cause does not replace the first
    if (first) {
        s_trip = cause;
        s_trip_amps = amps;
    }
    s_wait.active = false;
    bool was_on = s_on;
    relay_event_t ev = {0};
    if (was_on) ev = do_switch(false, SRC[cause]); // ignores the 1 s limit
    xSemaphoreGive(s_lock);
    if (first) {
        settings_set_trip((uint8_t)cause, amps); // survives any restart
        ESP_LOGW(TAG, "trip: %s, %.1f A", trip_cause_str(cause), amps);
    }
    if (was_on) after_switch(&ev);
}

void relay_ctrl_clear_trip(void)
{
    if (!s_lock) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    bool was = s_trip != TRIP_NONE;
    s_trip = TRIP_NONE;
    s_trip_amps = 0.0f;
    // The meter gets a fresh 3 s before it can be called silent again.
    s_meter_reported = false;
    xSemaphoreGive(s_lock);
    if (was) {
        settings_set_trip(TRIP_NONE, 0.0f);
        ESP_LOGI(TAG, "trip cleared; the relay stays off until asked");
    }
}

void relay_ctrl_meter_alive(void)
{
    s_meter_ms = (uint32_t)(esp_timer_get_time() / 1000);
    s_meter_reported = true;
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
