// Relay controller: the only code that drives the relay GPIO.
//
// Every on/off request names its source and passes the same rules
// (relay_logic.h): a latched trip refuses "on", at most one switch per
// second, an optional minimum off time. Switching is timed to the mains zero
// crossing when the detector is locked (the drive is issued one relay operate /
// release time before a predicted crossing); without mains it is immediate.
//
// A trip opens the relay and latches with its cause until it is cleared by
// hand; the latch is kept in flash, so no restart clears it.
//
// A supervisor task applies the power-up rule after the restart delay, opens
// the relay drive when the mains goes while the processor stays up (and
// treats the return like a start-up), and trips on "meter fault" when the
// relay is on and the meter stops reporting.
#pragma once

#include "esp_err.h"
#include "relay_logic.h"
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
    RELAY_SRC_OVERCURRENT,  // the meter chip's over-current signal
    RELAY_SRC_FAULT,        // meter fault: no fresh reading with the relay on
    RELAY_SRC_MAINS_LOST,   // the mains went while the processor kept running
    RELAY_SRC_MAINS_BACK,
    RELAY_SRC_COUNT,
} relay_src_t;

typedef struct {
    bool         on;            // commanded state
    bool         tripped;       // a trip is latched
    trip_cause_t trip_cause;
    float        trip_amps;     // current at the trip (0 if not known)
    bool         zc_synced;     // the last switch was timed to a zero crossing
    relay_src_t  src;           // source of the last switch
    uint32_t     since_epoch;   // wall-clock time of the last switch (0 = clock not set then)
    uint32_t     since_s;       // seconds since the last switch
    uint32_t     switch_count;  // switches since boot
    uint32_t     start_wait_s;  // > 0: the power-up rule acts in this many seconds ...
    bool         start_target;  // ... and will switch to this state
    uint32_t     min_off_left_s;// > 0: "on" is refused for this many seconds more
    bool         crash_hold;    // held off after repeated unplanned restarts
} relay_status_t;

typedef struct {
    uint32_t epoch; // 0 = clock was not set
    uint8_t  on;
    uint8_t  src;   // relay_src_t
} relay_event_t;

typedef void (*relay_change_cb_t)(const relay_event_t *ev, void *ctx);

// Configure the GPIO and drive the relay off. Call first thing in app_main.
esp_err_t relay_ctrl_init(int gpio);

// Restore a saved trip, work out the power-up state and start the supervisor,
// which switches when the restart delay is over. Call after zcd_init().
void relay_ctrl_start(void);

// Request a state. Returns ESP_OK if the relay is (now) in that state,
// ESP_ERR_INVALID_STATE if a trip blocks switching on, or
// ESP_ERR_NOT_FINISHED if it cannot switch yet: less than 1 s since the last
// switch, the minimum off time is running, or (schedule only) the start-up
// wait. *wait_s (may be NULL) then holds the seconds to wait, 0 if under one.
esp_err_t relay_ctrl_request_ex(bool on, relay_src_t src, uint32_t *wait_s);
esp_err_t relay_ctrl_request(bool on, relay_src_t src);

// Toggle (button / web convenience).
esp_err_t relay_ctrl_toggle(relay_src_t src);

bool relay_ctrl_is_on(void);
// Core the timed-switch interrupt runs on, -1 if the timer is not available.
int relay_ctrl_timer_core(void);
void relay_ctrl_get_status(relay_status_t *out);

// Open the relay now and latch, with the cause and the current at that
// moment. Cleared only by relay_ctrl_clear_trip(), which never switches on.
void relay_ctrl_trip(trip_cause_t cause, float amps);
void relay_ctrl_clear_trip(void);

// The pulse task calls this every time it has a reading (meter supervision).
void relay_ctrl_meter_alive(void);

// Called from the switching task after every switch, and for the mains-lost /
// mains-back events. Up to 6 listeners.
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
