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
#include "esp_timer.h"

static const char *TAG = "bl0937";

#define TICK_MS            250
#define POWER_TIMEOUT_US   5000000  // no CF pulse for 5 s: below 0.33 W, report 0
#define SETTLE_US          1000000  // discard CF1 for 1 s after switching SEL
#define DWELL_CURRENT_US   4000000  // 1 s settle + 3 s measuring current
#define DWELL_VOLTAGE_US   2000000  // 1 s settle + 1 s measuring voltage

#define SEL_LEVEL_CURRENT  1        // inverted by optocoupler U10
#define SEL_LEVEL_VOLTAGE  0

static DRAM_ATTR pulse_win_t s_cf_win, s_cf1_win;
static DRAM_ATTR uint32_t s_cf_total; // wraps; the task accumulates the difference
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

static int s_sel_gpio = -1;
static bl0937_reading_t s_reading;
static portMUX_TYPE s_reading_mux = portMUX_INITIALIZER_UNLOCKED;

static void IRAM_ATTR cf_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&s_mux);
    pulse_win_edge(&s_cf_win, now);
    s_cf_total++;
    portEXIT_CRITICAL_ISR(&s_mux);
}

static void IRAM_ATTR cf1_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL_ISR(&s_mux);
    pulse_win_edge(&s_cf1_win, now);
    portEXIT_CRITICAL_ISR(&s_mux);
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

// Copy and clear an ISR window.
static pulse_win_t take(pulse_win_t *w)
{
    portENTER_CRITICAL(&s_mux);
    pulse_win_t out = *w;
    w->edges = 0;
    portEXIT_CRITICAL(&s_mux);
    return out;
}

static void bl0937_task(void *arg)
{
    pulse_freq_t f_cf, f_cf1;
    pulse_freq_reset(&f_cf);
    pulse_freq_reset(&f_cf1);

    bool current_mode = false; // start with voltage so it is known within 2 s
    int64_t mode_start = esp_timer_get_time();
    uint32_t last_total = 0;
    uint64_t pulses = 0;
    float voltage = 0, current = 0;

    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(TICK_MS));
        int64_t now = esp_timer_get_time();
        settings_cal_t cal;
        settings_get_cal(&cal);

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
        if (in_mode < SETTLE_US) {
            pulse_freq_reset(&f_cf1);
        } else {
            float hz = pulse_freq_update(&f_cf1, &cf1, now, DWELL_CURRENT_US);
            bool end = in_mode >= (current_mode ? DWELL_CURRENT_US : DWELL_VOLTAGE_US);
            if (hz > 0.0f || end) { // a silent measuring period means zero
                if (current_mode) current = bl0937_amps(hz) * cal.i_gain;
                else              voltage = bl0937_volts(hz) * cal.v_gain;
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
        s_reading.cf_pulses = pulses;
        s_reading.p_gain = cal.p_gain;
        portEXIT_CRITICAL(&s_reading_mux);
    }
}

void bl0937_start(void)
{
    // Power core: next to its interrupts, away from the network.
    xTaskCreatePinnedToCore(bl0937_task, "bl0937", 3072, NULL, 6, NULL, CORE_POWER);
}

void bl0937_get(bl0937_reading_t *out)
{
    portENTER_CRITICAL(&s_reading_mux);
    *out = s_reading;
    portEXIT_CRITICAL(&s_reading_mux);
}
