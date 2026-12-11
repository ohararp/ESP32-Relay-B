// Local user interface: three side buttons, the lid OLED, the status LEDs.
//
// Buttons (normal):  A  toggle the relay (after a trip: first press clears the trip)
//                    B  next page; hold 1.5 s: settings menu
//                       (on the Network page: hold shows the access code for the web page)
//                    C  graph page: next range; other pages: display off; hold 1.5 s: close the SD card
// Buttons (menu):    A  +      C  -      B  next item; hold 1.5 s or 15 s idle: save and leave
//
// Display preservation: the panel is switched off after the display timeout and
// any button lights it again (B and C then only wake it; A also switches, so the
// relay can always be operated). While lit, the whole picture is moved by one
// pixel every minute through a 5 x 2 pattern, so no pixel shows the same thing
// for long. All content stays inside OLED_SAFE_W x OLED_SAFE_H (124 x 63).
#include "ui.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "board.h"
#include "access.h"
#include "cores.h"
#include "live_buf.h"
#include "meter.h"
#include "mqtt_ha.h"
#include "net_wifi.h"
#include "oled.h"
#include "relay_ctrl.h"
#include "rgb.h"
#include "scheduler.h"
#include "sd_log.h"
#include "settings.h"
#include "sntp_time.h"
#include "storage.h"
#include "zcd.h"

static const char *TAG = "ui";

#define POLL_MS        20
#define HOLD_TICKS     (1500 / POLL_MS)  // a press this long is a "hold"
#define REPEAT_START   (500 / POLL_MS)   // menu +/-: auto-repeat after 0.5 s ...
#define REPEAT_EVERY   (100 / POLL_MS)   // ... every 0.1 s
#define MENU_IDLE_MS   15000
#define RGB_LEVEL      24                // status colour brightness (0..255)
#define SHIFT_STEP_S   60                // burn-in shift: one pixel per minute
#define SETUP_LIT_S    600               // setup instructions stay up for 10 min after start
#define UI_W           OLED_SAFE_W       // usable width (the shift needs the rest)

typedef enum { PAGE_POWER, PAGE_ENERGY, PAGE_GRAPH, PAGE_NET, PAGE_COUNT } page_t;
typedef enum { RANGE_LIVE, RANGE_DAY, RANGE_WEEK, RANGE_COUNT } range_t;
typedef enum { MENU_POWER_ON, MENU_RESTART_DELAY, MENU_MIN_OFF, MENU_TIMER, MENU_OVERLOAD, MENU_DISPLAY,
               MENU_WIFI, MENU_COUNT } menu_item_t;

static const uint16_t TIMER_MINUTES[] = { 0, 5, 10, 15, 30, 60, 120, 240, 480 };
#define TIMER_OPTIONS ((int)(sizeof(TIMER_MINUTES) / sizeof(TIMER_MINUTES[0])))
// Restart delay and minimum off time are stepped through these (seconds).
static const uint16_t DELAY_S[] = { 0, 5, 10, 20, 30, 60, 120, 300, 600 };
#define DELAY_OPTIONS ((int)(sizeof(DELAY_S) / sizeof(DELAY_S[0])))

// Next value up or down the DELAY_S list from wherever the setting is now.
static uint16_t delay_step(uint16_t cur, int dir)
{
    if (dir > 0) {
        for (int i = 0; i < DELAY_OPTIONS; i++) if (DELAY_S[i] > cur) return DELAY_S[i];
        return DELAY_S[DELAY_OPTIONS - 1];
    }
    for (int i = DELAY_OPTIONS - 1; i >= 0; i--) if (DELAY_S[i] < cur) return DELAY_S[i];
    return DELAY_S[0];
}

// Shared between the button task and the display task (single-word values).
static volatile int s_page;
static volatile int s_range;
static volatile bool s_menu_active;
static volatile int s_menu_item;
static volatile int64_t s_msg_until_us;
static char s_msg[17];

static struct {
    settings_outlet_t outlet;
    int timer_idx;
    int display; // oled_policy_t
    int wifi_setup;
} s_menu;

