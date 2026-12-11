#include "bl0937.h"
#include "bl0937_calc.h"
#include "cores.h"
#include "settings.h"

#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"

static const char *TAG = "bl0937";

#define TICK_MS            250
#define POWER_TIMEOUT_US   5000000  // no CF pulse for 5 s: below 0.33 W, report 0
#define CURRENT_TIMEOUT_US 2000000  // no CF1 pulse for 2 s while measuring current: 0 A
#define SETTLE_US          1000000  // discard CF1 for 1 s after switching SEL
// CF1 is shared. The voltage barely moves, so it gets 1 s in every 30 s and the
// current, which the overload cutoff needs, the rest: about 90 % of the time.
#define DWELL_VOLTAGE_US   2000000  // 1 s settle + 1 s measuring voltage
#define DWELL_CURRENT_US   28000000 // 1 s settle + 27 s measuring current

#define SEL_LEVEL_CURRENT  1        // inverted by optocoupler U10
#define SEL_LEVEL_VOLTAGE  0

static DRAM_ATTR pulse_win_t s_cf_win, s_cf1_win;
static DRAM_ATTR uint32_t s_cf_total; // wraps; the task accumulates the difference
static DRAM_ATTR oc_detect_t s_oc_cf, s_oc_cf1;
static DRAM_ATTR TaskHandle_t s_task;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

static int s_sel_gpio = -1;
static bl0937_reading_t s_reading = { .voltage_age_ms = UINT32_MAX };
static portMUX_TYPE s_reading_mux = portMUX_INITIALIZER_UNLOCKED;
static void (*s_alive)(void);
static void (*s_overcurrent)(void);
static volatile bool s_stall;

// The over-current signal has just appeared: wake the pulse task now.
static void IRAM_ATTR wake_task_from_isr(void)
{
    BaseType_t woken = pdFALSE;
    if (s_task) xTaskNotifyFromISR(s_task, 1, eSetBits, &woken);
    if (woken) portYIELD_FROM_ISR();
}

static void IRAM_ATTR cf_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&s_mux);
    bool was = s_oc_cf.active;
    bool oc = oc_detect_edge(&s_oc_cf, now);
    if (!oc) { // an edge of the over-current signal is not a pulse of energy
        pulse_win_edge(&s_cf_win, now);
        s_cf_total++;
    }
    portEXIT_CRITICAL_ISR(&s_mux);
    if (oc && !was) wake_task_from_isr();
}

static void IRAM_ATTR cf1_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&s_mux);
    bool was = s_oc_cf1.active;
    bool oc = oc_detect_edge(&s_oc_cf1, now);
    if (!oc) pulse_win_edge(&s_cf1_win, now);
    portEXIT_CRITICAL_ISR(&s_mux);
    if (oc && !was) wake_task_from_isr();
}

static esp_err_t pulse_input(int gpio, gpio_isr_t isr)
{
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << gpio,
#if CONFIG_OUTLET_SIM_SIGNALS
        .mode = GPIO_MODE_INPUT_OUTPUT, // the signal simulator drives this pin
#else
        .mode = GPIO_MODE_INPUT,        // 2.2k pull-down on the board
#endif
        .intr_type = GPIO_INTR_POSEDGE,
    };
    esp_err_t err = gpio_config(&io);
    if (err == ESP_OK) err = gpio_isr_handler_add(gpio, isr, NULL);
    return err;
}

esp_err_t bl0937_init(int cf_gpio, int cf1_gpio, int sel_gpio)
{
    s_sel_gpio = sel_gpio;
    oc_detect_reset(&s_oc_cf);
    oc_detect_reset(&s_oc_cf1);
    gpio_config_t sel = {
        .pin_bit_mask = 1ULL << sel_gpio,
#if CONFIG_OUTLET_SIM_SIGNALS
        .mode = GPIO_MODE_INPUT_OUTPUT, // the simulator reads the mode back
#else
        .mode = GPIO_MODE_OUTPUT,
#endif
    };
    esp_err_t err = gpio_config(&sel);
    gpio_set_level(sel_gpio, SEL_LEVEL_VOLTAGE);
    if (err == ESP_OK) err = pulse_input(cf_gpio, cf_isr);
    if (err == ESP_OK) err = pulse_input(cf1_gpio, cf1_isr);
    if (err != ESP_OK) ESP_LOGE(TAG, "init failed: %s", esp_err_to_name(err));
    return err;
}

void bl0937_set_hooks(void (*alive)(void), void (*overcurrent)(void))
{
    s_alive = alive;
    s_overcurrent = overcurrent;
}

void bl0937_test_stall(void)
{
#if CONFIG_OUTLET_TEST_HOOKS
    s_stall = true;
#endif
}

// Copy and clear an ISR window.
static pulse_win_t take(pulse_win_t *w)
{
    portENTER_CRITICAL(&s_mux);
    pulse_win_t out = *w;
    w->edges = 0;
    portEXIT_CRITICAL(&s_mux);
    return out;
}

// Is the chip's over-current signal present (on either pin)?
static bool overcurrent_now(int64_t now)
{
    portENTER_CRITICAL(&s_mux);
    oc_detect_idle(&s_oc_cf, now);
    oc_detect_idle(&s_oc_cf1, now);
    bool oc = s_oc_cf.active || s_oc_cf1.active;
    portEXIT_CRITICAL(&s_mux);
    return oc;
}

