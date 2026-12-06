// ESP32-Relay-B metered outlet firmware: start-up.
#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "nvs_flash.h"

#include "board.h"
#include "i2c_bus.h"
#include "rgb.h"

static const char *TAG = "app";

// The relay must be off before anything else runs.
static void relay_safe_off(void)
{
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << BOARD_RELAY_GPIO,
        .mode = GPIO_MODE_OUTPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
    };
    gpio_config(&io);
    gpio_set_level(BOARD_RELAY_GPIO, 0);
}

static void gpio_setup(void)
{
    gpio_config_t led = {
        .pin_bit_mask = 1ULL << BOARD_LED_GPIO,
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&led);

    gpio_config_t btn = {
        .pin_bit_mask = (1ULL << BOARD_BTN_A_GPIO) | (1ULL << BOARD_BTN_B_GPIO) |
                        (1ULL << BOARD_BTN_C_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&btn);
}

static void probe_bus(void)
{
    int found = 0;
    for (uint16_t addr = 0x08; addr <= 0x77; addr++) {
        if (i2c_bus_probe(addr) == ESP_OK) {
            ESP_LOGI(TAG, "I2C device at 0x%02X", addr);
            found++;
        }
    }
    ESP_LOGI(TAG, "I2C scan: %d device(s)", found);
}

void app_main(void)
{
    relay_safe_off();

    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    gpio_setup();
    if (i2c_bus_init(BOARD_I2C_SDA_GPIO, BOARD_I2C_SCL_GPIO) == ESP_OK) {
        probe_bus();
    }
    rgb_init(BOARD_RGB_GPIO);

    ESP_LOGI(TAG, "relay_outlet started");
    bool on = false;
    while (true) {
        on = !on;
        gpio_set_level(BOARD_LED_GPIO, on);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}
