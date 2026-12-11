#include "check.h"
#include "settings_json.h"

int main(void)
{
    settings_outlet_t o = { .power_on = 2, .zc_enable = 1, .overload_s = 10, .zc_lead_on_us = 8000,
                            .zc_lead_off_us = 5000, .overload_a = 16.0f, .price_per_kwh = 0.1534f,
                            .log_period_min = 10, .restart_delay_s = 5, .min_off_s = 30,
                            .expect_w = 20, .expect_s = 10 };
    settings_cal_t c = { .v_gain = 1.01234f, .i_gain = 0.98765f, .p_gain = 1.00001f };
    settings_sched_t s;
    memset(&s, 0, sizeof(s));
    s.e[0] = (sched_entry_t){ .enabled = 1, .days = 0x3E, .hour = 7, .minute = 0, .action = 1 };
    s.e[7] = (sched_entry_t){ .enabled = 1, .days = 0x7F, .hour = 22, .minute = 30, .action = 0 };

    // The whole file fits, with room to spare, and says what it is.
    char buf[SETTINGS_JSON_MAX];
    size_t n = settings_json_write(buf, sizeof(buf), &o, &c, &s);
    CHECK(n > 0 && n < SETTINGS_JSON_MAX - 200);
    CHECK(strlen(buf) == n);
    CHECK(strstr(buf, "\"format\":\"relay_outlet_settings\"") != NULL);
    // Nothing of the network is in it.
    CHECK(strstr(buf, "pass") == NULL && strstr(buf, "ssid") == NULL && strstr(buf, "mqtt") == NULL);
    // Too small a buffer is reported, not cut short.
    char small[64];
    CHECK(settings_json_write(small, sizeof(small), &o, &c, &s) == 0);

    // Round trip: every value comes back.
    settings_outlet_t o2 = {0};
    settings_cal_t c2 = {0};
    settings_sched_t s2;
    memset(&s2, 0xFF, sizeof(s2));
    CHECK(settings_json_read(buf, &o2, &c2, &s2));
    CHECK(o2.power_on == 2 && o2.zc_enable == 1 && o2.overload_s == 10);
    CHECK(o2.zc_lead_on_us == 8000 && o2.zc_lead_off_us == 5000);
    CHECK_NEAR(o2.overload_a, 16.0, 0.01);
    CHECK_NEAR(o2.price_per_kwh, 0.1534, 0.00005);
    CHECK(o2.log_period_min == 10 && o2.restart_delay_s == 5 && o2.min_off_s == 30);
    CHECK(o2.expect_w == 20 && o2.expect_s == 10);
    CHECK_NEAR(c2.v_gain, 1.01234, 0.00001);
    CHECK_NEAR(c2.i_gain, 0.98765, 0.00001);
    CHECK_NEAR(c2.p_gain, 1.00001, 0.00001);
    CHECK(memcmp(&s, &s2, sizeof(s)) == 0);

    // Not a settings file: refused and nothing touched.
    settings_outlet_t keep = o;
    CHECK(!settings_json_read("", &o2, &c2, &s2));
    CHECK(!settings_json_read("epoch,iso8601,relay\n1,2,3\n", &o2, &c2, &s2));
    CHECK(!settings_json_read("{\"format\":\"something_else\",\"power_on\":0}", &o2, &c2, &s2));
    CHECK(!settings_json_read("{\"power_on\":0}", &o2, &c2, &s2));
    CHECK(memcmp(&keep, &o, sizeof(o)) == 0);
    CHECK(o2.power_on == 2);

    // A file from an older firmware (fewer values): what is absent keeps its value.
    settings_outlet_t o3 = o;
    settings_cal_t c3 = c;
    settings_sched_t s3 = s;
    CHECK(settings_json_read("{ \"format\" : \"relay_outlet_settings\", \"version\":1,\n"
                             "  \"power_on\" : 0, \"overload_a\": 12.5 }", &o3, &c3, &s3));
    CHECK(o3.power_on == 0);
    CHECK_NEAR(o3.overload_a, 12.5, 0.01);
    CHECK(o3.restart_delay_s == 5 && o3.log_period_min == 10);
    CHECK(memcmp(&s3, &s, sizeof(s)) == 0);

    // Hand-edited nonsense: negative numbers and text are skipped, schedule fields are limited.
    settings_outlet_t o4 = o;
    settings_sched_t s4 = s;
    CHECK(settings_json_read("{\"format\":\"relay_outlet_settings\",\"overload_s\":-5,"
                             "\"min_off_s\":\"abc\",\"sched1\":\"1,255,99,99,7\",\"sched2\":\"1,2\"}",
                             &o4, &c3, &s4));
    CHECK(o4.overload_s == 10 && o4.min_off_s == 30);
    CHECK(s4.e[1].enabled == 1 && s4.e[1].days == 0x7F && s4.e[1].hour == 23 &&
          s4.e[1].minute == 59 && s4.e[1].action == 1);
    CHECK(s4.e[2].enabled == 0); // incomplete entry: left as it was

    // A name that only appears inside a value is not taken for a key.
    double d = 0;
    CHECK(!settings_json_num("{\"note\":\"power_on\",\"x\":3}", "power_on", &d));
    CHECK(settings_json_num("{\"note\":\"power_on\", \"power_on\" : 1}", "power_on", &d) && d == 1);

    TEST_DONE("settings_json");
    return 0;
}
