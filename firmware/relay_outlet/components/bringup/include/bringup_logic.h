// Board checks: pure logic, host-testable (test/host/test_bringup_logic.c).
//
// The firmware was written before the board existed. These checks look at
// what only the hardware can settle (is every part there, do the meter pulses
// and the zero-cross pulses arrive and look right, is each interrupt on its
// core) and say pass, warning or fail in plain words, at start-up in the log
// and at any time on the web page. A check that cannot be judged yet (no
// mains, no load) says what it is waiting for.
//
// Once a board has passed, its measured values can be locked in as that
// board's record; later runs are compared with the record, so a part that
// drifts (a weakening optocoupler widens the zero-cross pulse) shows up.
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

typedef enum { CHECK_PASS = 0, CHECK_WARN, CHECK_FAIL, CHECK_WAIT } check_status_t;

static inline const char *check_status_str(check_status_t s)
{
    switch (s) {
    case CHECK_PASS: return "pass";
    case CHECK_WARN: return "warn";
    case CHECK_FAIL: return "fail";
    default:         return "wait";
    }
}

// What was measured on a board that passed. All zero = nothing locked in.
typedef struct {
    uint32_t epoch;        // when it was locked in (0 = clock was not set)
    uint32_t zc_width_us;  // zero-cross pulse width
    uint32_t noload_mw;    // power read with the relay off and nothing drawing
    uint32_t voltage_dv;   // mains voltage, 0.1 V
    uint32_t valid;        // BRINGUP_RECORD_MAGIC
} bringup_record_t;

#define BRINGUP_RECORD_MAGIC 0x42524431u

// Everything the checks look at, gathered by bringup.c.
typedef struct {
    // parts
    bool     psram;
    uint32_t flash_mb;
    bool     eeprom, rtc, rtc_time_ok, oled, sd_card, sd_mounted;
    // cores
    int      core_power;          // the core that should hold the power side
    int      meter_isr_core, relay_timer_core;
    int      pulse_task_core, meter_task_core;
    char     strays[48];          // other tasks of this firmware found on the power core, "" = none
    // mains and meter
    bool     mains;               // zero-cross tracker locked
    float    freq_hz;
    uint32_t zc_width_us, zc_refused, zc_refused_width_us, zc_count;
    bool     voltage_measured;    // the meter has had a voltage turn
    float    voltage_v;
    float    power_w;
    bool     relay_on;
    bool     load_seen;
    uint32_t switches;            // since start-up
    bool     last_switch_timed;   // at a zero crossing
    // the rest
    bool     clock_valid;
    bool     wifi;
    int      rssi_dbm;
    bool     unplanned_restart;
    bool     trip_latched;
    float    temp_c;              // hottest board temperature known, NAN-free: < -100 = not known
    bool     test_hooks, sim_build, ap_open;
} bringup_in_t;

typedef struct {
    const char    *id;     // short fixed name, for scripts
    const char    *what;   // what is checked
    check_status_t status;
    char           note[120];
} bringup_check_t;

#define BRINGUP_MAX_CHECKS 24

// Limits
#define BU_ZC_WIDTH_WARN_US   5000  // the tracker refuses above 6000: leave 1 ms of margin
#define BU_ZC_WIDTH_MIN_US    500
#define BU_NOLOAD_MAX_W       1.0f  // half the "load seen" threshold
#define BU_VOLT_MIN           100.0f
#define BU_VOLT_MAX           132.0f

#define BU_ADD(id_, what_, st_, ...)                                   \
    do {                                                               \
        if (n < max) {                                                 \
            out[n].id = id_;                                           \
            out[n].what = what_;                                       \
            out[n].status = st_;                                       \
            snprintf(out[n].note, sizeof(out[n].note), __VA_ARGS__);   \
            n++;                                                       \
        }                                                              \
    } while (0)

