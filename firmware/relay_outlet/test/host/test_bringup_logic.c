#include "check.h"
#include "bringup_logic.h"
#include <string.h>

static const bringup_check_t *find(const bringup_check_t *c, int n, const char *id)
{
    for (int i = 0; i < n; i++) if (strcmp(c[i].id, id) == 0) return &c[i];
    return NULL;
}
static check_status_t st(const bringup_check_t *c, int n, const char *id)
{
    const bringup_check_t *x = find(c, n, id);
    CHECK(x != NULL);
    return x->status;
}

// A good board on mains, relay off, nothing plugged in.
static bringup_in_t good(void)
{
    bringup_in_t in;
    memset(&in, 0, sizeof(in));
    in.psram = true; in.flash_mb = 16; in.eeprom = in.rtc = in.rtc_time_ok = in.oled = true;
    in.sd_card = in.sd_mounted = true;
    in.core_power = 1; in.meter_isr_core = in.relay_timer_core = 1;
    in.pulse_task_core = in.meter_task_core = 1;
    in.mains = true; in.freq_hz = 60.01f; in.zc_width_us = 1500; in.zc_count = 5000;
    in.voltage_measured = true; in.voltage_v = 120.4f; in.power_w = 0.0f;
    in.clock_valid = true; in.wifi = true; in.rssi_dbm = -58; in.temp_c = 31.0f;
    return in;
}

