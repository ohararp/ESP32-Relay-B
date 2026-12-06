#include "ui.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"

#include "board.h"
#include "relay_ctrl.h"

static const char *TAG = "ui";

#define POLL_MS     20
#define HOLD_TICKS  (1500 / POLL_MS) // a press this long is a "hold"

typedef struct {
    int  gpio;
    int  ticks;     // consecutive polls with the button down
    bool held_sent; // hold already reported for this press
} button_t;

typedef enum { BTN_NONE, BTN_TAP, BTN_HOLD } btn_event_t;

// Buttons are active low. A tap is reported on release (2 polls = 40 ms debounce),
// a hold once after 1.5 s; the release after a hold reports nothing.
static btn_event_t button_poll(button_t *b)
{
    bool down = gpio_get_level(b->gpio) == 0;
    if (down) {
        b->ticks++;
        if (b->ticks >= HOLD_TICKS && !b->held_sent) {
            b->held_sent = true;
            return BTN_HOLD;
        }
        return BTN_NONE;
    }
    btn_event_t ev = (b->ticks >= 2 && !b->held_sent) ? BTN_TAP : BTN_NONE;
    b->ticks = 0;
    b->held_sent = false;
    return ev;
}

static void on_button_a(void)
{
    relay_status_t st;
    relay_ctrl_get_status(&st);
    if (st.tripped) {
        // First press after an overload only acknowledges it; the relay stays off.
        relay_ctrl_clear_trip();
        ESP_LOGI(TAG, "overload trip cleared");
        return;
    }
    relay_ctrl_toggle(RELAY_SRC_BUTTON);
}

static void ui_task(void *arg)
{
    button_t a = { .gpio = BOARD_BTN_A_GPIO };
    int tick = 0;
    for (;;) {
        if (button_poll(&a) == BTN_TAP) on_button_a();

        // Green status LED: 1 Hz heartbeat.
        gpio_set_level(BOARD_LED_GPIO, (tick / (500 / POLL_MS)) & 1);
        tick++;
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

void ui_start(void)
{
    xTaskCreate(ui_task, "ui", 4096, NULL, 3, NULL);
}
