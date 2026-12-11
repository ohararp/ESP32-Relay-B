// Relay controller: the only code that drives the relay GPIO.
//
// Every on/off request names its source. Switching is timed to the mains zero
// crossing when the detector is locked (the drive is issued one relay operate /
// release time before a predicted crossing); without mains it is immediate.
// An overload trip opens the relay and latches until it is cleared by hand.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    RELAY_SRC_BOOT = 0,
    RELAY_SRC_BUTTON,
    RELAY_SRC_WEB,
    RELAY_SRC_MQTT,
    RELAY_SRC_SCHEDULE,
    RELAY_SRC_TIMER,
    RELAY_SRC_OVERLOAD,
    RELAY_SRC_COUNT,
} relay_src_t;

typedef struct {
    bool        on;            // commanded state
    bool        tripped;       // overload trip latched
    bool        zc_synced;     // the last switch was timed to a zero crossing
    relay_src_t src;           // source of the last switch
    uint32_t    since_epoch;   // wall-clock time of the last switch (0 = clock not set then)
    uint32_t    since_s;       // seconds since the last switch
    uint32_t    switch_count;  // switches since boot
} relay_status_t;

typedef struct {
    uint32_t epoch; // 0 = clock was not set
    uint8_t  on;
    uint8_t  src;   // relay_src_t
} relay_event_t;

typedef void (*relay_change_cb_t)(const relay_event_t *ev, void *ctx);

// Configure the GPIO and drive the relay off. Call first thing in app_main.
esp_err_t relay_ctrl_init(int gpio);

// Apply the power-on state from settings. Call after zcd_init().
void relay_ctrl_start(void);

// Request a state. Returns ESP_OK if the relay is (now) in that state,
// ESP_ERR_INVALID_STATE if an overload trip blocks switching on, or
// ESP_ERR_NOT_FINISHED if the last switch was less than 1 s ago.
esp_err_t relay_ctrl_request(bool on, relay_src_t src);

// Toggle (button / web convenience).
esp_err_t relay_ctrl_toggle(relay_src_t src);

bool relay_ctrl_is_on(void);
// Core the timed-switch interrupt runs on, -1 if the timer is not available.
int relay_ctrl_timer_core(void);
void relay_ctrl_get_status(relay_status_t *out);

// Overload: open the relay now and latch. Cleared only by relay_ctrl_clear_trip().
void relay_ctrl_trip(void);
void relay_ctrl_clear_trip(void);

// Called from the requesting task after every switch. Up to 6 listeners.
void relay_ctrl_on_change(relay_change_cb_t cb, void *ctx);

// Add a past event to the history (used to reload it from the SD card at boot).
void relay_ctrl_seed_event(const relay_event_t *ev);

// Copy events with epoch > since (oldest first, up to max). *on_at_since
// receives the state in force at `since`. Returns the number copied.
size_t relay_ctrl_events_since(uint32_t since, relay_event_t *out, size_t max, bool *on_at_since);

const char *relay_src_str(relay_src_t src);
// Inverse of relay_src_str(); unknown names give RELAY_SRC_BOOT.
relay_src_t relay_src_parse(const char *name);

#ifdef __cplusplus
}
#endif