int main(void)
{
    bringup_check_t c[BRINGUP_MAX_CHECKS];
    int pass, warn, fail, wait;

    // --- A good board: nothing fails, nothing warns; three checks wait for a person
    bringup_in_t in = good();
    int n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(n > 12 && n <= BRINGUP_MAX_CHECKS);
    bringup_count(c, n, &pass, &warn, &fail, &wait);
    CHECK(fail == 0 && warn == 0);
    CHECK(wait == 3); // a load, one relay switch, the record
    CHECK(st(c, n, "load") == CHECK_WAIT && st(c, n, "relay-timing") == CHECK_WAIT);
    CHECK(st(c, n, "record") == CHECK_WAIT);
    for (int i = 0; i < n; i++) CHECK(strlen(c[i].note) > 0 && strlen(c[i].note) < sizeof(c[i].note) - 1);
    // Every id is there once.
    for (int i = 0; i < n; i++) for (int j = i + 1; j < n; j++) CHECK(strcmp(c[i].id, c[j].id) != 0);

    // With a lamp on and the relay switched once at a crossing: those pass.
    in.relay_on = true; in.load_seen = true; in.power_w = 98.5f; in.switches = 1; in.last_switch_timed = true;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "load") == CHECK_PASS && st(c, n, "relay-timing") == CHECK_PASS);
    CHECK(st(c, n, "no-load") == CHECK_WAIT); // cannot be judged with the relay on

    // --- USB power only, no mains: the mains checks wait, nothing fails
    in = good();
    in.mains = false; in.freq_hz = 0; in.zc_width_us = 0; in.zc_count = 0; in.voltage_measured = true; in.voltage_v = 0;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    bringup_count(c, n, &pass, &warn, &fail, &wait);
    CHECK(fail == 0);
    CHECK(st(c, n, "zero-cross") == CHECK_WAIT && st(c, n, "voltage") == CHECK_WAIT);
    CHECK(st(c, n, "frequency") == CHECK_WAIT && st(c, n, "no-load") == CHECK_WAIT);
    CHECK(st(c, n, "eeprom") == CHECK_PASS && st(c, n, "isr-cores") == CHECK_PASS);

    // --- The faults the first power-up is most likely to show
    // Zero-cross pulses too wide for the tracker (weak optocoupler): never locks.
    in = good();
    in.mains = false; in.zc_count = 0; in.zc_refused = 700; in.zc_refused_width_us = 7200;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_FAIL);
    CHECK(strstr(find(c, n, "zero-cross")->note, "7.2 ms") != NULL);
    // No crossing pulses at all although the meter sees the mains.
    in = good();
    in.mains = false; in.zc_count = 0;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_FAIL);
    // Pulse wide but still accepted: a warning.
    in = good();
    in.zc_width_us = 5400;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_WARN);
    // Voltage reads a few volts: SEL polarity or no CF1 pulses.
    in = good();
    in.voltage_v = 4.2f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "voltage") == CHECK_FAIL);
    CHECK(strstr(find(c, n, "voltage")->note, "SEL") != NULL);
    // Voltage plausible but off: calibrate.
    in.voltage_v = 96.0f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "voltage") == CHECK_WARN);
    // Not measured yet.
    in.voltage_measured = false;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "voltage") == CHECK_WAIT);
    // Power read with the relay off.
    in = good();
    in.power_w = 0.6f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "no-load") == CHECK_PASS);
    in.power_w = 1.4f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "no-load") == CHECK_WARN);
    in.power_w = 60.0f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "no-load") == CHECK_FAIL);
    // Relay on with a load plugged in but no power pulses: waits, and says where to look.
    in = good();
    in.relay_on = true; in.load_seen = false;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "load") == CHECK_WAIT);
    CHECK(strstr(find(c, n, "load")->note, "U8") != NULL);
    // 50 Hz mains is fine; 55 Hz is not mains.
    in = good();
    in.freq_hz = 50.02f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "frequency") == CHECK_PASS);
    in.freq_hz = 55.0f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "frequency") == CHECK_FAIL);

    // --- Cores
    in = good();
    in.meter_isr_core = 0;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "isr-cores") == CHECK_FAIL);
    in = good();
    in.relay_timer_core = -1; // timer could not be created
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "isr-cores") == CHECK_FAIL);
    in = good();
    in.meter_task_core = 0;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "task-cores") == CHECK_FAIL);
    in = good();
    strcpy(in.strays, "httpd, ui");
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "task-cores") == CHECK_WARN);
    CHECK(strstr(find(c, n, "task-cores")->note, "httpd") != NULL);

    // --- Parts
    in = good();
    in.eeprom = false; in.rtc = false; in.oled = false; in.sd_card = false; in.sd_mounted = false;
    in.psram = false; in.flash_mb = 8;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "eeprom") == CHECK_FAIL && st(c, n, "flash") == CHECK_FAIL);
    CHECK(st(c, n, "rtc") == CHECK_WARN && st(c, n, "oled") == CHECK_WARN);
    CHECK(st(c, n, "sd") == CHECK_WARN && st(c, n, "psram") == CHECK_WARN);
    in = good();
    in.sd_mounted = false; // a card is in but cannot be read (exFAT)
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "sd") == CHECK_FAIL);
    in = good();
    in.rtc_time_ok = false;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "rtc") == CHECK_WARN);

    // --- Builds that must not stay on an outlet
    in = good();
    in.sim_build = true;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "build") == CHECK_FAIL);
    in = good();
    in.test_hooks = true;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "build") == CHECK_WARN);
    in = good();
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(find(c, n, "build") == NULL); // a release build has no such line
    in.unplanned_restart = true; in.trip_latched = true; in.wifi = false; in.clock_valid = false; in.temp_c = 78;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "restart") == CHECK_WARN && st(c, n, "trip") == CHECK_WARN);
    CHECK(st(c, n, "wifi") == CHECK_WARN && st(c, n, "clock") == CHECK_WARN);
    CHECK(st(c, n, "temperature") == CHECK_WARN);

    // --- Locking in
    in = good();
    in.power_w = 0.3f;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) == NULL);
    bringup_record_t rec = bringup_record_make(&in, 1800000000u);
    CHECK(rec.valid == BRINGUP_RECORD_MAGIC && rec.zc_width_us == 1500);
    CHECK(rec.noload_mw == 300 && rec.voltage_dv == 1204 && rec.epoch == 1800000000u);
    // Refused: relay on, no mains, a failed check, a simulated build.
    in.relay_on = true;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) != NULL);
    in = good(); in.mains = false;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) != NULL);
    in = good(); in.eeprom = false;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) != NULL);
    in = good(); in.sim_build = true;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) != NULL);
    // A warning does not stop it (no display fitted, weak Wi-Fi).
    in = good(); in.oled = false; in.rssi_dbm = -80;
    n = bringup_run(&in, NULL, c, BRINGUP_MAX_CHECKS);
    CHECK(bringup_lock_refusal(&in, c, n) == NULL);

    // --- Against the record: the same values pass; a pulse that has widened by half warns
    in = good();
    n = bringup_run(&in, &rec, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "record") == CHECK_PASS && st(c, n, "zero-cross") == CHECK_PASS);
    in.zc_width_us = 2300;
    n = bringup_run(&in, &rec, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_WARN);
    in.zc_width_us = 1800; // within 30 %
    n = bringup_run(&in, &rec, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_PASS);
    // A record that is not valid is ignored.
    bringup_record_t blank = {0};
    in.zc_width_us = 2300;
    n = bringup_run(&in, &blank, c, BRINGUP_MAX_CHECKS);
    CHECK(st(c, n, "zero-cross") == CHECK_PASS && st(c, n, "record") == CHECK_WAIT);

    // The list never overruns a short buffer.
    CHECK(bringup_run(&in, NULL, c, 3) == 3);

    TEST_DONE("bringup_logic");
    return 0;
}
