// Relay decisions: pure logic, host-testable (test/host/test_relay_logic.c).
// relay_ctrl.c holds the state, the lock and the pin; the rules are here.
#pragma once

#include <stdbool.h>
#include <stdint.h>

// Why the relay was tripped. Kept in flash with the latch.
typedef enum {
    TRIP_NONE = 0,
    TRIP_OVERLOAD,     // current above the limit for the delay
    TRIP_OVERCURRENT,  // the meter chip's over-current signal
    TRIP_METER_FAULT,  // relay on and no fresh reading from the meter
    TRIP_COUNT,
} trip_cause_t;

static inline const char *trip_cause_str(trip_cause_t c)
{
    switch (c) {
    case TRIP_OVERLOAD:    return "overload";
    case TRIP_OVERCURRENT: return "over-current";
    case TRIP_METER_FAULT: return "meter-fault";
    default:               return "none";
    }
}

#define RELAY_MIN_TOGGLE_US   1000000LL  // contact protection: at most one switch per second
#define RELAY_LOCK_WAIT_US    250000LL   // after start-up: time given to the zero-cross tracker
#define RELAY_STALE_MS        3000u      // relay on and no meter reading for this long: fault
#define RELAY_CRASH_LIMIT     3          // unplanned restarts in a row before the relay is held off

// ---- A request to switch ----------------------------------------------------
typedef enum {
    RELAY_ACT_SWITCH = 0,      // do it
    RELAY_ACT_NONE,            // already in that state
    RELAY_ACT_REFUSE_TRIP,     // a trip is latched: will not switch on
    RELAY_ACT_REFUSE_RATE,     // switched less than a second ago
    RELAY_ACT_REFUSE_MIN_OFF,  // minimum off time still running: *wait_s seconds left
    RELAY_ACT_WAIT_START,      // the start-up wait is running and this source waits for it
} relay_act_t;

typedef struct {
    bool    on;              // commanded state
    bool    tripped;
    bool    start_wait;      // the power-up rule (or the return of the mains) is still waiting
    int64_t last_switch_us;  // time of the last switch
    int64_t last_off_us;     // time the relay was last opened
    bool    ever_off;        // last_off_us is meaningful
} relay_state_t;

// `by_hand`: someone is at the outlet or its page (button, web, MQTT, the
// countdown they started). Such a request overrides the start-up wait; the
// schedule waits for it. Opening is never refused except by the 1 s rule.
static inline relay_act_t relay_decide(const relay_state_t *s, bool want_on, bool by_hand,
                                       int64_t now_us, uint32_t min_off_s, uint32_t *wait_s)
{
    if (wait_s) *wait_s = 0;
    if (want_on && s->tripped) return RELAY_ACT_REFUSE_TRIP;
    if (want_on && s->start_wait && !by_hand) return RELAY_ACT_WAIT_START;
    if (want_on == s->on) return RELAY_ACT_NONE;
    if (now_us - s->last_switch_us < RELAY_MIN_TOGGLE_US) return RELAY_ACT_REFUSE_RATE;
    if (want_on && s->ever_off && min_off_s) {
        int64_t left = (int64_t)min_off_s * 1000000LL - (now_us - s->last_off_us);
        if (left > 0) {
            if (wait_s) *wait_s = (uint32_t)((left + 999999) / 1000000);
            return RELAY_ACT_REFUSE_MIN_OFF;
        }
    }
    return RELAY_ACT_SWITCH;
}

// ---- State at power-up -------------------------------------------------------
// rule: 0 = stay off, 1 = switch on, 2 = as before (settings.h power_on_t).
// A software restart (firmware upload, restart from the page) always returns
// to the previous state. A latched trip or too many unplanned restarts in a
// row keep the relay off whatever the rule says.
static inline bool relay_power_up_target(bool soft_restart, int rule, bool last_on,
                                         bool tripped, bool crash_hold)
{
    if (tripped || crash_hold) return false;
    if (soft_restart) return last_on;
    return rule == 1 || (rule == 2 && last_on);
}

// Count of unplanned restarts in a row. `valid`: the count survived (it lives
// in memory that a power cut clears). A planned restart or a power cut starts
// again at zero.
static inline uint32_t relay_crash_count(bool valid, bool unplanned, uint32_t count)
{
    if (!valid || !unplanned) return 0;
    return count < UINT32_MAX ? count + 1 : count;
}

// ---- The wait before the power-up rule acts ---------------------------------
// After a power cut or an unplanned restart the rule waits for the restart
// delay; after a software restart only for the zero-cross tracker. The wait
// is counted with the mains present: once the mains has been seen, an
// interruption starts the wait again from its return. On USB power alone the
// mains is never seen and the wait simply runs out (bench use).
typedef struct {
    bool    active;
    bool    target_on;
    bool    mains_seen;
    int64_t start_us;
    int64_t deadline_us;
    int64_t delay_us;
} relay_wait_t;

static inline void relay_wait_begin(relay_wait_t *w, bool target_on, int64_t now_us, int64_t delay_us)
{
    w->active = true;
    w->target_on = target_on;
    w->mains_seen = false;
    w->start_us = now_us;
    w->delay_us = delay_us;
    w->deadline_us = now_us + delay_us;
}

// Call every few milliseconds. True once: the wait is over, act on target_on.
static inline bool relay_wait_step(relay_wait_t *w, bool mains, int64_t now_us)
{
    if (!w->active) return false;
    if (mains) {
        w->mains_seen = true;
    } else {
        if (w->mains_seen) { // interrupted: count again from the return of the mains
            w->deadline_us = now_us + w->delay_us;
            return false;
        }
        if (now_us - w->start_us < RELAY_LOCK_WAIT_US) return false; // tracker not locked yet
    }
    if (now_us < w->deadline_us) return false;
    w->active = false;
    return true;
}

static inline uint32_t relay_wait_left_s(const relay_wait_t *w, int64_t now_us)
{
    if (!w->active) return 0;
    int64_t left = w->deadline_us - now_us;
    return left > 0 ? (uint32_t)((left + 999999) / 1000000) : 1;
}

// ---- Has the mains gone? -------------------------------------------------------
// The zero-cross tracker drops its lock for one missed or garbled pulse and
// needs 8 good half-cycles to lock again. That is right for timing a switch
// and wrong for deciding that the mains has gone: the relay would be opened,
// and the load dropped for the restart delay, over a single glitch. So:
// "gone" needs RELAY_MAINS_GONE_US with no crossing at all (seven half-cycles
// at 60 Hz); "back" needs the tracker locked again.
#define RELAY_MAINS_GONE_US 60000

static inline bool relay_mains_present(bool was_present, bool locked, int64_t crossing_age_us)
{
    if (was_present) return crossing_age_us <= RELAY_MAINS_GONE_US;
    return locked;
}

// ---- Meter supervision -------------------------------------------------------
// The pulse task reports in every time it has a reading. Relay on and no
// report for RELAY_STALE_MS: the overload cutoff is blind, so open and latch.
// Nothing is judged before the first report (start-up).
static inline bool relay_meter_stale(bool relay_on, bool reported, uint32_t now_ms, uint32_t last_report_ms)
{
    return relay_on && reported && (uint32_t)(now_ms - last_report_ms) > RELAY_STALE_MS;
}
