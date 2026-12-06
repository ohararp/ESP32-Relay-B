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
