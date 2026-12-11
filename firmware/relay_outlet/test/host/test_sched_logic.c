#include "check.h"
#include "sched_logic.h"
#include <string.h>

#define SUN 0x01
#define MON 0x02
#define SAT 0x40
#define WEEKDAYS 0x3E
#define EVERY 0x7F

int main(void)
{
    settings_sched_t s;
    memset(&s, 0, sizeof(s));

    // Empty table: nothing.
    CHECK(sched_eval(&s, 1, 7, 0) == -1);

    // Weekdays 07:00 on, 22:30 off.
    s.e[0] = (sched_entry_t){ .enabled = 1, .days = WEEKDAYS, .hour = 7, .minute = 0, .action = 1 };
    s.e[1] = (sched_entry_t){ .enabled = 1, .days = WEEKDAYS, .hour = 22, .minute = 30, .action = 0 };
    CHECK(sched_eval(&s, 1, 7, 0) == 1);     // Monday 07:00
    CHECK(sched_eval(&s, 1, 7, 1) == -1);    // only in its own minute
    CHECK(sched_eval(&s, 1, 6, 59) == -1);
    CHECK(sched_eval(&s, 5, 22, 30) == 0);   // Friday 22:30
    CHECK(sched_eval(&s, 0, 7, 0) == -1);    // Sunday: not a weekday
    CHECK(sched_eval(&s, 6, 7, 0) == -1);    // Saturday

    // Across midnight: Saturday 23:59 on, Sunday 00:00 off are separate days.
    s.e[2] = (sched_entry_t){ .enabled = 1, .days = SAT, .hour = 23, .minute = 59, .action = 1 };
    s.e[3] = (sched_entry_t){ .enabled = 1, .days = SUN, .hour = 0, .minute = 0, .action = 0 };
    CHECK(sched_eval(&s, 6, 23, 59) == 1);
    CHECK(sched_eval(&s, 0, 0, 0) == 0);
    CHECK(sched_eval(&s, 6, 0, 0) == -1);
    CHECK(sched_eval(&s, 0, 23, 59) == -1);

    // A disabled entry is ignored.
    s.e[0].enabled = 0;
    CHECK(sched_eval(&s, 1, 7, 0) == -1);
    s.e[0].enabled = 1;

    // Two entries in the same minute: the later one in the table wins.
    s.e[4] = (sched_entry_t){ .enabled = 1, .days = EVERY, .hour = 7, .minute = 0, .action = 0 };
    CHECK(sched_eval(&s, 1, 7, 0) == 0);
    CHECK(sched_eval(&s, 0, 7, 0) == 0);     // Sunday: only the every-day entry

    // Exactly one result per week for a single-day entry.
    memset(&s, 0, sizeof(s));
    s.e[7] = (sched_entry_t){ .enabled = 1, .days = MON, .hour = 12, .minute = 34, .action = 1 };
    int hits = 0;
    for (int d = 0; d < 7; d++)
        for (int h = 0; h < 24; h++)
            for (int m = 0; m < 60; m++) hits += sched_eval(&s, d, h, m) >= 0;
    CHECK(hits == 1);

    // --- Catch-up ---------------------------------------------------------------------
    settings_sched_t c;
    memset(&c, 0, sizeof(c));
    uint32_t ago = 999;
    CHECK(sched_last_entry(&c, 3, 12, 0, &ago) == -1);          // empty table
    CHECK(sched_catch_up(&c, 3, 12, 0, 1800000000u, 0) == -1);
    // Every day: on 08:00, off 22:00.
    c.e[0] = (sched_entry_t){ .enabled = 1, .days = EVERY, .hour = 8, .minute = 0, .action = 1 };
    c.e[1] = (sched_entry_t){ .enabled = 1, .days = EVERY, .hour = 22, .minute = 0, .action = 0 };
    CHECK(sched_last_entry(&c, 3, 23, 0, &ago) == 0 && ago == 60);       // 23:00: "off" an hour ago
    CHECK(sched_last_entry(&c, 3, 9, 30, &ago) == 1 && ago == 90);       // 09:30: "on" 90 min ago
    CHECK(sched_last_entry(&c, 3, 7, 59, &ago) == 0 && ago == 599);      // 07:59: last night's "off"
    CHECK(sched_last_entry(&c, 0, 0, 0, &ago) == 0 && ago == 120);       // Sunday 00:00: Saturday's "off"
    CHECK(sched_last_entry(&c, 3, 22, 0, &ago) == 0 && ago == 0);        // in its own minute
    // A disabled entry is not seen.
    c.e[1].enabled = 0;
    CHECK(sched_last_entry(&c, 3, 23, 0, &ago) == 1 && ago == 900);
    c.e[1].enabled = 1;
    // Weekdays only: on Sunday the last entry is Friday's "off".
    settings_sched_t wd;
    memset(&wd, 0, sizeof(wd));
    wd.e[0] = (sched_entry_t){ .enabled = 1, .days = WEEKDAYS, .hour = 7, .minute = 0, .action = 1 };
    wd.e[1] = (sched_entry_t){ .enabled = 1, .days = WEEKDAYS, .hour = 22, .minute = 30, .action = 0 };
    CHECK(sched_last_entry(&wd, 0, 12, 0, &ago) == 0 && ago == 1440 + 90 + 720);
    // Two entries in the same minute: the last in the table wins, as when it runs live.
    settings_sched_t tie;
    memset(&tie, 0, sizeof(tie));
    tie.e[0] = (sched_entry_t){ .enabled = 1, .days = EVERY, .hour = 6, .minute = 0, .action = 1 };
    tie.e[3] = (sched_entry_t){ .enabled = 1, .days = EVERY, .hour = 6, .minute = 0, .action = 0 };
    CHECK(sched_last_entry(&tie, 2, 6, 30, &ago) == 0 && ago == 30);

    // Power cut across the "off" at 22:00, back at 23:00. The relay was last switched
    // at 08:00 (the "on" entry): the "off" was missed and is applied.
    const uint32_t now = 1800000000u - 1800000000u % 60 + 17; // 17 s into some minute
    const uint32_t due = now - now % 60 - 60 * 60;
    CHECK(sched_catch_up(&c, 3, 23, 0, now, due - 14 * 3600) == 0);
    // The entry ran before the cut (a switch in its own minute): nothing to do.
    CHECK(sched_catch_up(&c, 3, 23, 0, now, due + 2) == -1);
    CHECK(sched_catch_up(&c, 3, 23, 0, now, due) == -1);
    // Someone switched by hand after the entry: it is not applied over them.
    CHECK(sched_catch_up(&c, 3, 23, 0, now, due + 1800) == -1);
    // One second before it was due does not count as "since".
    CHECK(sched_catch_up(&c, 3, 23, 0, now, due - 1) == 0);
    // The time of the last switch is not known (no clock then): the schedule decides.
    CHECK(sched_catch_up(&c, 3, 23, 0, now, 0) == 0);
    CHECK(sched_catch_up(&c, 3, 9, 30, now, 0) == 1);

    TEST_DONE("sched_logic");
    return 0;
}