// Fill out[] with the checks. rec may be NULL or not valid (nothing locked in).
static inline int bringup_run(const bringup_in_t *in, const bringup_record_t *rec,
                              bringup_check_t *out, int max)
{
    int n = 0;
    bool have_rec = rec && rec->valid == BRINGUP_RECORD_MAGIC;

    // ---- Parts on the low-voltage side (USB power is enough) --------------------
    BU_ADD("psram", "Module memory (PSRAM)", in->psram ? CHECK_PASS : CHECK_WARN,
           in->psram ? "found" : "not found: wrong module? chart history is short");
    BU_ADD("flash", "Module flash", in->flash_mb >= 16 ? CHECK_PASS : CHECK_FAIL, "%lu MB%s",
           (unsigned long)in->flash_mb, in->flash_mb >= 16 ? "" : ": 16 MB needed");
    BU_ADD("eeprom", "EEPROM (U6)", in->eeprom ? CHECK_PASS : CHECK_FAIL,
           in->eeprom ? "found" : "no answer at 0x50: the energy total will not survive a power cut");
    if (!in->rtc) {
        BU_ADD("rtc", "Clock chip (U4)", CHECK_WARN, "not found: no time after a power cut without a network");
    } else {
        BU_ADD("rtc", "Clock chip (U4)", in->rtc_time_ok ? CHECK_PASS : CHECK_WARN,
               in->rtc_time_ok ? "found, time held" : "found, time not set yet (new chip or empty cell)");
    }
    BU_ADD("oled", "Display on J7", in->oled ? CHECK_PASS : CHECK_WARN,
           in->oled ? "found" : "no answer at 0x3C: lead to J7 fitted? (GND, 3V3, SCL, SDA)");
    if (!in->sd_card) {
        BU_ADD("sd", "microSD card", CHECK_WARN, "no card in the socket: nothing is logged");
    } else {
        BU_ADD("sd", "microSD card", in->sd_mounted ? CHECK_PASS : CHECK_FAIL,
               in->sd_mounted ? "mounted" : "card detected but not readable: FAT32? (exFAT is not read)");
    }

    // ---- Cores -------------------------------------------------------------------
    bool isr_ok = in->meter_isr_core == in->core_power && in->relay_timer_core == in->core_power;
    BU_ADD("isr-cores", "Power interrupts on their core", isr_ok ? CHECK_PASS : CHECK_FAIL,
           "meter and zero-cross: core %d, relay timer: core %d (want %d)", in->meter_isr_core,
           in->relay_timer_core, in->core_power);
    bool tasks_ok = in->pulse_task_core == in->core_power && in->meter_task_core == in->core_power;
    if (!tasks_ok) {
        BU_ADD("task-cores", "Meter tasks on their core", CHECK_FAIL, "pulse task: core %d, meter task: core %d (want %d)",
               in->pulse_task_core, in->meter_task_core, in->core_power);
    } else {
        BU_ADD("task-cores", "Meter tasks on their core", in->strays[0] ? CHECK_WARN : CHECK_PASS,
               in->strays[0] ? "also on core %d: %s" : "core %d holds only the meter tasks%s",
               in->core_power, in->strays);
    }

    // ---- Mains side ----------------------------------------------------------------
    if (!in->mains) {
        if (in->zc_refused && in->zc_count == 0) {
            BU_ADD("zero-cross", "Zero-cross detector (ZC1)", CHECK_FAIL,
                   "pulses arrive but are refused: %.1f ms wide (0.3 to 6 accepted)",
                   in->zc_refused_width_us / 1000.0);
        } else if (in->voltage_measured && in->voltage_v > 90.0f) {
            BU_ADD("zero-cross", "Zero-cross detector (ZC1)", CHECK_FAIL,
                   "the meter reads %.0f V but no crossing pulses arrive", (double)in->voltage_v);
        } else {
            BU_ADD("zero-cross", "Zero-cross detector (ZC1)", CHECK_WAIT, "needs mains");
        }
        BU_ADD("frequency", "Mains frequency", CHECK_WAIT, "needs mains");
        BU_ADD("voltage", "Meter: voltage", CHECK_WAIT, "needs mains");
        BU_ADD("no-load", "Meter: reads zero with nothing drawn", CHECK_WAIT, "needs mains");
        BU_ADD("load", "Meter: power pulses with a load", CHECK_WAIT, "needs mains and a load");
    } else {
        // Zero-cross pulse width: the design value is about 1.5 ms.
        check_status_t zs = CHECK_PASS;
        const char *zn = "";
        if (in->zc_width_us > BU_ZC_WIDTH_WARN_US) { zs = CHECK_WARN; zn = ": close to the 6 ms limit"; }
        else if (in->zc_width_us < BU_ZC_WIDTH_MIN_US) { zs = CHECK_WARN; zn = ": very narrow"; }
        else if (have_rec && rec->zc_width_us &&
                 (in->zc_width_us * 10 > rec->zc_width_us * 13 || in->zc_width_us * 13 < rec->zc_width_us * 10)) {
            zs = CHECK_WARN;
            zn = ": moved more than 30 % from the locked-in value";
        } else if (in->zc_refused > in->zc_count / 100 + 3) {
            zs = CHECK_WARN;
            zn = ": pulses are being refused";
        }
        BU_ADD("zero-cross", "Zero-cross detector (ZC1)", zs, "locked, pulse %.2f ms, %lu refused%s",
               in->zc_width_us / 1000.0, (unsigned long)in->zc_refused, zn);

        bool f60 = in->freq_hz > 59.5f && in->freq_hz < 60.5f;
        bool f50 = in->freq_hz > 49.5f && in->freq_hz < 50.5f;
        BU_ADD("frequency", "Mains frequency", (f60 || f50) ? CHECK_PASS : CHECK_FAIL, "%.2f Hz", (double)in->freq_hz);

        if (!in->voltage_measured) {
            BU_ADD("voltage", "Meter: voltage", CHECK_WAIT, "first reading within 2 s of start-up");
        } else if (in->voltage_v < 20.0f) {
            // The classic first-power-up fault: SEL inverted, so CF1 carries current when voltage is asked for.
            BU_ADD("voltage", "Meter: voltage", CHECK_FAIL,
                   "%.1f V: no pulses on CF1 (optocoupler U9?) or SEL polarity inverted", (double)in->voltage_v);
        } else if (in->voltage_v < BU_VOLT_MIN || in->voltage_v > BU_VOLT_MAX) {
            BU_ADD("voltage", "Meter: voltage", CHECK_WARN, "%.1f V: outside 100 to 132, calibrate", (double)in->voltage_v);
        } else {
            BU_ADD("voltage", "Meter: voltage", CHECK_PASS, "%.1f V", (double)in->voltage_v);
        }

        // With the relay off the meter must read (almost) nothing: the alarms for a
        // stuck contact and for "no load" rest on it.
        if (in->relay_on) {
            BU_ADD("no-load", "Meter: reads zero with nothing drawn", CHECK_WAIT, "switch the relay off to check");
        } else if (in->power_w >= 5.0f) {
            BU_ADD("no-load", "Meter: reads zero with nothing drawn", CHECK_FAIL,
                   "%.1f W with the relay off: contact stuck, or the meter reads wrong", (double)in->power_w);
        } else if (in->power_w >= BU_NOLOAD_MAX_W) {
            BU_ADD("no-load", "Meter: reads zero with nothing drawn", CHECK_WARN,
                   "%.2f W with the relay off: above 1 W, the alarm thresholds need a look", (double)in->power_w);
        } else {
            BU_ADD("no-load", "Meter: reads zero with nothing drawn", CHECK_PASS, "%.2f W with the relay off",
                   (double)in->power_w);
        }

        if (!in->relay_on) {
            BU_ADD("load", "Meter: power pulses with a load", CHECK_WAIT, "switch on with a load (a lamp) to check");
        } else if (in->load_seen) {
            BU_ADD("load", "Meter: power pulses with a load", CHECK_PASS, "%.1f W: pulses reach the processor (U8)",
                   (double)in->power_w);
        } else {
            BU_ADD("load", "Meter: power pulses with a load", CHECK_WAIT,
                   "relay on, nothing drawn: plug in a load. If one is on: U8 or the relay");
        }
    }

    if (in->switches == 0) {
        BU_ADD("relay-timing", "Relay switched at a zero crossing", CHECK_WAIT, "switch the relay once");
    } else if (!in->mains) {
        BU_ADD("relay-timing", "Relay switched at a zero crossing", CHECK_WAIT, "needs mains");
    } else {
        BU_ADD("relay-timing", "Relay switched at a zero crossing", in->last_switch_timed ? CHECK_PASS : CHECK_WARN,
               in->last_switch_timed ? "last switch was timed" : "last switch was not timed");
    }

    // ---- The rest ---------------------------------------------------------------------
    BU_ADD("clock", "Clock", in->clock_valid ? CHECK_PASS : CHECK_WARN,
           in->clock_valid ? "set" : "not set: no logging and no schedule until it is");
    if (!in->wifi) {
        BU_ADD("wifi", "Wi-Fi", CHECK_WARN, "not connected");
    } else {
        BU_ADD("wifi", "Wi-Fi", in->rssi_dbm >= -75 ? CHECK_PASS : CHECK_WARN, "%d dBm%s", in->rssi_dbm,
               in->rssi_dbm >= -75 ? "" : ": weak (antenna blister on the case clear?)");
    }
    if (in->temp_c > -100.0f) {
        BU_ADD("temperature", "Board temperature", in->temp_c < 70.0f ? CHECK_PASS : CHECK_WARN, "%.0f C%s",
               (double)in->temp_c, in->temp_c < 70.0f ? "" : ": hot");
    }
    BU_ADD("restart", "Last restart", in->unplanned_restart ? CHECK_WARN : CHECK_PASS,
           in->unplanned_restart ? "not asked for (crash, watchdog or brown-out)" : "normal");
    if (in->trip_latched) BU_ADD("trip", "Trip latch", CHECK_WARN, "a trip is latched: clear it to switch on");
    // A build that must not be left on an outlet in use.
    if (in->sim_build) BU_ADD("build", "Firmware build", CHECK_FAIL, "SIMULATED meter signals: never on this board");
    else if (in->test_hooks || in->ap_open) {
        BU_ADD("build", "Firmware build", CHECK_WARN, "%s%s: not a release build",
               in->test_hooks ? "test hooks " : "", in->ap_open ? "open setup network" : "");
    }

    // ---- Against the locked-in record ----------------------------------------------------
    if (have_rec) {
        BU_ADD("record", "Locked-in record", CHECK_PASS, "pulse %.2f ms, no-load %.2f W, %.1f V",
               rec->zc_width_us / 1000.0, rec->noload_mw / 1000.0, rec->voltage_dv / 10.0);
    } else {
        BU_ADD("record", "Locked-in record", CHECK_WAIT, "none yet: lock in once every check passes on mains");
    }
    return n;
}

