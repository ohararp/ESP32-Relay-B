#include "meter.h"
#include "meter_logic.h"

#include "bl0937.h"
#include "bl0937_calc.h"
#include "cores.h"
#include "eeprom_at24.h"
#include "live_buf.h"
#include "relay_ctrl.h"
#include "storage.h"
#include "settings.h"
#include "sntp_time.h"
#include "zcd.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_task_wdt.h"
#include <string.h>
#include <time.h>

static const char *TAG = "meter";

#define CKPT_ENERGY_MWH   10000.0  // checkpoint after 0.01 kWh ...
#define CKPT_MIN_S        60       // ... but at most once a minute
#define CKPT_MAX_S        600      // and at least every 10 min while anything changes

#define LIVE_PERIOD_S     10       // one sample into the chart ring every 10 s
#define LOG_MIN_S         5        // SD rows on a power change: at most every 5 s
#define LOG_HEARTBEAT_S   300      // and a row at least every 5 min
#define PRELOAD_DAYS      7        // history reloaded from the SD card after the first time sync

static SemaphoreHandle_t s_lock;
static meter_reading_t s_cur;

// Energy state (owned by the meter task; s_lock guards access from elsewhere)
static double   s_energy_mwh;     // lifetime
static double   s_day_start_mwh;  // lifetime energy at local midnight
static uint32_t s_day_ymd;        // local date of "today", 0 = not known yet
static uint32_t s_on_s_today;
static double   s_saved_energy_mwh;
static uint32_t s_saved_on_s;
static uint32_t s_since_save_s;
static volatile bool s_force_save;
static volatile bool s_reset_request;
static volatile bool s_stall;
static TaskHandle_t s_task;
static uint64_t s_last_pulses; // pulse total already turned into energy (meter task only)
static bool s_have_pulses;
static stuck_t s_stuck;

static uint32_t local_ymd(time_t t)
{
    struct tm lt;
    localtime_r(&t, &lt);
    return (uint32_t)((lt.tm_year + 1900) * 10000 + (lt.tm_mon + 1) * 100 + lt.tm_mday);
}

static void save_checkpoint(void)
{
    energy_ckpt_t c = {
        .energy_mwh = (uint64_t)s_energy_mwh,
        .day_start_mwh = (uint64_t)s_day_start_mwh,
        .day_ymd = s_day_ymd,
        .on_s_today = s_on_s_today,
    };
    if (c.day_start_mwh > c.energy_mwh) c.day_start_mwh = c.energy_mwh;
    if (eeprom_energy_save(&c) == ESP_OK) {
        s_saved_energy_mwh = s_energy_mwh;
        s_saved_on_s = s_on_s_today;
    }
    s_since_save_s = 0; // also after a failure: do not retry every second
}

// Runs in the task that switched the relay. The switch is handed to the
// storage writer, which never makes the caller wait; a trip and the loss of
// the mains are written to the card at once, the rest with the next periodic write.
static void on_relay_change(const relay_event_t *ev, void *ctx)
{
    bool urgent = ev->src == RELAY_SRC_OVERLOAD || ev->src == RELAY_SRC_OVERCURRENT ||
                  ev->src == RELAY_SRC_FAULT || ev->src == RELAY_SRC_MAINS_LOST;
    if (ev->src == RELAY_SRC_MAINS_LOST) {
        // The supply may be about to go: wake the meter task to save the energy
        // total now, before the card and everything else.
        if (s_task) xTaskNotifyGive(s_task);
    } else if (!ev->on) {
        s_force_save = true; // a load was just switched off: record its energy
    }
    if (!ev->epoch) return;  // no clock: nothing is logged
    storage_post_event(ev->epoch, ev->on, relay_src_str((relay_src_t)ev->src), urgent);
}

// The chip's over-current signal (pulse task): trip at once, no delay.
static void on_overcurrent(void)
{
    bl0937_reading_t r;
    bl0937_get(&r);
    relay_ctrl_trip(TRIP_OVERCURRENT, r.current_a);
}

// Energy: every CF pulse is a fixed amount of energy. Meter task only.
static void add_energy(const bl0937_reading_t *r)
{
    if (!s_have_pulses) {
        s_last_pulses = r->cf_pulses;
        s_have_pulses = true;
    }
    uint64_t dp = r->cf_pulses - s_last_pulses;
    s_last_pulses = r->cf_pulses;
    s_energy_mwh += (double)dp * BL0937_MWH_PER_PULSE * r->p_gain;
}

static void preload_rec(void *ctx, const meter_rec_t *rec)
{
    live_buf_push(rec);
    (*(uint32_t *)ctx)++;
}

static void preload_event(void *ctx, uint32_t epoch, bool on, const char *source)
{
    relay_event_t ev = { .epoch = epoch, .on = on, .src = (uint8_t)relay_src_parse(source) };
    relay_ctrl_seed_event(&ev);
}