static void message(const char *text)
{
    strlcpy(s_msg, text, sizeof(s_msg));
    s_msg_until_us = esp_timer_get_time() + 3000000;
}

// ---------------------------------------------------------------------------
// Buttons
// ---------------------------------------------------------------------------
typedef struct {
    int  gpio;
    int  ticks;     // consecutive polls with the button down
    bool held_sent; // hold already reported for this press
} button_t;

typedef enum { BTN_NONE, BTN_TAP, BTN_HOLD } btn_event_t;

// Buttons are active low. Normal mode: a tap is reported on release (40 ms
// debounce), a hold once after 1.5 s. Repeat mode (menu +/-): a tap on press,
// then repeated taps while the button stays down.
static btn_event_t button_poll(button_t *b, bool repeat)
{
    bool down = gpio_get_level(b->gpio) == 0;
    if (!down) {
        btn_event_t ev = (!repeat && b->ticks >= 2 && !b->held_sent) ? BTN_TAP : BTN_NONE;
        b->ticks = 0;
        b->held_sent = false;
        return ev;
    }
    b->ticks++;
    if (repeat) {
        if (b->ticks == 2) return BTN_TAP;
        if (b->ticks >= REPEAT_START && (b->ticks - REPEAT_START) % REPEAT_EVERY == 0) return BTN_TAP;
        return BTN_NONE;
    }
    if (b->ticks >= HOLD_TICKS && !b->held_sent) {
        b->held_sent = true;
        return BTN_HOLD;
    }
    return BTN_NONE;
}

static void relay_button(void)
{
    relay_status_t st;
    relay_ctrl_get_status(&st);
    if (st.tripped) {
        // First press after a trip only acknowledges it; the relay stays off.
        relay_ctrl_clear_trip();
        message("Trip cleared");
        return;
    }
    uint32_t wait_s = 0;
    if (relay_ctrl_request_ex(!st.on, RELAY_SRC_BUTTON, &wait_s) == ESP_ERR_NOT_FINISHED && wait_s) {
        char msg[17];
        snprintf(msg, sizeof(msg), "Wait %lus", (unsigned long)wait_s); // minimum off time
        message(msg);
    }
}

// ---------------------------------------------------------------------------
// Menu
// ---------------------------------------------------------------------------
static void menu_enter(void)
{
    settings_get_outlet(&s_menu.outlet);
    s_menu.timer_idx = 0;
    s_menu.display = oled_get_policy();
    s_menu.wifi_setup = 0;
    s_menu_item = 0;
    s_menu_active = true;
}

static void menu_adjust(int dir)
{
    settings_outlet_t *o = &s_menu.outlet;
    switch (s_menu_item) {
    case MENU_POWER_ON:
        o->power_on = (uint8_t)((o->power_on + 3 + dir) % 3);
        break;
    case MENU_RESTART_DELAY:
        o->restart_delay_s = delay_step(o->restart_delay_s, dir);
        break;
    case MENU_MIN_OFF:
        o->min_off_s = delay_step(o->min_off_s, dir);
        break;
    case MENU_TIMER:
        s_menu.timer_idx += dir;
        if (s_menu.timer_idx < 0) s_menu.timer_idx = 0;
        if (s_menu.timer_idx >= TIMER_OPTIONS) s_menu.timer_idx = TIMER_OPTIONS - 1;
        break;
    case MENU_OVERLOAD: {
        int a = (int)(o->overload_a + 0.5f); // 0 = off, else 5..20 A
        if (dir > 0) a = a == 0 ? 5 : (a < 20 ? a + 1 : 20);
        else         a = a <= 5 ? 0 : a - 1;
        o->overload_a = (float)a;
        break;
    }
    case MENU_DISPLAY:
        s_menu.display = !s_menu.display;
        break;
    case MENU_WIFI:
        s_menu.wifi_setup = !s_menu.wifi_setup;
        break;
    default:
        break;
    }
}

