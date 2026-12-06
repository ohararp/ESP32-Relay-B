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

    TEST_DONE("sched_logic");
    return 0;
}
