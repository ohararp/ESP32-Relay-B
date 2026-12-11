#include "sim_signals.h"

#include "sdkconfig.h"

#if CONFIG_OUTLET_SIM_SIGNALS

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "esp_log.h"

#include "bl0937_calc.h"
#include "board.h"
#include "cores.h"

static const char *TAG = "sim";

// Simulated load: 120 V, 8.333 A, 1000 W at 60 Hz.
#define SIM_VOLTS  120.0
#define SIM_AMPS   8.333
#define SIM_WATTS  1000.0

static void channel(ledc_timer_t timer, ledc_channel_t ch, int gpio, uint32_t hz,
                    ledc_timer_bit_t bits, uint32_t duty)
{
    ledc_timer_config_t t = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .timer_num = timer,
        .duty_resolution = bits,
        .freq_hz = hz,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&t));
    ledc_channel_config_t c = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = ch,
        .timer_sel = timer,
        .gpio_num = gpio,
        .duty = duty,
    };
    ESP_ERROR_CHECK(ledc_channel_config(&c));
    gpio_input_enable(gpio); // keep the pin readable by the input ISR
}

static void sim_task(void *arg)
{
    int last = -1;
    for (;;) {
        // The meter driver selects what CF1 carries; follow it like the chip does.
        int sel = gpio_get_level(BOARD_SEL_GPIO); // 1 = current (inverted by U10 on the board)
        if (sel != last) {
            double hz = sel ? SIM_AMPS * BL0937_HZ_PER_A : SIM_VOLTS * BL0937_HZ_PER_V;
            ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_1, (uint32_t)(hz + 0.5));
            last = sel;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void sim_signals_start(void)
{
    ESP_LOGW(TAG, "SIMULATED meter and zero-cross signals: %.0f V %.3f A %.0f W 60 Hz. "
                  "Never use this build on the ESP32-Relay-B board.",
             SIM_VOLTS, SIM_AMPS, SIM_WATTS);
    // CF: active power, 50 % duty
    channel(LEDC_TIMER_0, LEDC_CHANNEL_0, BOARD_CF_GPIO,
            (uint32_t)(SIM_WATTS * BL0937_HZ_PER_W + 0.5), LEDC_TIMER_10_BIT, 512);
    // CF1: voltage or current
    channel(LEDC_TIMER_1, LEDC_CHANNEL_1, BOARD_CF1_GPIO,
            (uint32_t)(SIM_VOLTS * BL0937_HZ_PER_V + 0.5), LEDC_TIMER_10_BIT, 512);
    // Zero-cross: 120 pulses per second, 1.5 ms wide (18 % of 8.33 ms)
    channel(LEDC_TIMER_2, LEDC_CHANNEL_2, BOARD_ZCD_GPIO, 120, LEDC_TIMER_13_BIT, 8192 * 18 / 100);
    xTaskCreatePinnedToCore(sim_task, "sim", 3072, NULL, 4, NULL, CORE_SYSTEM);
}

#else

void sim_signals_start(void) {}

#endif
