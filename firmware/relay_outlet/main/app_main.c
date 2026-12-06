// ESP32-Relay-B metered outlet firmware: start-up.
#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "mdns.h"
#include "nvs_flash.h"

#include "board.h"
#include "i2c_bus.h"
#include "net_wifi.h"
#include "rgb.h"
#include "settings.h"
#include "sntp_time.h"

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

// Buttons B + C held at power-up: start the Wi-Fi setup access point.
static bool setup_requested(void)
{
    for (int i = 0; i < 10; i++) { // must stay held for 1 s
        if (gpio_get_level(BOARD_BTN_B_GPIO) != 0 || gpio_get_level(BOARD_BTN_C_GPIO) != 0) {
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    return true;
}

static void mdns_start(void)
{
    settings_net_t net;
    settings_get_net(&net);
    if (mdns_init() != ESP_OK) {
        ESP_LOGW(TAG, "mDNS init failed");
        return;
    }
    mdns_hostname_set(net.hostname);
    mdns_instance_name_set("ESP32 Relay B outlet");
    mdns_service_add(NULL, "_http", "_tcp", 80, NULL, 0);
    ESP_LOGI(TAG, "mDNS up: http://%s.local/", net.hostname);
}

// If this is a freshly uploaded image, confirm it so the bootloader keeps it.
// Reaching here means start-up completed without a crash.
static void confirm_ota_image(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(running, &state) == ESP_OK &&
        state == ESP_OTA_IMG_PENDING_VERIFY) {
        if (esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) {
            ESP_LOGI(TAG, "new firmware confirmed (running from %s)", running->label);
        }
    }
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
    ESP_ERROR_CHECK(settings_init());

    gpio_setup();
    if (i2c_bus_init(BOARD_I2C_SDA_GPIO, BOARD_I2C_SCL_GPIO) == ESP_OK) {
        probe_bus();
    }
    rgb_init(BOARD_RGB_GPIO);

    sntp_time_setup_tz();
    ESP_ERROR_CHECK(net_wifi_start(setup_requested()));
    sntp_time_start();
    mdns_start();
    confirm_ota_image();

    ESP_LOGI(TAG, "relay_outlet started");
    bool on = false;
    while (true) {
        on = !on;
        gpio_set_level(BOARD_LED_GPIO, on);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}
