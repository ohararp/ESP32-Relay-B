#include "bringup.h"

#include "bl0937.h"
#include "cores.h"
#include "ds3231.h"
#include "eeprom_at24.h"
#include "meter.h"
#include "net_wifi.h"
#include "oled.h"
#include "relay_ctrl.h"
#include "sd_log.h"
#include "sntp_time.h"
#include "zcd.h"

#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "nvs.h"
#include <string.h>
#include <time.h>

static const char *TAG = "bringup";

#define NVS_NS  "outlet"
#define NVS_KEY "board"

static bringup_record_t s_rec;

static void gather(bringup_in_t *in)
{
    memset(in, 0, sizeof(*in));
    in->psram = heap_caps_get_total_size(MALLOC_CAP_SPIRAM) > 0;
    uint32_t flash = 0;
    if (esp_flash_get_size(NULL, &flash) == ESP_OK) in->flash_mb = flash >> 20;
    in->eeprom = eeprom_at24_present();
    in->rtc = ds3231_present();
    bool invalid = true;
    in->rtc_time_ok = in->rtc && ds3231_time_invalid(&invalid) == ESP_OK && !invalid;
    in->oled = oled_present();
    in->sd_card = sd_log_card_detected();
    in->sd_mounted = sd_log_present();

    // Cores: the two meter tasks must be on the power core, and no other task
    // of this firmware. IDLE and ipc are the system's own, one per core.
    in->core_power = CORE_POWER;
    in->meter_isr_core = cores_gpio_isr_core();
    in->relay_timer_core = relay_ctrl_timer_core();
    in->pulse_task_core = in->meter_task_core = -1;
    static cores_task_t tasks[48];
    int n = cores_task_list(tasks, sizeof(tasks) / sizeof(tasks[0]));
    for (int i = 0; i < n; i++) {
        const cores_task_t *t = &tasks[i];
        if (strcmp(t->name, "bl0937") == 0) in->pulse_task_core = t->core;
        else if (strcmp(t->name, "meter") == 0) in->meter_task_core = t->core;
        else if (t->core == CORE_POWER && strncmp(t->name, "IDLE", 4) != 0 &&
                 strncmp(t->name, "ipc", 3) != 0) {
            if (in->strays[0]) strlcat(in->strays, ", ", sizeof(in->strays));
            strlcat(in->strays, t->name, sizeof(in->strays));
        }
    }

    zcd_stats_t zc;
    zcd_get_stats(&zc);
    in->mains = zc.locked;
    in->freq_hz = zcd_freq_hz();
    in->zc_width_us = zc.width_us;
    in->zc_refused = zc.refused;
    in->zc_refused_width_us = zc.refused_width_us;
    in->zc_count = zc.count;

    bl0937_reading_t r;
    bl0937_get(&r);
    in->voltage_measured = r.voltage_age_ms != UINT32_MAX;
    in->voltage_v = r.voltage_v;
    in->power_w = r.power_w;

    relay_status_t st;
    relay_ctrl_get_status(&st);
    meter_reading_t m;
    meter_get(&m);
    in->relay_on = st.on;
    in->load_seen = m.load_seen;
    in->switches = st.switch_count;
    in->last_switch_timed = st.zc_synced;
    in->trip_latched = st.tripped;

    in->clock_valid = sntp_time_valid();
    in->wifi = net_wifi_is_connected();
    in->rssi_dbm = net_wifi_rssi();
    esp_reset_reason_t why = esp_reset_reason();
    in->unplanned_restart = why == ESP_RST_PANIC || why == ESP_RST_INT_WDT || why == ESP_RST_TASK_WDT ||
                            why == ESP_RST_WDT || why == ESP_RST_BROWNOUT;
    float t;
    in->temp_c = (in->rtc && ds3231_temperature(&t) == ESP_OK) ? t : -200.0f;
#if CONFIG_OUTLET_TEST_HOOKS
    in->test_hooks = true;
#endif
#if CONFIG_OUTLET_SIM_SIGNALS
    in->sim_build = true;
#endif
#if CONFIG_OUTLET_SETUP_AP_OPEN
    in->ap_open = true;
#endif
}

int bringup_checks(bringup_check_t *out, int max)
{
    bringup_in_t in;
    gather(&in);
    return bringup_run(&in, &s_rec, out, max);
}

bool bringup_record(bringup_record_t *out)
{
    if (out) *out = s_rec;
    return s_rec.valid == BRINGUP_RECORD_MAGIC;
}

const char *bringup_lock(void)
{
    static bringup_check_t checks[BRINGUP_MAX_CHECKS];
    bringup_in_t in;
    gather(&in);
    int n = bringup_run(&in, &s_rec, checks, BRINGUP_MAX_CHECKS);
    const char *why = bringup_lock_refusal(&in, checks, n);
    if (why) return why;
    time_t now = time(NULL);
    bringup_record_t rec = bringup_record_make(&in, in.clock_valid ? (uint32_t)now : 0);
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return "flash not writable";
    esp_err_t err = nvs_set_blob(h, NVS_KEY, &rec, sizeof(rec));
    if (err == ESP_OK) err = nvs_commit(h);
    nvs_close(h);
    if (err != ESP_OK) return "flash not writable";
    s_rec = rec;
    ESP_LOGW(TAG, "locked in: zero-cross pulse %lu us, no-load %lu mW, %.1f V",
             (unsigned long)rec.zc_width_us, (unsigned long)rec.noload_mw, rec.voltage_dv / 10.0);
    return NULL;
}

void bringup_unlock(void)
{
    memset(&s_rec, 0, sizeof(s_rec));
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    nvs_erase_key(h, NVS_KEY);
    nvs_commit(h);
    nvs_close(h);
}

// Once, 20 s after start-up: the checks in the log, for a board on the bench
// with a serial cable and no network yet.
static void report_task(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS(20000));
    static bringup_check_t checks[BRINGUP_MAX_CHECKS];
    int n = bringup_checks(checks, BRINGUP_MAX_CHECKS);
    int pass, warn, fail, wait;
    bringup_count(checks, n, &pass, &warn, &fail, &wait);
    ESP_LOGI(TAG, "board checks: %d pass, %d warning, %d fail, %d waiting", pass, warn, fail, wait);
    for (int i = 0; i < n; i++) {
        const bringup_check_t *c = &checks[i];
        if (c->status == CHECK_FAIL) ESP_LOGE(TAG, "  FAIL  %-34s %s", c->what, c->note);
        else if (c->status == CHECK_WARN) ESP_LOGW(TAG, "  warn  %-34s %s", c->what, c->note);
        else ESP_LOGI(TAG, "  %s  %-34s %s", check_status_str(c->status), c->what, c->note);
    }
    vTaskDelete(NULL);
}

void bringup_start(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) == ESP_OK) {
        size_t len = sizeof(s_rec);
        if (nvs_get_blob(h, NVS_KEY, &s_rec, &len) != ESP_OK || len != sizeof(s_rec) ||
            s_rec.valid != BRINGUP_RECORD_MAGIC) {
            memset(&s_rec, 0, sizeof(s_rec));
        }
        nvs_close(h);
    }
    xTaskCreatePinnedToCore(report_task, "bringup", 4096, NULL, 1, NULL, CORE_SYSTEM);
}