static void menu_leave(void)
{
    s_menu_active = false;
    settings_outlet_t cur;
    settings_get_outlet(&cur);
    if (memcmp(&cur, &s_menu.outlet, sizeof(cur)) != 0) settings_set_outlet(&s_menu.outlet);
    if (s_menu.display != (int)oled_get_policy()) {
        oled_set_policy((oled_policy_t)s_menu.display, oled_get_timeout_s());
    }
    if (TIMER_MINUTES[s_menu.timer_idx]) scheduler_timer_start(TIMER_MINUTES[s_menu.timer_idx]);
    if (s_menu.wifi_setup) {
        ESP_LOGW(TAG, "restarting into Wi-Fi setup mode");
        message("Restarting...");
        settings_set_setup_request();
        storage_flush(2000); // the log rows still in memory
        vTaskDelay(pdMS_TO_TICKS(800));
        esp_restart();
    }
    message("Saved");
}

// ---------------------------------------------------------------------------
// Access code (README "Security")
// ---------------------------------------------------------------------------
static volatile int64_t s_code_until_us;

static void access_code_show(void)
{
    access_code_new();
    s_code_until_us = esp_timer_get_time() + 60 * 1000000LL; // on the display for a minute
}

// ---------------------------------------------------------------------------
// Button / LED task
// ---------------------------------------------------------------------------
static void status_leds(int tick)
{
    bool phase = (tick / (500 / POLL_MS)) & 1;
    gpio_set_level(BOARD_LED_GPIO, phase); // green LED: 1 Hz heartbeat

    if (!rgb_ready() || tick % (500 / POLL_MS) != 0) return;
    relay_status_t st;
    relay_ctrl_get_status(&st);
    meter_reading_t m;
    meter_get(&m);
    storage_status_t sto;
    storage_get_status(&sto);
    if (st.tripped) {                       // red blink: a trip is latched
        if (phase) rgb_set(RGB_LEVEL, 0, 0); else rgb_off();
    } else if (m.alarm_stuck || m.alarm_no_load) { // red: contact stuck, or no load
        rgb_set(RGB_LEVEL, 0, 0);
    } else if (st.on) {                     // blue: relay on
        rgb_set(0, 0, RGB_LEVEL);
    } else if (!net_wifi_is_connected() || !sntp_time_valid() || !sd_log_present() ||
               sto.card_low || m.warn_zero_cross) {
        // yellow: no network, clock or SD card; card nearly full; mains without a zero-cross lock
        rgb_set(RGB_LEVEL, RGB_LEVEL / 2, 0);
    } else {                                // green: all well, relay off
        rgb_set(0, RGB_LEVEL, 0);
    }
}