// Once, when the clock becomes valid: refill the chart ring and the relay
// history from the SD card so the charts survive a restart. Runs on the
// storage writer task (system core): the meter task never waits for the card.
// Switches posted before this (the one at start-up) are still waiting in the
// writer's memory, so events.csv is read back without them.
static void preload_history(void *arg)
{
    if (!sd_log_present()) return;
    uint32_t now = (uint32_t)time(NULL);
    uint32_t n = 0;
    sd_log_query_range(now - PRELOAD_DAYS * 86400u, now, preload_rec, &n);
    sd_log_read_events(preload_event, NULL);
    ESP_LOGI(TAG, "reloaded %lu samples from the SD card", (unsigned long)n);
}

static void close_day(double price)
{
    double kwh = (s_energy_mwh - s_day_start_mwh) / 1e6;
    ESP_LOGI(TAG, "day %lu closed: %.3f kWh, relay on %lu s", (unsigned long)s_day_ymd, kwh,
             (unsigned long)s_on_s_today);
    sd_daily_t day = {
        .ymd = s_day_ymd,
        .energy_kwh = (float)kwh,
        .cost = (float)(kwh * price),
        .on_minutes = s_on_s_today / 60,
    };
    storage_post_daily(&day); // also writes the finished day's waiting rows now
}

esp_err_t meter_init(void)
{
    s_lock = xSemaphoreCreateMutex();
    if (!s_lock) return ESP_ERR_NO_MEM;
    energy_ckpt_t c;
    if (eeprom_energy_load(&c)) {
        s_energy_mwh = (double)c.energy_mwh;
        s_day_start_mwh = (double)c.day_start_mwh;
        s_day_ymd = c.day_ymd;
        s_on_s_today = c.on_s_today;
    }
    s_saved_energy_mwh = s_energy_mwh;
    s_saved_on_s = s_on_s_today;
    s_stuck.active = settings_get_stuck(); // an alarm raised before the restart is still there
    relay_ctrl_on_change(on_relay_change, NULL);
    bl0937_set_hooks(relay_ctrl_meter_alive, on_overcurrent);
    return ESP_OK;
}