// Totals, and the verdict in one word.
static inline void bringup_count(const bringup_check_t *c, int n, int *pass, int *warn, int *fail, int *wait)
{
    *pass = *warn = *fail = *wait = 0;
    for (int i = 0; i < n; i++) {
        if (c[i].status == CHECK_PASS) (*pass)++;
        else if (c[i].status == CHECK_WARN) (*warn)++;
        else if (c[i].status == CHECK_FAIL) (*fail)++;
        else (*wait)++;
    }
}

// May the present values be locked in? Only on mains, with the relay off (the
// no-load reading is part of the record) and with no failed check.
static inline const char *bringup_lock_refusal(const bringup_in_t *in, const bringup_check_t *c, int n)
{
    if (in->sim_build) return "not on a simulated build";
    if (!in->mains) return "needs mains";
    if (!in->voltage_measured) return "no voltage reading yet";
    if (in->relay_on) return "switch the relay off first (the no-load reading is part of the record)";
    for (int i = 0; i < n; i++) {
        if (c[i].status == CHECK_FAIL) return "a check has failed";
    }
    return NULL;
}

static inline bringup_record_t bringup_record_make(const bringup_in_t *in, uint32_t epoch)
{
    bringup_record_t r = {
        .epoch = epoch,
        .zc_width_us = in->zc_width_us,
        .noload_mw = (uint32_t)(in->power_w > 0.0f ? in->power_w * 1000.0f + 0.5f : 0.0f),
        .voltage_dv = (uint32_t)(in->voltage_v * 10.0f + 0.5f),
        .valid = BRINGUP_RECORD_MAGIC,
    };
    return r;
}