static void ui_task(void *arg)
{
    button_t a = { .gpio = BOARD_BTN_A_GPIO };
    button_t b = { .gpio = BOARD_BTN_B_GPIO };
    button_t c = { .gpio = BOARD_BTN_C_GPIO };
    int64_t last_input_us = 0;
    int tick = 0;

    for (;;) {
        bool menu = s_menu_active;
        btn_event_t ea = button_poll(&a, menu);
        btn_event_t eb = button_poll(&b, false);
        btn_event_t ec = button_poll(&c, menu);

        if (ea || eb || ec) {
            bool was_lit = oled_enabled() || !oled_present();
            oled_wake();
            last_input_us = esp_timer_get_time();
            if (menu) {
                if (ea == BTN_TAP) menu_adjust(+1);
                if (ec == BTN_TAP) menu_adjust(-1);
                if (eb == BTN_TAP) s_menu_item = (s_menu_item + 1) % MENU_COUNT;
                if (eb == BTN_HOLD) menu_leave();
            } else {
                if (ea == BTN_TAP) relay_button(); // always acts, even with the display off
                if (was_lit) { // with the display off, B and C only light it
                    if (eb == BTN_TAP) s_page = (s_page + 1) % PAGE_COUNT;
                    if (eb == BTN_HOLD) {
                        // Network page: show the code the web page asks for before a
                        // firmware upload or a change of the network settings.
                        if (s_page == PAGE_NET && !net_wifi_in_setup_mode()) access_code_show();
                        else menu_enter();
                    }
                    if (ec == BTN_TAP) {
                        if (s_page == PAGE_GRAPH) s_range = (s_range + 1) % RANGE_COUNT;
                        else oled_sleep();
                    }
                }
                if (ec == BTN_HOLD) {
                    storage_close_card(); // writes what is waiting first
                    message("SD card closed");
                }
            }
        } else if (menu && esp_timer_get_time() - last_input_us > MENU_IDLE_MS * 1000LL) {
            menu_leave();
        }

        status_leds(tick++);
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

// ---------------------------------------------------------------------------
// Display pages
// ---------------------------------------------------------------------------
static void fmt_clock(char *buf, size_t len)
{
    buf[0] = 0;
    if (!sntp_time_valid()) return;
    time_t now = time(NULL);
    struct tm lt;
    localtime_r(&now, &lt);
    strftime(buf, len, "%H:%M", &lt);
}

static void fmt_duration(uint32_t s, char *buf, size_t len)
{
    snprintf(buf, len, "%lu:%02lu:%02lu", (unsigned long)(s / 3600), (unsigned long)(s / 60 % 60),
             (unsigned long)(s % 60));
}

// Bottom row shared by the power and energy pages: a wait that is running,
// the countdown, or who switched last, taking turns with whether the load draws.
static void draw_footer(const relay_status_t *st, const meter_reading_t *m)
{
    char line[24], d[12];
    uint32_t left = scheduler_timer_remaining_s();
    bool turn = (esp_timer_get_time() / 2000000) & 1;
    if (st->start_wait_s && st->start_target) {
        snprintf(line, sizeof(line), "On in %lus", (unsigned long)st->start_wait_s);
    } else if (st->min_off_left_s) {
        snprintf(line, sizeof(line), "Off time %lus", (unsigned long)st->min_off_left_s);
    } else if (st->crash_hold && !st->on) {
        snprintf(line, sizeof(line), "Held: restarts");
    } else if (left && !(st->on && turn)) {
        fmt_duration(left, d, sizeof(d));
        snprintf(line, sizeof(line), "Off in %s", d);
    } else if (st->on && turn) {
        snprintf(line, sizeof(line), "%s", !m->mains ? "no mains"
                                           : (m->load_seen ? "load drawing" : "no load seen"));
    } else {
        snprintf(line, sizeof(line), "by %s", relay_src_str(st->src));
    }
    oled_text(0, 7, line);
}

// A long title takes the whole row; a short one shares it with the clock.
static void draw_header(const char *title, bool highlight)
{
    char clk[8];
    fmt_clock(clk, sizeof(clk));
    oled_text(0, 0, title);
    if (strlen(title) <= 9) oled_text_right(UI_W - 1, 0, clk);
    if (highlight) oled_invert_row(0);
}

// What the top row of the power page says: a trip with its cause, an alarm, or on / off.
static void state_title(const relay_status_t *st, const meter_reading_t *m, char *buf, size_t len)
{
    if (st->tripped) {
        switch (st->trip_cause) {
        case TRIP_OVERCURRENT: snprintf(buf, len, "OVER-CURRENT"); break;
        case TRIP_METER_FAULT: snprintf(buf, len, "METER FAULT"); break;
        default:
            if (st->trip_amps > 0.05f) snprintf(buf, len, "OVERLOAD %.1fA", st->trip_amps);
            else snprintf(buf, len, "OVERLOAD");
            break;
        }
    } else if (m->alarm_stuck) {
        snprintf(buf, len, "CONTACT STUCK");
    } else if (m->alarm_no_load) {
        snprintf(buf, len, "NO LOAD");
    } else {
        snprintf(buf, len, "%s", st->on ? "ON" : "OFF");
    }
}

static void page_power(const meter_reading_t *m, const relay_status_t *st)
{
    char title[17];
    state_title(st, m, title, sizeof(title));
    draw_header(title, st->on);

    char num[12], line[24];
    // At most four characters of 24 x 24 px digits, then the unit: 96 + 4 + 8 px.
    if (m->power_w < 99.95f) snprintf(num, sizeof(num), "%.1f", m->power_w);
    else                     snprintf(num, sizeof(num), "%.0f", m->power_w);
    oled_text_scaled(110 - 24 * (int)strlen(num), 13, 3, num);
    oled_text_scaled(114, 29, 1, "W");

    snprintf(line, sizeof(line), "%5.1fV %7.3fA", m->voltage_v, m->current_a);
    oled_text(0, 5, line);
    snprintf(line, sizeof(line), "PF %4.2f %5.1fHz", m->pf, m->freq_hz);
    oled_text(0, 6, line);
    draw_footer(st, m);
}

static void page_energy(const meter_reading_t *m, const relay_status_t *st)
{
    draw_header("ENERGY", false);
    char v[20];
    oled_text(0, 2, "Today");
    snprintf(v, sizeof(v), "%.3fkWh", m->energy_today_kwh);
    oled_text_right(UI_W - 1, 2, v);
    oled_text(0, 3, "Cost");
    snprintf(v, sizeof(v), "%.2f", m->cost_today);
    oled_text_right(UI_W - 1, 3, v);
    oled_text(0, 4, "Total");
    snprintf(v, sizeof(v), "%.1fkWh", m->energy_kwh);
    oled_text_right(UI_W - 1, 4, v);
    oled_text(0, 5, "On today");
    snprintf(v, sizeof(v), "%luh%02lum", (unsigned long)(m->on_s_today / 3600),
             (unsigned long)(m->on_s_today / 60 % 60));
    oled_text_right(UI_W - 1, 5, v);
    draw_footer(st, m);
}

// ---- Graph: mean power in 124 time buckets, one per pixel column -------------
#define GRAPH_W    UI_W
#define GRAPH_TOP  17
#define GRAPH_BASE (OLED_SAFE_H - 1)        // y of the baseline
#define GRAPH_H    (GRAPH_BASE - GRAPH_TOP)

typedef struct {
    uint32_t start, bucket_s;
    float    sum[GRAPH_W];
    uint16_t n[GRAPH_W];
} graph_acc_t;

static graph_acc_t s_graph;
static int s_graph_range = -1;
static int64_t s_graph_at_us;

static void graph_cb(void *ctx, const meter_rec_t *rec)
{
    graph_acc_t *g = ctx;
    uint32_t i = (rec->epoch - g->start) / g->bucket_s;
    if (i < GRAPH_W && g->n[i] < UINT16_MAX) {
        g->sum[i] += rec->power_dw / 10.0f;
        g->n[i]++;
    }
}

static void page_graph(void)
{
    static const char *const NAMES[RANGE_COUNT] = { "1h", "24h", "7d" };
    static const uint32_t BUCKET_S[RANGE_COUNT] = { 30, 700, 4900 }; // x 124 columns: 62 min, 24.1 h, 7.03 d
    int range = s_range;
    oled_text(0, 0, NAMES[range]);
    if (!sntp_time_valid()) {
        oled_text(0, 3, "Waiting for the");
        oled_text(0, 4, "clock (NTP)");
        return;
    }
    int64_t now_us = esp_timer_get_time();
    if (range != s_graph_range || now_us - s_graph_at_us > 10 * 1000000LL) {
        memset(&s_graph, 0, sizeof(s_graph));
        uint32_t now = (uint32_t)time(NULL);
        s_graph.bucket_s = BUCKET_S[range];
        s_graph.start = now - GRAPH_W * s_graph.bucket_s;
        live_buf_query(s_graph.start, now + 1, graph_cb, &s_graph);
        s_graph_range = range;
        s_graph_at_us = now_us;
    }
    float max = 0;
    for (int x = 0; x < GRAPH_W; x++) {
        if (s_graph.n[x] && s_graph.sum[x] / s_graph.n[x] > max) max = s_graph.sum[x] / s_graph.n[x];
    }
    char v[20];
    snprintf(v, sizeof(v), "max %.0fW", max);
    oled_text_right(UI_W - 1, 0, v);
    oled_hline(0, GRAPH_BASE, GRAPH_W);
    if (max < 1.0f) max = 1.0f;
    for (int x = 0; x < GRAPH_W; x++) {
        if (!s_graph.n[x]) continue;
        int h = (int)(s_graph.sum[x] / s_graph.n[x] / max * GRAPH_H + 0.5f);
        if (h > 0) oled_vline(x, GRAPH_BASE - h, h);
    }
}

static void page_net(void)
{
    settings_net_t net;
    settings_get_net(&net);
    char line[40], ip[16];
    net_wifi_ip_str(ip, sizeof(ip));

    if (net_wifi_in_setup_mode()) {
        oled_text(0, 0, "WI-FI SETUP");
        oled_invert_row(0);
        oled_text(0, 1, "Join network:");
        oled_text(0, 2, net_wifi_ap_ssid());
        const char *pw = net_wifi_ap_password();
        if (pw[0]) {
            snprintf(line, sizeof(line), "Pass %s", pw);
            oled_text(0, 4, line);
        } else {
            oled_text(0, 4, "(open network)");
        }
        oled_text(0, 6, "then open");
        oled_text(0, 7, NET_WIFI_SETUP_IP);
        return;
    }
    if (esp_timer_get_time() < s_code_until_us) {
        // Asked for with a hold of B: the code the web page wants.
        char code[8];
        uint32_t left = access_code_get(code, sizeof(code));
        oled_text(0, 0, "ACCESS CODE");
        oled_invert_row(0);
        if (left) {
            oled_text_scaled(8, 20, 2, code);
            snprintf(line, sizeof(line), "good for %lu min", (unsigned long)((left + 59) / 60));
            oled_text(0, 6, line);
            oled_text(0, 7, "enter on the page");
        } else {
            oled_text(0, 3, "expired");
        }
        return;
    }
    oled_text(0, 0, net.hostname);
    oled_text(0, 1, ip[0] ? ip : "no network");
    if (net_wifi_is_connected()) snprintf(line, sizeof(line), "WiFi %d dBm", net_wifi_rssi());
    else                         snprintf(line, sizeof(line), "WiFi connecting");
    oled_text(0, 2, line);
    if (sntp_time_valid()) {
        time_t now = time(NULL);
        struct tm lt;
        localtime_r(&now, &lt);
        strftime(line, sizeof(line), "%m-%d %H:%M:%S", &lt);
    } else {
        snprintf(line, sizeof(line), "clock not set");
    }
    oled_text(0, 3, line);
    oled_text(0, 4, !mqtt_ha_enabled() ? "MQTT off"
                    : (mqtt_ha_connected() ? "MQTT connected" : "MQTT no broker"));
    uint64_t total = 0, free_b = 0;
    if (sd_log_present() && sd_log_space(&total, &free_b) == ESP_OK) {
        snprintf(line, sizeof(line), "SD %.1fG free", free_b / 1e9);
    } else {
        snprintf(line, sizeof(line), sd_log_card_detected() ? "SD closed" : "SD no card");
    }
    oled_text(0, 5, line);
    // Mains: frequency and the width of the zero-cross pulse; if pulses arrive
    // but are refused for their width, that is shown instead of "absent".
    zcd_stats_t zc;
    zcd_get_stats(&zc);
    if (zc.locked) {
        snprintf(line, sizeof(line), "%.2fHz %.1fms", zcd_freq_hz(), zc.width_us / 1000.0);
    } else if (zc.refused && zc.count == 0) {
        snprintf(line, sizeof(line), "ZC %.1fms x%lu", zc.refused_width_us / 1000.0,
                 (unsigned long)(zc.refused > 9999 ? 9999 : zc.refused));
    } else {
        snprintf(line, sizeof(line), "Mains absent");
    }
    oled_text(0, 6, line);
    snprintf(line, sizeof(line), "Clock %s", sntp_time_source_str());
    oled_text(0, 7, line);
}

static void page_menu(void)
{
    static const char *const NAMES[MENU_COUNT] = {
        "After power cut", "Restart delay", "Minimum off", "Timer: on for", "Overload limit",
        "Display", "Wi-Fi setup",
    };
    static const char *const POWER_ON[] = { "Off", "On", "As before" };
    char v[20], line[24];
    int item = s_menu_item;

    snprintf(line, sizeof(line), "SETUP %d/%d", item + 1, MENU_COUNT);
    oled_text(0, 0, line);
    oled_invert_row(0);
    oled_text(0, 2, NAMES[item]);

    switch (item) {
    case MENU_POWER_ON:
        snprintf(v, sizeof(v), "%s", POWER_ON[s_menu.outlet.power_on % 3]);
        break;
    case MENU_RESTART_DELAY:
        snprintf(v, sizeof(v), "%u s", s_menu.outlet.restart_delay_s);
        break;
    case MENU_MIN_OFF:
        if (s_menu.outlet.min_off_s) snprintf(v, sizeof(v), "%u s", s_menu.outlet.min_off_s);
        else snprintf(v, sizeof(v), "Off");
        break;
    case MENU_TIMER:
        if (TIMER_MINUTES[s_menu.timer_idx]) snprintf(v, sizeof(v), "%u min", TIMER_MINUTES[s_menu.timer_idx]);
        else snprintf(v, sizeof(v), "No timer");
        break;
    case MENU_OVERLOAD:
        if (s_menu.outlet.overload_a > 0) snprintf(v, sizeof(v), "%.0f A", s_menu.outlet.overload_a);
        else snprintf(v, sizeof(v), "Off");
        break;
    case MENU_DISPLAY:
        snprintf(v, sizeof(v), "%s", s_menu.display ? "Always on" : "Auto off");
        break;
    default:
        snprintf(v, sizeof(v), "%s", s_menu.wifi_setup ? "Restart" : "No");
        break;
    }
    snprintf(line, sizeof(line), "< %s >", v);
    oled_text((UI_W - 8 * (int)strlen(line)) / 2, 4, line);
    oled_text(0, 6, "A+  C-  B next");
    oled_text(0, 7, "hold B: save");
}

// Burn-in shift: walk a 5 x 2 grid one pixel at a time (right along the top
// row, down, back along the bottom row, up), one step per minute.
static void shift_step(void)
{
    static int step;
    static int64_t last_us;
    int64_t now = esp_timer_get_time();
    if (now - last_us < SHIFT_STEP_S * 1000000LL) return;
    last_us = now;
    const int n = 2 * (OLED_SHIFT_X + 1); // 10 positions
    step = (step + 1) % n;
    int dx = step <= OLED_SHIFT_X ? step : n - 1 - step;
    int dy = step <= OLED_SHIFT_X ? 0 : OLED_SHIFT_Y;
    oled_set_shift(dx, dy);
}

static void oled_task(void *arg)
{
    bool was_alert = false;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(250));
        relay_status_t st;
        relay_ctrl_get_status(&st);
        meter_reading_t m;
        meter_get(&m);
        // A trip or an alarm lights the display once, then it times out as usual.
        bool alert = st.tripped || m.alarm_stuck || m.alarm_no_load;
        if (alert && !was_alert) {
            oled_wake();
            s_page = PAGE_POWER;
        }
        was_alert = alert;

        bool msg = esp_timer_get_time() < s_msg_until_us || esp_timer_get_time() < s_code_until_us;
        bool setup = net_wifi_in_setup_mode() && esp_timer_get_time() < SETUP_LIT_S * 1000000LL;
        // Off unless a button was pressed recently (or the policy is "always on").
        // The menu, messages and the setup instructions after start-up keep it lit.
        bool lit = oled_enabled() || s_menu_active || msg || setup;
        oled_panel(lit);
        if (!lit) continue;
        shift_step();
        oled_clear();
        if (s_menu_active) {
            page_menu();
        } else {
            switch (net_wifi_in_setup_mode() && s_page == PAGE_POWER && !st.on ? PAGE_NET : s_page) {
            case PAGE_ENERGY: page_energy(&m, &st); break;
            case PAGE_GRAPH:  page_graph(); break;
            case PAGE_NET:    page_net(); break;
            default:          page_power(&m, &st); break;
            }
        }
        if (esp_timer_get_time() < s_msg_until_us) {
            oled_fill(0, 56, OLED_WIDTH, 8, false);
            oled_text(0, 7, s_msg);
            oled_invert_row(7);
        }
        oled_flush();
    }
}

void ui_start(void)
{
    xTaskCreatePinnedToCore(ui_task, "ui", 4096, NULL, 3, NULL, CORE_SYSTEM);
    if (oled_present()) xTaskCreatePinnedToCore(oled_task, "oled", 4096, NULL, 3, NULL, CORE_SYSTEM);
}