static void bl0937_task(void *arg)
{
    pulse_freq_t f_cf, f_cf1;
    pulse_freq_reset(&f_cf);
    pulse_freq_reset(&f_cf1);

    bool current_mode = false; // start with voltage so it is known within 2 s
    int64_t mode_start = esp_timer_get_time();
    int64_t voltage_at = 0;    // when the voltage was last measured, 0 = never
    uint32_t last_total = 0;
    uint64_t pulses = 0;
    float voltage = 0, current = 0;
    bool oc_reported = false;
    TickType_t wake = xTaskGetTickCount();

    esp_task_wdt_add(NULL); // a stalled pulse task restarts the chip

    for (;;) {
        // Sleep to the next 250 ms mark; the over-current interrupt wakes it early.
        for (;;) {
            TickType_t now_t = xTaskGetTickCount();
            TickType_t due = wake + pdMS_TO_TICKS(TICK_MS);
            TickType_t left = (TickType_t)(due - now_t);
            if (left == 0 || left > pdMS_TO_TICKS(TICK_MS)) break;
            if (ulTaskNotifyTake(pdTRUE, left)) {
                // The real signal is steady. A burst of noise on the pin (a contact
                // arcing nearby) is gone again after 20 ms, and a trip must be
                // cleared by hand, so make sure first.
                vTaskDelay(pdMS_TO_TICKS(20));
                if (overcurrent_now(esp_timer_get_time()) && !oc_reported) {
                    oc_reported = true;
                    portENTER_CRITICAL(&s_reading_mux);
                    s_reading.overcurrent = true;
                    portEXIT_CRITICAL(&s_reading_mux);
                    ESP_LOGW(TAG, "over-current signal from the meter chip");
                    if (s_overcurrent) s_overcurrent();
                }
            }
        }
        wake += pdMS_TO_TICKS(TICK_MS);
        if ((TickType_t)(xTaskGetTickCount() - wake) > pdMS_TO_TICKS(4 * TICK_MS)) {
            wake = xTaskGetTickCount(); // fell behind (flash write): do not catch up
        }
        while (s_stall) vTaskDelay(pdMS_TO_TICKS(1000)); // test hook: the watchdog must bite
        esp_task_wdt_reset();

        int64_t now = esp_timer_get_time();
        settings_cal_t cal;
        settings_get_cal(&cal);
        bool oc = overcurrent_now(now);
        if (!oc) {
            oc_reported = false;
        } else if (!oc_reported) { // still there a tick later and not acted on yet
            oc_reported = true;
            ESP_LOGW(TAG, "over-current signal from the meter chip");
            if (s_overcurrent) s_overcurrent();
        }

        // Active power and energy pulses
        pulse_win_t cf = take(&s_cf_win);
        portENTER_CRITICAL(&s_mux);
        uint32_t total = s_cf_total;
        portEXIT_CRITICAL(&s_mux);
        pulses += (uint32_t)(total - last_total);
        last_total = total;
        float power = bl0937_watts(pulse_freq_update(&f_cf, &cf, now, POWER_TIMEOUT_US)) * cal.p_gain;

        // Current / voltage share CF1
        pulse_win_t cf1 = take(&s_cf1_win);
        int64_t in_mode = now - mode_start;
        bool measuring = in_mode >= SETTLE_US;
        if (!measuring) {
            pulse_freq_reset(&f_cf1);
        } else {
            float hz = pulse_freq_update(&f_cf1, &cf1, now, CURRENT_TIMEOUT_US);
            bool end = in_mode >= (current_mode ? DWELL_CURRENT_US : DWELL_VOLTAGE_US);
            // A value as soon as there are pulses; without any for 1 s it is zero.
            if (hz > 0.0f || in_mode >= SETTLE_US + 1000000 || end) {
                if (current_mode) {
                    current = bl0937_amps(hz) * cal.i_gain;
                } else {
                    voltage = bl0937_volts(hz) * cal.v_gain;
                    voltage_at = now;
                }
            }
            if (end) {
                current_mode = !current_mode;
                gpio_set_level(s_sel_gpio, current_mode ? SEL_LEVEL_CURRENT : SEL_LEVEL_VOLTAGE);
                mode_start = now;
                pulse_freq_reset(&f_cf1);
            }
        }

        portENTER_CRITICAL(&s_reading_mux);
        s_reading.power_w = power;
        s_reading.voltage_v = voltage;
        s_reading.current_a = current;
        s_reading.voltage_age_ms = voltage_at ? (uint32_t)((now - voltage_at) / 1000) : UINT32_MAX;
        s_reading.current_fresh = current_mode && measuring;
        s_reading.overcurrent = oc;
        s_reading.cf_pulses = pulses;
        s_reading.p_gain = cal.p_gain;
        portEXIT_CRITICAL(&s_reading_mux);
        if (s_alive) s_alive();
    }
}

void bl0937_start(void)
{
    // Power core: next to its interrupts, away from the network.
    xTaskCreatePinnedToCore(bl0937_task, "bl0937", 3072, NULL, 6, &s_task, CORE_POWER);
}

void bl0937_get(bl0937_reading_t *out)
{
    portENTER_CRITICAL(&s_reading_mux);
    *out = s_reading;
    portEXIT_CRITICAL(&s_reading_mux);
}