static void meter_task(void *arg)
{
    overload_t overload = {0};
    noload_t noload = {0};
    log_state_t log = {0};
    bool preloaded = false;
    bool stuck_was = s_stuck.active, noload_was = false;
    uint32_t zc_missing_s = 0;
    float pf = 0.0f;
    uint32_t tick = 0;
    TickType_t wake = xTaskGetTickCount();

    esp_task_wdt_add(NULL); // a stalled meter task restarts the chip

    for (;;) {
        // Sleep to the next second. The loss of the mains wakes the task early
        // to save the energy total while the supply still holds.
        for (;;) {
            TickType_t left = (TickType_t)(wake + pdMS_TO_TICKS(1000) - xTaskGetTickCount());
            if (left == 0 || left > pdMS_TO_TICKS(1000)) break;
            if (ulTaskNotifyTake(pdTRUE, left)) {
                bl0937_reading_t now_r;
                bl0937_get(&now_r);
                add_energy(&now_r);
                save_checkpoint();
                storage_flush(0); // then the log rows, if the supply lasts
            }
        }
        wake += pdMS_TO_TICKS(1000);
        if ((TickType_t)(xTaskGetTickCount() - wake) > pdMS_TO_TICKS(5000)) wake = xTaskGetTickCount();
        while (s_stall) vTaskDelay(pdMS_TO_TICKS(1000)); // test hook: the watchdog must bite
        esp_task_wdt_reset();
        tick++;

        bl0937_reading_t r;
        bl0937_get(&r);
        settings_outlet_t o;
        settings_get_outlet(&o);
        bool relay_on = relay_ctrl_is_on();
        bool time_valid = sntp_time_valid();
        bool mains = zcd_mains_present();
        time_t now = time(NULL);

        if (time_valid && !preloaded) {
            preloaded = true;
            storage_run(preload_history, NULL);
        }

        if (s_reset_request) {
            s_reset_request = false;
            s_energy_mwh = s_day_start_mwh = 0;
            s_on_s_today = 0;
            s_force_save = true;
            ESP_LOGW(TAG, "energy counter reset");
        }

        add_energy(&r);
        if (relay_on) s_on_s_today++;

        // Day change (local time). Before the first NTP sync the stored day stays in force.
        if (time_valid) {
            uint32_t ymd = local_ymd(now);
            if (s_day_ymd == 0) {
                s_day_ymd = ymd;
                s_force_save = true;
            } else if (ymd != s_day_ymd) {
                close_day(o.price_per_kwh);
                s_day_ymd = ymd;
                s_day_start_mwh = s_energy_mwh;
                s_on_s_today = 0;
                s_force_save = true;
            }
        }

        // Overload cutoff. The current is not measured while CF1 carries the
        // voltage; power / voltage is a floor for it in between.
        float volt_age_s = r.voltage_age_ms == UINT32_MAX ? 1e9f : r.voltage_age_ms / 1000.0f;
        float amps = overload_current(r.current_a, r.power_w, r.voltage_v, volt_age_s);
        if (relay_on && overload_step(&overload, amps, o.overload_a, o.overload_s, 1.0f)) {
            ESP_LOGW(TAG, "overload: %.1f A above the %.1f A limit for %u s", amps,
                     o.overload_a, o.overload_s);
            relay_ctrl_trip(TRIP_OVERLOAD, amps);
        }
        if (!relay_on) overload.over_s = 0;

        // Alarms. Neither opens or closes the relay.
        bool stuck = stuck_step(&s_stuck, !relay_on, r.power_w);
        if (stuck != stuck_was) {
            stuck_was = stuck;
            settings_set_stuck(stuck);
            ESP_LOGW(TAG, "contact stuck alarm %s (%.1f W with the relay off)",
                     stuck ? "raised" : "cleared", r.power_w);
            if (stuck && time_valid) storage_post_event((uint32_t)now, relay_on, "contact-stuck", true);
        }
        bool no_load = noload_step(&noload, relay_on, mains, r.power_w, o.expect_w, o.expect_s);
        if (no_load != noload_was) {
            noload_was = no_load;
            ESP_LOGW(TAG, "no load alarm %s (%.1f W, at least %u W expected)",
                     no_load ? "raised" : "cleared", r.power_w, o.expect_w);
            if (no_load && time_valid) storage_post_event((uint32_t)now, relay_on, "no-load", false);
        }

        // The meter sees mains voltage but the zero-cross detector has not locked
        // (pulses too wide for the tracker?): switching is then not timed.
        bool volts_there = r.voltage_v > 90.0f && volt_age_s <= METER_VOLT_MAX_AGE_S;
        zc_missing_s = (volts_there && !mains) ? zc_missing_s + 1 : 0;

        // Checkpoint to EEPROM
        s_since_save_s++;
        bool changed = (uint64_t)s_energy_mwh != (uint64_t)s_saved_energy_mwh ||
                       s_on_s_today != s_saved_on_s;
        if (s_force_save ||
            (s_energy_mwh - s_saved_energy_mwh >= CKPT_ENERGY_MWH && s_since_save_s >= CKPT_MIN_S) ||
            (changed && s_since_save_s >= CKPT_MAX_S)) {
            s_force_save = false;
            save_checkpoint();
        }

        // Power factor: only from a current and a voltage of the same cycle;
        // while the voltage has its turn the last value stands.
        if (r.current_fresh && volt_age_s <= METER_VOLT_MAX_AGE_S) {
            pf = power_factor(r.power_w, r.voltage_v, r.current_a);
        } else if (r.power_w <= 0.0f) {
            pf = 0.0f;
        }

        meter_reading_t m = {
            .time_valid = time_valid,
            .epoch = time_valid ? (uint32_t)now : 0,
            .power_w = r.power_w,
            .voltage_v = r.voltage_v,
            .current_a = r.current_a,
            .pf = pf,
            .freq_hz = zcd_freq_hz(),
            .energy_kwh = s_energy_mwh / 1e6,
            .energy_today_kwh = (s_energy_mwh - s_day_start_mwh) / 1e6,
            .on_s_today = s_on_s_today,
            .relay_on = relay_on,
            .mains = mains,
            .load_seen = load_seen(relay_on, r.power_w),
            .alarm_stuck = stuck,
            .alarm_no_load = no_load,
            .warn_zero_cross = zc_missing_s >= 10,
        };
        m.cost_today = m.energy_today_kwh * o.price_per_kwh;
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_cur = m;
        xSemaphoreGive(s_lock);

        // Chart ring and SD card log (both need a valid clock). The row rule is
        // unchanged; only the moment the card is written has moved.
        if (time_valid) {
            meter_rec_t rec = meter_rec_make(m.epoch, m.power_w, m.voltage_v, m.current_a, m.pf,
                                             m.energy_kwh, m.relay_on);
            if (tick % LIVE_PERIOD_S == 0) live_buf_push(&rec);
            if (log_due(&log, m.power_w, m.relay_on, LOG_MIN_S, LOG_HEARTBEAT_S)) {
                storage_post_row(&rec, m.freq_hz); // queued; written on the log period
            }
        }

        if (tick % 60 == 0) {
            ESP_LOGI(TAG, "%.1f W  %.1f V  %.3f A  pf %.2f  %.1f Hz  today %.3f kWh  total %.3f kWh",
                     m.power_w, m.voltage_v, m.current_a, m.pf, m.freq_hz,
                     m.energy_today_kwh, m.energy_kwh);
        }
    }
}

void meter_start(void)
{
    // Power core. It calculates and decides; the SD card is written by the
    // storage task on the system core.
    xTaskCreatePinnedToCore(meter_task, "meter", 5120, NULL, 5, &s_task, CORE_POWER);
}

void meter_get(meter_reading_t *out)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
    *out = s_cur;
    xSemaphoreGive(s_lock);
}

void meter_reset_energy(void)
{
    s_reset_request = true;
}

void meter_test_stall(void)
{
#if CONFIG_OUTLET_TEST_HOOKS
    s_stall = true;
#endif
}
