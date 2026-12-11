// Schedule evaluation: pure logic, host-testable.
#pragma once

#include "settings.h"

// What the schedule asks for at local time (wday 0 = Sunday, hour, minute):
// 1 = switch on, 0 = switch off, -1 = nothing. If several enabled entries
// match the same minute, the last one in the table wins.
static inline int sched_eval(const settings_sched_t *s, int wday, int hour, int minute)
{
    int action = -1;
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        const sched_entry_t *e = &s->e[i];
        if (!e->enabled) continue;
        if (!(e->days & (1u << wday))) continue;
        if (e->hour != hour || e->minute != minute) continue;
        action = e->action ? 1 : 0;
    }
    return action;
}

// ---- Catch-up ----------------------------------------------------------------
// The scheduler acts in the minute an entry names. An entry that passes while
// the outlet has no power or no clock would be lost: after a power cut across
// an "off" entry the load would stay on until the next day.

// The most recent enabled entry at or before the given local time, looking
// back one week. *ago_min receives the minutes since it was due (0 = this
// minute). Returns its action (1 = on, 0 = off) or -1 if the table is empty.
// Entries due in the same minute: the last in the table wins, as in sched_eval().
static inline int sched_last_entry(const settings_sched_t *s, int wday, int hour, int minute,
                                   uint32_t *ago_min)
{
    const int week = 7 * 1440;
    int now = wday * 1440 + hour * 60 + minute;
    int action = -1, best = week;
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        const sched_entry_t *e = &s->e[i];
        if (!e->enabled) continue;
        for (int d = 0; d < 7; d++) {
            if (!(e->days & (1u << d))) continue;
            int ago = (now - (d * 1440 + e->hour * 60 + e->minute) + week) % week;
            if (ago <= best) {
                best = ago;
                action = e->action ? 1 : 0;
            }
        }
    }
    if (action >= 0 && ago_min) *ago_min = (uint32_t)best;
    return action;
}

// Once, when the clock becomes valid after start-up: the action of the entry
// that was missed, or -1 if there is nothing to catch up. The entry counts as
// missed when nobody has switched the relay since it was due: a switch at or
// after that minute means the entry ran, or someone has overridden it.
// last_switch_epoch = wall-clock time of the last switch, 0 = not known.
static inline int sched_catch_up(const settings_sched_t *s, int wday, int hour, int minute,
                                 uint32_t now_epoch, uint32_t last_switch_epoch)
{
    uint32_t ago = 0;
    int action = sched_last_entry(s, wday, hour, minute, &ago);
    if (action < 0) return -1;
    uint32_t due = now_epoch - now_epoch % 60 - ago * 60; // start of the minute it was due
    if (last_switch_epoch != 0 && last_switch_epoch >= due) return -1;
    return action;
}
