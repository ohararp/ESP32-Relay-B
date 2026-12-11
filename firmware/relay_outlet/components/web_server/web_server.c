#include "web_server.h"
#include "web_form.h"

#include "access.h"
#include "bl0937.h"
#include "bringup.h"
#include "cores.h"
#include "ds3231.h"
#include "live_buf.h"
#include "meter.h"
#include "mqtt_ha.h"
#include "net_wifi.h"
#include "oled.h"
#include "relay_ctrl.h"
#include "scheduler.h"
#include "sd_log.h"
#include "settings.h"
#include "settings_json.h"
#include "sntp_time.h"
#include "storage.h"
#include "zcd.h"

#include "esp_app_desc.h"
#include "esp_heap_caps.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static const char *TAG = "web";

// Embedded assets (see component CMakeLists EMBED_FILES).
extern const uint8_t index_html_start[] asm("_binary_index_html_start");
extern const uint8_t index_html_end[]   asm("_binary_index_html_end");
extern const uint8_t app_js_start[]     asm("_binary_app_js_start");
extern const uint8_t app_js_end[]       asm("_binary_app_js_end");
extern const uint8_t chart_js_start[]   asm("_binary_chart_min_js_start");
extern const uint8_t chart_js_end[]     asm("_binary_chart_min_js_end");
extern const uint8_t icon_svg_start[]   asm("_binary_icon_svg_start");
extern const uint8_t icon_svg_end[]     asm("_binary_icon_svg_end");
extern const uint8_t icon_180_start[]   asm("_binary_apple_touch_icon_png_start");
extern const uint8_t icon_180_end[]     asm("_binary_apple_touch_icon_png_end");
extern const uint8_t icon_512_start[]   asm("_binary_icon_512_png_start");
extern const uint8_t icon_512_end[]     asm("_binary_icon_512_png_end");

#define B(x) ((x) ? "true" : "false")

// ---------------------------------------------------------------------------
// Chunked JSON writer
// ---------------------------------------------------------------------------
typedef struct {
    httpd_req_t *req;
    char buf[512];
    size_t len;
    bool err;
} respw_t;

static void rw_flush(respw_t *w)
{
    if (w->len && !w->err) {
        if (httpd_resp_send_chunk(w->req, w->buf, w->len) != ESP_OK) {
            w->err = true;
        }
        w->len = 0;
    }
}

static void rw_write(respw_t *w, const char *s, size_t n)
{
    while (n > 0 && !w->err) {
        size_t space = sizeof(w->buf) - w->len;
        if (space == 0) { rw_flush(w); continue; }
        size_t c = n < space ? n : space;
        memcpy(w->buf + w->len, s, c);
        w->len += c;
        s += c;
        n -= c;
    }
}

static void rw_printf(respw_t *w, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void rw_printf(respw_t *w, const char *fmt, ...)
{
    char tmp[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(tmp, sizeof(tmp), fmt, ap);
    va_end(ap);
    if (n >= (int)sizeof(tmp)) n = sizeof(tmp) - 1;
    if (n > 0) rw_write(w, tmp, (size_t)n);
}

static void rw_str(respw_t *w, const char *s) { rw_write(w, s, strlen(s)); }

// "key":"value" with the value escaped for JSON.
static void rw_kv(respw_t *w, const char *key, const char *val)
{
    rw_printf(w, "\"%s\":\"", key);
    for (const unsigned char *p = (const unsigned char *)val; *p; p++) {
        if (*p == '"' || *p == '\\') {
            char e[2] = { '\\', (char)*p };
            rw_write(w, e, 2);
        } else if (*p < 0x20) {
            rw_printf(w, "\\u%04x", *p);
        } else {
            rw_write(w, (const char *)p, 1);
        }
    }
    rw_str(w, "\"");
}

static respw_t rw_begin(httpd_req_t *req)
{
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    respw_t w = { .req = req };
    return w;
}

static esp_err_t rw_end(respw_t *w)
{
    rw_flush(w);
    httpd_resp_send_chunk(w->req, NULL, 0); // terminate
    return w->err ? ESP_FAIL : ESP_OK;
}

// ---------------------------------------------------------------------------
// Request helpers
// ---------------------------------------------------------------------------
// Requests that change state must carry "X-Outlet: 1". A browser only lets a
// page add that header to a request for the page's own origin, so a page on
// another site cannot drive this API (no CORS headers are ever sent). The Host
// header must also name this outlet (address, hostname or hostname.local),
// which stops a foreign domain name that was pointed at the outlet's address
// (DNS rebinding) from passing as the page's own origin. A client that sends
// no Host header is not a browser and is let through.
static bool guard(httpd_req_t *req)
{
    char v[8], host[96];
    if (httpd_req_get_hdr_value_str(req, "X-Outlet", v, sizeof(v)) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "missing X-Outlet header");
        return false;
    }
    esp_err_t err = httpd_req_get_hdr_value_str(req, "Host", host, sizeof(host));
    if (err == ESP_ERR_NOT_FOUND) return true;
    settings_net_t net;
    settings_get_net(&net);
    if (err != ESP_OK || !web_host_allowed(host, net.hostname)) {
        httpd_resp_send_err(req, HTTPD_403_FORBIDDEN,
                            "open the outlet by its address or its .local name to change things");
        return false;
    }
    return true;
}

// A client that stops sending in the middle of a request body must not hold
// the server (one task serves every browser): give up after this many receive
// timeouts in a row (recv_wait_timeout each) and close the connection.
#define RECV_TIMEOUTS_MAX 3

static void drop_client(httpd_req_t *req)
{
    httpd_sess_trigger_close(req->handle, httpd_req_to_sockfd(req));
}

// A firmware upload, a settings restore and a change of the Wi-Fi or MQTT
// settings ask for the access code the display shows (hold B on its Network
// page), sent in "X-Outlet-Code": whoever makes such a change has been at the
// device. Not asked for in setup mode, where the user joined the outlet's own
// network with the password from the display.
static bool guard_code(httpd_req_t *req)
{
    if (net_wifi_in_setup_mode()) return true;
    char v[16];
    if (httpd_req_get_hdr_value_str(req, "X-Outlet-Code", v, sizeof(v)) == ESP_OK &&
        access_code_check(v)) {
        return true;
    }
    httpd_resp_send_err(req, HTTPD_403_FORBIDDEN,
                        "Access code needed: hold B on the display's Network page, "
                        "then enter the 6 digits under Device");
    return false;
}

// Read a form-encoded body (NUL-terminated). False (and an error reply) on failure.
static bool read_body(httpd_req_t *req, char *body, size_t size)
{
    if (req->content_len >= size) {
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "body too large");
        return false;
    }
    size_t got = 0;
    int timeouts = 0;
    while (got < req->content_len) {
        int r = httpd_req_recv(req, body + got, req->content_len - got);
        if (r == HTTPD_SOCK_ERR_TIMEOUT && ++timeouts < RECV_TIMEOUTS_MAX) continue;
        if (r <= 0) {
            httpd_resp_send_err(req, r == HTTPD_SOCK_ERR_TIMEOUT ? HTTPD_408_REQ_TIMEOUT
                                                                 : HTTPD_400_BAD_REQUEST,
                                "recv failed");
            drop_client(req); // the rest of the body may still arrive: do not parse it as a request
            return false;
        }
        timeouts = 0;
        got += (size_t)r;
    }
    body[got] = 0;
    return true;
}

// Form field, percent-decoded. The value is still encoded in the body (up to
// three characters per byte), so it is decoded in a buffer of its own and only
// copied out if the decoded text fits.
//   ESP_OK                 out holds the value
//   ESP_ERR_NOT_FOUND      no such field; out untouched
//   ESP_ERR_INVALID_SIZE   the value does not fit in out; out untouched
static esp_err_t form_get(const char *body, const char *key, char *out, size_t len)
{
    char raw[3 * 120 + 1]; // largest field (a 119-character file name) fully encoded
    esp_err_t err = httpd_query_key_value(body, key, raw, sizeof(raw));
    if (err == ESP_ERR_NOT_FOUND) return ESP_ERR_NOT_FOUND;
    if (err != ESP_OK) return ESP_ERR_INVALID_SIZE;
    size_t n = web_url_decode(raw);
    if (n >= len) return ESP_ERR_INVALID_SIZE;
    memcpy(out, raw, n + 1);
    return ESP_OK;
}

// Form field as a decoded string. False if the field is absent or does not fit.
static bool form_str(const char *body, const char *key, char *out, size_t len)
{
    return form_get(body, key, out, len) == ESP_OK;
}

static bool form_float(const char *body, const char *key, float *out)
{
    char v[24];
    if (!form_str(body, key, v, sizeof(v)) || !v[0]) return false;
    char *end;
    float f = strtof(v, &end);
    if (end == v || !isfinite(f)) return false;
    *out = f;
    return true;
}

static bool form_long(const char *body, const char *key, long *out)
{
    float f;
    if (!form_float(body, key, &f)) return false;
    *out = lroundf(f);
    return true;
}

static bool query_str(httpd_req_t *req, const char *key, char *out, size_t len)
{
    char query[200];
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK) return false;
    return form_str(query, key, out, len);
}

static void iso_time(uint32_t epoch, char *buf, size_t len)
{
    time_t t = (time_t)epoch;
    struct tm lt;
    localtime_r(&t, &lt);
    strftime(buf, len, "%Y-%m-%d %H:%M:%S", &lt);
}

// Restart shortly after the reply has gone out.
static void restart_task(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS(1200)); // let the reply go out
    storage_flush(3000);             // the log rows still in memory
    esp_restart();
}

static void restart_soon(void)
{
    xTaskCreatePinnedToCore(restart_task, "restart", 2048, NULL, 5, NULL, CORE_SYSTEM);
}

// ---------------------------------------------------------------------------
// Static assets
// ---------------------------------------------------------------------------
static esp_err_t send_asset(httpd_req_t *req, const uint8_t *start,
                            const uint8_t *end, const char *ctype)
{
    httpd_resp_set_type(req, ctype);
    size_t total = end - start;
    const size_t CH = 4096;
    for (size_t off = 0; off < total; off += CH) {
        size_t n = (total - off) < CH ? (total - off) : CH;
        if (httpd_resp_send_chunk(req, (const char *)start + off, n) != ESP_OK) {
            return ESP_FAIL;
        }
    }
    return httpd_resp_send_chunk(req, NULL, 0);
}

static esp_err_t h_index(httpd_req_t *req)
{
    // The page and its script change with every firmware build: never cache them.
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return send_asset(req, index_html_start, index_html_end, "text/html");
}
static esp_err_t h_appjs(httpd_req_t *req)
{
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return send_asset(req, app_js_start, app_js_end, "application/javascript");
}
static esp_err_t h_chartjs(httpd_req_t *req)
{
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=604800");
    return send_asset(req, chart_js_start, chart_js_end, "application/javascript");
}

static esp_err_t h_icon_svg(httpd_req_t *req)
{
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=604800");
    return send_asset(req, icon_svg_start, icon_svg_end, "image/svg+xml");
}
static esp_err_t h_icon_180(httpd_req_t *req)
{
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=604800");
    return send_asset(req, icon_180_start, icon_180_end, "image/png");
}
static esp_err_t h_icon_512(httpd_req_t *req)
{
    httpd_resp_set_hdr(req, "Cache-Control", "max-age=604800");
    return send_asset(req, icon_512_start, icon_512_end, "image/png");
}

// Web app manifest: lets a phone add the page to its home screen as a
// full-screen app, named after this outlet.
static esp_err_t h_manifest(httpd_req_t *req)
{
    settings_net_t net;
    settings_get_net(&net);
    httpd_resp_set_type(req, "application/manifest+json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    respw_t w = { .req = req };
    rw_str(&w, "{");
    rw_kv(&w, "name", net.hostname);
    rw_str(&w, ",");
    rw_kv(&w, "short_name", net.hostname);
    rw_str(&w, ",\"start_url\":\"/\",\"display\":\"standalone\","
               "\"background_color\":\"#151515\",\"theme_color\":\"#f5c518\",\"icons\":["
               "{\"src\":\"/apple-touch-icon.png\",\"sizes\":\"180x180\",\"type\":\"image/png\"},"
               "{\"src\":\"/icon-512.png\",\"sizes\":\"512x512\",\"type\":\"image/png\"},"
               "{\"src\":\"/icon.svg\",\"sizes\":\"any\",\"type\":\"image/svg+xml\"}]}");
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// GET /api/current : live readings and relay state (polled every second)
// ---------------------------------------------------------------------------
static void write_relay(respw_t *w)
{
    relay_status_t st;
    relay_ctrl_get_status(&st);
    rw_printf(w, "\"relay\":{\"on\":%s,\"tripped\":%s,\"trip_cause\":\"%s\",\"trip_amps\":%.1f,"
                 "\"zc\":%s,\"source\":\"%s\",",
              B(st.on), B(st.tripped), trip_cause_str(st.trip_cause), st.trip_amps,
              B(st.zc_synced), relay_src_str(st.src));
    rw_printf(w, "\"start_wait_s\":%lu,\"start_target\":%s,\"min_off_left_s\":%lu,\"crash_hold\":%s,",
              (unsigned long)st.start_wait_s, B(st.start_target), (unsigned long)st.min_off_left_s,
              B(st.crash_hold));
    rw_printf(w, "\"since\":%lu,\"since_s\":%lu,\"switches\":%lu,\"timer_s\":%lu}",
              (unsigned long)st.since_epoch, (unsigned long)st.since_s,
              (unsigned long)st.switch_count, (unsigned long)scheduler_timer_remaining_s());
}

static esp_err_t h_current(httpd_req_t *req)
{
    meter_reading_t m;
    meter_get(&m);
    char iso[24] = "";
    if (m.time_valid) iso_time(m.epoch, iso, sizeof(iso));

    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"time_valid\":%s,\"epoch\":%lu,\"iso\":\"%s\",", B(m.time_valid),
              (unsigned long)m.epoch, iso);
    rw_printf(&w, "\"power_w\":%.1f,\"voltage_v\":%.1f,\"current_a\":%.3f,\"pf\":%.2f,"
                  "\"freq_hz\":%.2f,\"mains\":%s,",
              m.power_w, m.voltage_v, m.current_a, m.pf, m.freq_hz, B(m.mains));
    rw_printf(&w, "\"energy_kwh\":%.3f,\"today_kwh\":%.3f,\"cost_today\":%.2f,\"on_s_today\":%lu,",
              m.energy_kwh, m.energy_today_kwh, m.cost_today, (unsigned long)m.on_s_today);
    rw_printf(&w, "\"load_seen\":%s,\"alarm_stuck\":%s,\"alarm_no_load\":%s,\"warn_zero_cross\":%s,",
              B(m.load_seen), B(m.alarm_stuck), B(m.alarm_no_load), B(m.warn_zero_cross));
    write_relay(&w);
    rw_str(&w, "}");
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// GET /api/health : device status (polled every 30 s)
// ---------------------------------------------------------------------------
static esp_err_t h_health(httpd_req_t *req)
{
    settings_net_t net;
    settings_get_net(&net);
    char ip[16];
    net_wifi_ip_str(ip, sizeof(ip));
    uint64_t total = 0, free_b = 0;
    sd_log_space(&total, &free_b);
    const esp_app_desc_t *app = esp_app_get_description();
    const esp_partition_t *part = esp_ota_get_running_partition();

    respw_t w = rw_begin(req);
    rw_str(&w, "{");
    rw_kv(&w, "hostname", net.hostname);
    rw_printf(&w, ",\"version\":\"%s\",\"built\":\"%s %s\",\"idf\":\"%s\",\"slot\":\"%s\",",
              app->version, app->date, app->time, app->idf_ver, part ? part->label : "?");
    rw_printf(&w, "\"uptime_s\":%lld,\"heap_free\":%lu,\"psram_free\":%lu,",
              esp_timer_get_time() / 1000000,
              (unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
              (unsigned long)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
    rw_printf(&w, "\"ip\":\"%s\",\"wifi_rssi\":%d,\"wifi_connected\":%s,\"setup_mode\":%s,",
              ip, net_wifi_rssi(), B(net_wifi_is_connected()), B(net_wifi_in_setup_mode()));
    rw_printf(&w, "\"time_valid\":%s,\"clock_source\":\"%s\",\"rtc\":%s,\"last_ntp\":%lu,",
              B(sntp_time_valid()), sntp_time_source_str(), B(ds3231_present()),
              (unsigned long)sntp_time_last_sync());
    rw_printf(&w, "\"sd_present\":%s,\"sd_card\":%s,\"sd_total\":%llu,\"sd_free\":%llu,",
              B(sd_log_present()), B(sd_log_card_detected()), total, free_b);
    storage_status_t st;
    storage_get_status(&st);
    rw_printf(&w, "\"log\":{\"period_s\":%lu,\"waiting\":%lu,\"dropped\":%lu,\"writes\":%lu,"
                  "\"last_write\":%lu,\"card_low\":%s},",
              (unsigned long)st.period_s, (unsigned long)(st.rows_waiting + st.events_waiting),
              (unsigned long)(st.dropped_rows + st.dropped_events), (unsigned long)st.writes,
              (unsigned long)st.last_write, B(st.card_low));
    zcd_stats_t zc;
    zcd_get_stats(&zc);
    rw_printf(&w, "\"zero_cross\":{\"locked\":%s,\"width_us\":%lu,\"refused\":%lu,"
                  "\"refused_width_us\":%lu},",
              B(zc.locked), (unsigned long)zc.width_us, (unsigned long)zc.refused,
              (unsigned long)zc.refused_width_us);
    char code[8];
    rw_printf(&w, "\"code_needed\":%s,\"code_left_s\":%lu,\"test_hooks\":%s,",
              B(!net_wifi_in_setup_mode()), (unsigned long)access_code_get(code, sizeof(code)),
#if CONFIG_OUTLET_TEST_HOOKS
              "true"
#else
              "false"
#endif
              );
    rw_printf(&w, "\"mqtt_enabled\":%s,\"mqtt_connected\":%s,", B(mqtt_ha_enabled()),
              B(mqtt_ha_connected()));
    rw_printf(&w, "\"ring_count\":%u,\"ring_capacity\":%u,", (unsigned)live_buf_count(),
              (unsigned)live_buf_capacity());
    rw_printf(&w, "\"oled\":{\"present\":%s,\"lit\":%s,\"policy\":\"%s\",\"timeout_s\":%lu},",
              B(oled_present()), B(oled_enabled()),
              oled_get_policy() == OLED_POLICY_ALWAYS ? "always" : "auto",
              (unsigned long)oled_get_timeout_s());
    // Which core does what: the interrupts of the power side and every task
    // with the core it is pinned to (-1 = any core).
    static cores_task_t tasks[48];
    static SemaphoreHandle_t tasks_lock;
    if (!tasks_lock) tasks_lock = xSemaphoreCreateMutex();
    rw_printf(&w, "\"cores\":{\"power\":%d,\"meter_isr\":%d,\"relay_timer\":%d,\"tasks\":[",
              CORE_POWER, cores_gpio_isr_core(), relay_ctrl_timer_core());
    if (tasks_lock) {
        xSemaphoreTake(tasks_lock, portMAX_DELAY);
        int n = cores_task_list(tasks, sizeof(tasks) / sizeof(tasks[0]));
        for (int i = 0; i < n; i++) {
            rw_printf(&w, "%s{\"name\":\"%s\",\"core\":%d,\"prio\":%u,\"stack_free\":%u}",
                      i ? "," : "", tasks[i].name, tasks[i].core, tasks[i].priority,
                      tasks[i].stack_free);
        }
        xSemaphoreGive(tasks_lock);
    }
    rw_str(&w, "]}}");
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// GET /api/series?range=live|day|week : chart data from the sample ring,
// averaged on the device into at most SERIES_POINTS buckets.
// ---------------------------------------------------------------------------
#define SERIES_POINTS 720

typedef struct {
    float *p, *v, *i;
    uint16_t *n;
    uint32_t start, bucket;
} series_acc_t;

static void series_cb(void *ctx, const meter_rec_t *rec)
{
    series_acc_t *a = ctx;
    uint32_t b = (rec->epoch - a->start) / a->bucket;
    if (b >= SERIES_POINTS || a->n[b] == UINT16_MAX) return;
    a->p[b] += rec->power_dw / 10.0f;
    a->v[b] += rec->volt_dv / 10.0f;
    a->i[b] += rec->curr_ma / 1000.0f;
    a->n[b]++;
}

static void *big_calloc(size_t n, size_t size)
{
    void *p = heap_caps_calloc(n, size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    return p ? p : calloc(n, size);
}

static esp_err_t h_series(httpd_req_t *req)
{
    char range[8] = "live";
    query_str(req, "range", range, sizeof(range));
    uint32_t window = strcmp(range, "week") == 0 ? 7 * 86400u
                    : strcmp(range, "day") == 0 ? 86400u : 7200u; // live = last 2 h
    uint32_t now = (uint32_t)time(NULL);

    series_acc_t a = { .bucket = window / SERIES_POINTS, .start = now - window };
    a.p = big_calloc(SERIES_POINTS, sizeof(float));
    a.v = big_calloc(SERIES_POINTS, sizeof(float));
    a.i = big_calloc(SERIES_POINTS, sizeof(float));
    a.n = big_calloc(SERIES_POINTS, sizeof(uint16_t));
    esp_err_t err = ESP_ERR_NO_MEM;
    if (a.p && a.v && a.i && a.n) {
        if (sntp_time_valid()) live_buf_query(a.start, now + 1, series_cb, &a);
        respw_t w = rw_begin(req);
        rw_printf(&w, "{\"range\":\"%s\",\"start\":%lu,\"end\":%lu,\"step_s\":%lu,\"data\":[",
                  range, (unsigned long)a.start, (unsigned long)now, (unsigned long)a.bucket);
        bool first = true;
        for (int b = 0; b < SERIES_POINTS; b++) {
            if (!a.n[b]) continue;
            rw_printf(&w, "%s[%lu,%.1f,%.1f,%.3f]", first ? "" : ",",
                      (unsigned long)(a.start + b * a.bucket + a.bucket / 2),
                      a.p[b] / a.n[b], a.v[b] / a.n[b], a.i[b] / a.n[b]);
            first = false;
        }
        rw_str(&w, "]}");
        err = rw_end(&w);
    } else {
        httpd_resp_send_500(req);
    }
    free(a.p);
    free(a.v);
    free(a.i);
    free(a.n);
    return err;
}

// ---------------------------------------------------------------------------
// GET /api/events?since=<epoch> : relay switches, for the chart's "on" bands
// ---------------------------------------------------------------------------
#define EVENTS_MAX 1024

static esp_err_t h_events(httpd_req_t *req)
{
    char v[16] = "0";
    query_str(req, "since", v, sizeof(v));
    uint32_t since = (uint32_t)strtoul(v, NULL, 10);
    relay_event_t *ev = big_calloc(EVENTS_MAX, sizeof(relay_event_t));
    if (!ev) return httpd_resp_send_500(req);
    bool on_at_since = false;
    size_t n = relay_ctrl_events_since(since, ev, EVENTS_MAX, &on_at_since);

    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"now\":%lu,\"since\":%lu,\"on_at_since\":%s,\"on\":%s,\"events\":[",
              (unsigned long)time(NULL), (unsigned long)since, B(on_at_since),
              B(relay_ctrl_is_on()));
    for (size_t i = 0; i < n; i++) {
        rw_printf(&w, "%s[%lu,%d,\"%s\"]", i ? "," : "", (unsigned long)ev[i].epoch,
                  ev[i].on ? 1 : 0, relay_src_str((relay_src_t)ev[i].src));
    }
    rw_str(&w, "]}");
    free(ev);
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// GET /api/relay ; POST /api/relay  on=0|1|toggle  clear_trip=1  timer=<minutes>
// ---------------------------------------------------------------------------
static esp_err_t reply_relay(httpd_req_t *req, const char *error)
{
    respw_t w = rw_begin(req);
    rw_str(&w, "{");
    write_relay(&w);
    if (error) {
        rw_str(&w, ",");
        rw_kv(&w, "error", error);
    }
    rw_str(&w, "}");
    return rw_end(&w);
}

static esp_err_t h_relay_get(httpd_req_t *req)
{
    return reply_relay(req, NULL);
}

static esp_err_t h_relay_post(httpd_req_t *req)
{
    char body[128], v[16];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    const char *error = NULL;
    static char wait_msg[48]; // one request at a time: the server has a single task
    long minutes;

    if (form_str(body, "clear_trip", v, sizeof(v)) && v[0] == '1') relay_ctrl_clear_trip();
    if (form_long(body, "timer", &minutes)) {
        if (minutes <= 0) scheduler_timer_cancel();
        else scheduler_timer_start((uint32_t)(minutes > 1440 ? 1440 : minutes));
    }
    if (form_str(body, "on", v, sizeof(v))) {
        bool want = strcmp(v, "toggle") == 0 ? !relay_ctrl_is_on() : v[0] == '1';
        uint32_t wait_s = 0;
        esp_err_t err = relay_ctrl_request_ex(want, RELAY_SRC_WEB, &wait_s);
        if (err == ESP_ERR_INVALID_STATE) {
            error = "Tripped: clear it first";
        } else if (err == ESP_ERR_NOT_FINISHED && wait_s) {
            snprintf(wait_msg, sizeof(wait_msg), "Minimum off time: wait %lu s", (unsigned long)wait_s);
            error = wait_msg;
        } else if (err == ESP_ERR_NOT_FINISHED) {
            error = "Switched less than a second ago";
        }
    }
    return reply_relay(req, error);
}

// ---------------------------------------------------------------------------
// GET / POST /api/settings
// ---------------------------------------------------------------------------
static esp_err_t reply_settings(httpd_req_t *req, bool restart)
{
    settings_net_t n;
    settings_outlet_t o;
    settings_get_net(&n);
    settings_get_outlet(&o);

    respw_t w = rw_begin(req);
    rw_str(&w, "{");
    rw_kv(&w, "hostname", n.hostname);  rw_str(&w, ",");
    rw_kv(&w, "tz", n.tz);              rw_str(&w, ",");
    rw_kv(&w, "ntp", n.ntp);            rw_str(&w, ",");
    rw_kv(&w, "mqtt_uri", n.mqtt_uri);  rw_str(&w, ",");
    rw_kv(&w, "mqtt_user", n.mqtt_user);
    rw_printf(&w, ",\"mqtt_pass_set\":%s,", B(n.mqtt_pass[0]));
    rw_printf(&w, "\"power_on\":%u,\"zc_enable\":%s,\"zc_lead_on_us\":%lu,\"zc_lead_off_us\":%lu,",
              o.power_on, B(o.zc_enable), (unsigned long)o.zc_lead_on_us,
              (unsigned long)o.zc_lead_off_us);
    rw_printf(&w, "\"overload_a\":%.1f,\"overload_s\":%u,\"price\":%.4f,\"log_period_min\":%u,",
              o.overload_a, o.overload_s, o.price_per_kwh, o.log_period_min);
    rw_printf(&w, "\"restart_delay_s\":%u,\"min_off_s\":%u,\"expect_w\":%u,\"expect_s\":%u,"
                  "\"restarting\":%s}",
              o.restart_delay_s, o.min_off_s, o.expect_w, o.expect_s, B(restart));
    return rw_end(&w);
}

static esp_err_t h_settings_get(httpd_req_t *req)
{
    return reply_settings(req, false);
}

static esp_err_t h_settings_post(httpd_req_t *req)
{
    char body[1536]; // six text fields, each up to three characters per byte
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;

    settings_net_t n, n0;
    settings_outlet_t o, o0;
    settings_get_net(&n);
    settings_get_outlet(&o);
    n0 = n;
    o0 = o;

    // An absent field is left unchanged; one that is too long is refused
    // rather than saved cut short or silently skipped.
    const char *too_long = NULL;
#define TEXT_FIELD(key, dst) \
    if (form_get(body, key, dst, sizeof(dst)) == ESP_ERR_INVALID_SIZE) too_long = key " is too long"
    TEXT_FIELD("hostname", n.hostname);
    TEXT_FIELD("tz", n.tz);
    TEXT_FIELD("ntp", n.ntp);
    TEXT_FIELD("mqtt_uri", n.mqtt_uri);
    TEXT_FIELD("mqtt_user", n.mqtt_user);
    TEXT_FIELD("mqtt_pass", n.mqtt_pass);
#undef TEXT_FIELD
    if (too_long) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, too_long);

    long l;
    float f;
    if (form_long(body, "power_on", &l) && l >= 0 && l <= 2) o.power_on = (uint8_t)l;
    if (form_long(body, "zc_enable", &l)) o.zc_enable = l != 0;
    if (form_long(body, "zc_lead_on_us", &l) && l >= 0) o.zc_lead_on_us = (uint32_t)l;
    if (form_long(body, "zc_lead_off_us", &l) && l >= 0) o.zc_lead_off_us = (uint32_t)l;
    if (form_float(body, "overload_a", &f)) o.overload_a = f;
    if (form_long(body, "overload_s", &l) && l > 0) o.overload_s = (uint16_t)(l > 600 ? 600 : l);
    if (form_float(body, "price", &f)) o.price_per_kwh = f;
    if (form_long(body, "log_period_min", &l) && l >= 1) o.log_period_min = (uint16_t)(l > 60 ? 60 : l);
    if (form_long(body, "restart_delay_s", &l) && l >= 0) o.restart_delay_s = (uint16_t)(l > 600 ? 600 : l);
    if (form_long(body, "min_off_s", &l) && l >= 0) o.min_off_s = (uint16_t)(l > 600 ? 600 : l);
    if (form_long(body, "expect_w", &l) && l >= 0) o.expect_w = (uint16_t)(l > 2000 ? 2000 : l);
    if (form_long(body, "expect_s", &l) && l >= 0) o.expect_s = (uint16_t)(l > 600 ? 600 : l);

    bool restart = false;
    // The time zone is free to change; the name, the time server and the MQTT
    // settings decide where the outlet reports to, and need the access code.
    bool net_change = strcmp(n.hostname, n0.hostname) || strcmp(n.ntp, n0.ntp) ||
                      strcmp(n.mqtt_uri, n0.mqtt_uri) || strcmp(n.mqtt_user, n0.mqtt_user) ||
                      strcmp(n.mqtt_pass, n0.mqtt_pass);
    if (net_change && !guard_code(req)) return ESP_OK;
    if (memcmp(&o, &o0, sizeof(o)) != 0) settings_set_outlet(&o);
    if (memcmp(&n, &n0, sizeof(n)) != 0) {
        settings_set_net(&n);
        settings_get_net(&n); // as stored (cleaned)
        // The time zone applies at once; names and servers are read at start-up.
        restart = strcmp(n.hostname, n0.hostname) || strcmp(n.ntp, n0.ntp) ||
                  strcmp(n.mqtt_uri, n0.mqtt_uri) || strcmp(n.mqtt_user, n0.mqtt_user) ||
                  strcmp(n.mqtt_pass, n0.mqtt_pass);
    }
    esp_err_t err = reply_settings(req, restart);
    if (restart) restart_soon();
    return err;
}

// ---------------------------------------------------------------------------
// GET / POST /api/schedule : e<N>=enabled,days,hour,minute,action  (N = 0..7)
// ---------------------------------------------------------------------------
static esp_err_t reply_schedule(httpd_req_t *req)
{
    settings_sched_t s;
    settings_get_sched(&s);
    respw_t w = rw_begin(req);
    rw_str(&w, "{\"entries\":[");
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        const sched_entry_t *e = &s.e[i];
        rw_printf(&w, "%s{\"enabled\":%s,\"days\":%u,\"hour\":%u,\"minute\":%u,\"on\":%s}",
                  i ? "," : "", B(e->enabled), e->days, e->hour, e->minute, B(e->action));
    }
    rw_str(&w, "]}");
    return rw_end(&w);
}

static esp_err_t h_schedule_get(httpd_req_t *req)
{
    return reply_schedule(req);
}

static esp_err_t h_schedule_post(httpd_req_t *req)
{
    char body[512], v[32];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    settings_sched_t s;
    settings_get_sched(&s);
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        char key[4] = { 'e', (char)('0' + i), 0 };
        unsigned en, days, hour, minute, action;
        if (!form_str(body, key, v, sizeof(v))) continue;
        if (sscanf(v, "%u,%u,%u,%u,%u", &en, &days, &hour, &minute, &action) != 5) continue;
        s.e[i] = (sched_entry_t){ .enabled = en != 0, .days = (uint8_t)days, .hour = (uint8_t)hour,
                                  .minute = (uint8_t)minute, .action = action != 0 };
    }
    settings_set_sched(&s);
    return reply_schedule(req);
}

// ---------------------------------------------------------------------------
// GET / POST /api/cal : meter calibration against a reference meter.
//   ref_v / ref_i / ref_p = what the reference meter shows right now;
//   the gain becomes old gain x reference / reading.   reset=1 restores 1.0.
// ---------------------------------------------------------------------------
static esp_err_t reply_cal(httpd_req_t *req, const char *error)
{
    settings_cal_t c;
    settings_get_cal(&c);
    meter_reading_t m;
    meter_get(&m);
    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"v_gain\":%.4f,\"i_gain\":%.4f,\"p_gain\":%.4f,"
                  "\"voltage_v\":%.1f,\"current_a\":%.3f,\"power_w\":%.1f",
              c.v_gain, c.i_gain, c.p_gain, m.voltage_v, m.current_a, m.power_w);
    if (error) {
        rw_str(&w, ",");
        rw_kv(&w, "error", error);
    }
    rw_str(&w, "}");
    return rw_end(&w);
}

static esp_err_t h_cal_get(httpd_req_t *req)
{
    return reply_cal(req, NULL);
}

// New gain from a reference value, or false if the reading is too small to calibrate on.
static bool regain(float *gain, float reference, float reading, float min_reading)
{
    if (reading < min_reading || reference <= 0) return false;
    *gain *= reference / reading;
    return true;
}

static esp_err_t h_cal_post(httpd_req_t *req)
{
    char body[160], v[8];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    settings_cal_t c;
    settings_get_cal(&c);
    meter_reading_t m;
    meter_get(&m);
    const char *error = NULL;
    float ref;

    if (form_str(body, "reset", v, sizeof(v)) && v[0] == '1') {
        c.v_gain = c.i_gain = c.p_gain = 1.0f;
    }
    if (form_float(body, "ref_v", &ref) && !regain(&c.v_gain, ref, m.voltage_v, 50.0f)) {
        error = "No mains voltage reading to calibrate against";
    }
    if (form_float(body, "ref_i", &ref) && !regain(&c.i_gain, ref, m.current_a, 0.2f)) {
        error = "Current too small: use a load of at least 0.2 A";
    }
    if (form_float(body, "ref_p", &ref) && !regain(&c.p_gain, ref, m.power_w, 20.0f)) {
        error = "Power too small: use a load of at least 20 W";
    }
    settings_set_cal(&c);
    return reply_cal(req, error);
}

// ---------------------------------------------------------------------------
// GET /api/wifi ; GET /api/wifi/scan ; POST /api/wifi  ssid=..&password=..
// ---------------------------------------------------------------------------
static esp_err_t h_wifi_get(httpd_req_t *req)
{
    settings_net_t n;
    settings_get_net(&n);
    char ip[16];
    net_wifi_ip_str(ip, sizeof(ip));
    respw_t w = rw_begin(req);
    rw_str(&w, "{");
    rw_kv(&w, "ssid", n.ssid);
    rw_str(&w, ",");
    rw_kv(&w, "ap_ssid", net_wifi_ap_ssid());
    rw_printf(&w, ",\"setup_mode\":%s,\"connected\":%s,\"ip\":\"%s\"}",
              B(net_wifi_in_setup_mode()), B(net_wifi_is_connected()), ip);
    return rw_end(&w);
}

static esp_err_t h_wifi_scan(httpd_req_t *req)
{
    static net_wifi_ap_t aps[16];
    int n = net_wifi_scan(aps, 16);
    respw_t w = rw_begin(req);
    rw_str(&w, "[");
    for (int i = 0; i < n; i++) {
        rw_str(&w, i ? ",{" : "{");
        rw_kv(&w, "ssid", aps[i].ssid);
        rw_printf(&w, ",\"rssi\":%d,\"secure\":%s}", aps[i].rssi, B(aps[i].secure));
    }
    rw_str(&w, "]");
    return rw_end(&w);
}

static esp_err_t h_wifi_post(httpd_req_t *req)
{
    char body[400]; // 32 + 64 characters, each up to three when encoded
    if (!guard(req) || !guard_code(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    settings_net_t n;
    settings_get_net(&n);
    esp_err_t got = form_get(body, "ssid", n.ssid, sizeof(n.ssid));
    if (got == ESP_ERR_INVALID_SIZE) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "network name is too long");
    }
    if (got != ESP_OK || !n.ssid[0]) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "ssid required");
    }
    n.password[0] = 0; // absent = open network
    if (form_get(body, "password", n.password, sizeof(n.password)) == ESP_ERR_INVALID_SIZE) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "password is too long");
    }
    settings_set_net(&n);
    ESP_LOGW(TAG, "Wi-Fi network saved (\"%s\"); restarting", n.ssid);

    respw_t w = rw_begin(req);
    rw_str(&w, "{\"ok\":true,\"restarting\":true,");
    rw_kv(&w, "hostname", n.hostname);
    rw_str(&w, "}");
    esp_err_t err = rw_end(&w);
    restart_soon();
    return err;
}

// ---------------------------------------------------------------------------
// GET /api/daily : energy per day (finished days from the SD card + today)
// ---------------------------------------------------------------------------
#define DAILY_MAX 14

static esp_err_t h_daily(httpd_req_t *req)
{
    static sd_daily_t days[DAILY_MAX];
    size_t n = sd_log_daily_tail(days, DAILY_MAX);
    meter_reading_t m;
    meter_get(&m);
    respw_t w = rw_begin(req);
    rw_str(&w, "{\"days\":[");
    for (size_t i = 0; i < n; i++) {
        rw_printf(&w, "%s{\"date\":\"%04lu-%02lu-%02lu\",\"kwh\":%.3f,\"cost\":%.2f,\"on_min\":%lu}",
                  i ? "," : "", (unsigned long)(days[i].ymd / 10000),
                  (unsigned long)(days[i].ymd / 100 % 100), (unsigned long)(days[i].ymd % 100),
                  days[i].energy_kwh, days[i].cost, (unsigned long)days[i].on_minutes);
    }
    rw_printf(&w, "],\"today\":{\"kwh\":%.3f,\"cost\":%.2f,\"on_min\":%lu}}",
              m.energy_today_kwh, m.cost_today, (unsigned long)(m.on_s_today / 60));
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// SD card files: GET /api/files ; GET /logs?name= ; DELETE /logs?name=
// ---------------------------------------------------------------------------
typedef struct { respw_t *w; int count; } files_ctx_t;

static void files_cb(void *ctx, const char *name, uint32_t size)
{
    files_ctx_t *f = ctx;
    rw_str(f->w, f->count ? ",{" : "{");
    rw_kv(f->w, "name", name);
    rw_printf(f->w, ",\"size\":%lu}", (unsigned long)size);
    f->count++;
}

static esp_err_t h_files(httpd_req_t *req)
{
    respw_t w = rw_begin(req);
    files_ctx_t fc = { .w = &w };
    rw_str(&w, "[");
    sd_log_list_files(files_cb, &fc);
    rw_str(&w, "]");
    return rw_end(&w);
}

static esp_err_t h_logs(httpd_req_t *req)
{
    char name[120], path[160];
    if (!query_str(req, "name", name, sizeof(name))) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "missing name");
    }
    if (!sd_log_resolve(name, path, sizeof(path))) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "bad name");
    }
    storage_flush(3000); // rows still in memory go to the card first, so the file is current
    FILE *f = fopen(path, "r");
    if (!f) return httpd_resp_send_err(req, HTTPD_404_NOT_FOUND, "no such file");

    httpd_resp_set_type(req, "text/csv");
    char disp[160];
    snprintf(disp, sizeof(disp), "attachment; filename=\"%s\"", name);
    httpd_resp_set_hdr(req, "Content-Disposition", disp);

    char *buf = malloc(4096);
    esp_err_t err = buf ? ESP_OK : ESP_ERR_NO_MEM;
    size_t n;
    while (buf && (n = fread(buf, 1, 4096, f)) > 0) {
        if (httpd_resp_send_chunk(req, buf, n) != ESP_OK) { err = ESP_FAIL; break; }
    }
    free(buf);
    fclose(f);
    httpd_resp_send_chunk(req, NULL, 0);
    return err;
}

static esp_err_t h_logs_delete(httpd_req_t *req)
{
    char name[120];
    if (!guard(req)) return ESP_OK;
    if (!query_str(req, "name", name, sizeof(name))) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "missing name");
    }
    esp_err_t err = sd_log_delete(name);
    if (err != ESP_OK) {
        httpd_resp_set_status(req, err == ESP_ERR_NOT_FOUND ? "404 Not Found" : "400 Bad Request");
    }
    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"ok\":%s}", B(err == ESP_OK));
    return rw_end(&w);
}

// ---------------------------------------------------------------------------
// POST /api/oled  on=0|1  policy=auto|always  timeout=<s>
// POST /api/energy/reset ; POST /api/restart
// ---------------------------------------------------------------------------
static esp_err_t h_oled_post(httpd_req_t *req)
{
    char body[96], v[16];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    oled_policy_t policy = oled_get_policy();
    long timeout = (long)oled_get_timeout_s();
    bool change = false;
    if (form_str(body, "policy", v, sizeof(v))) {
        policy = strcmp(v, "always") == 0 ? OLED_POLICY_ALWAYS : OLED_POLICY_AUTO;
        change = true;
    }
    if (form_long(body, "timeout", &timeout)) change = true;
    if (change) oled_set_policy(policy, (uint32_t)(timeout < 5 ? 5 : timeout));
    if (form_str(body, "on", v, sizeof(v))) {
        if (v[0] == '1') oled_wake(); else oled_sleep();
    }
    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"present\":%s,\"lit\":%s,\"policy\":\"%s\",\"timeout_s\":%lu}",
              B(oled_present()), B(oled_enabled()),
              oled_get_policy() == OLED_POLICY_ALWAYS ? "always" : "auto",
              (unsigned long)oled_get_timeout_s());
    return rw_end(&w);
}

// POST /api/time  epoch=<Unix seconds>  [force=1]
// A browser hands over its clock. Without force it is taken only while the
// outlet has no time of its own.
static esp_err_t h_time_post(httpd_req_t *req)
{
    char body[64], v[24], f[4];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    if (!form_str(body, "epoch", v, sizeof(v))) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "epoch required");
    }
    bool force = form_str(body, "force", f, sizeof(f)) && f[0] == '1';
    esp_err_t err = sntp_time_set_manual((uint32_t)strtoul(v, NULL, 10), force);
    if (err == ESP_ERR_INVALID_ARG) {
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "implausible time");
    }
    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"set\":%s,\"time_valid\":%s,\"clock_source\":\"%s\",\"epoch\":%lu}",
              B(err == ESP_OK), B(sntp_time_valid()), sntp_time_source_str(),
              (unsigned long)time(NULL));
    return rw_end(&w);
}

static esp_err_t h_energy_reset(httpd_req_t *req)
{
    if (!guard(req)) return ESP_OK;
    meter_reset_energy();
    respw_t w = rw_begin(req);
    rw_str(&w, "{\"ok\":true}");
    return rw_end(&w);
}

static esp_err_t h_restart(httpd_req_t *req)
{
    if (!guard(req)) return ESP_OK;
    respw_t w = rw_begin(req);
    rw_str(&w, "{\"ok\":true,\"restarting\":true}");
    esp_err_t err = rw_end(&w);
    restart_soon();
    return err;
}

// ---------------------------------------------------------------------------
// POST /api/ota : stream a firmware .bin into the inactive slot, then restart.
// The new image must confirm itself after boot or the bootloader rolls back.
// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// GET / POST /api/settings/file : the settings as a file (outlet settings,
// calibration, schedule; nothing of the network). The same text is written
// to /logs/settings.json on the SD card whenever settings are saved.
// ---------------------------------------------------------------------------
static esp_err_t h_settings_file_get(httpd_req_t *req)
{
    settings_outlet_t o;
    settings_cal_t c;
    settings_sched_t sch;
    settings_get_outlet(&o);
    settings_get_cal(&c);
    settings_get_sched(&sch);
    char *text = malloc(SETTINGS_JSON_MAX);
    if (!text) return httpd_resp_send_500(req);
    size_t n = settings_json_write(text, SETTINGS_JSON_MAX, &o, &c, &sch);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "Content-Disposition", "attachment; filename=\"settings.json\"");
    esp_err_t err = httpd_resp_send(req, text, (ssize_t)n);
    free(text);
    return err;
}

static esp_err_t h_settings_file_post(httpd_req_t *req)
{
    if (!guard(req) || !guard_code(req)) return ESP_OK;
    char *text = malloc(SETTINGS_JSON_MAX);
    if (!text) return httpd_resp_send_500(req);
    if (!read_body(req, text, SETTINGS_JSON_MAX)) {
        free(text);
        return ESP_OK;
    }
    settings_outlet_t o;
    settings_cal_t c;
    settings_sched_t sch;
    settings_get_outlet(&o);
    settings_get_cal(&c);
    settings_get_sched(&sch);
    bool ok = settings_json_read(text, &o, &c, &sch);
    free(text);
    if (!ok) return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "not a settings file of this outlet");
    settings_set_outlet(&o); // each setter limits its values
    settings_set_cal(&c);
    settings_set_sched(&sch);
    ESP_LOGW(TAG, "settings restored from an uploaded file");
    return reply_settings(req, false);
}

// ---------------------------------------------------------------------------
// GET /api/bringup : the board checks. POST lock=1 / lock=0 : lock in the
// present values as this board's record, or forget the record.
// ---------------------------------------------------------------------------
static esp_err_t reply_bringup(httpd_req_t *req, const char *error)
{
    static bringup_check_t checks[BRINGUP_MAX_CHECKS]; // one request at a time
    int n = bringup_checks(checks, BRINGUP_MAX_CHECKS);
    int pass, warn, fail, wait;
    bringup_count(checks, n, &pass, &warn, &fail, &wait);
    bringup_record_t rec;
    bool have = bringup_record(&rec);

    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"pass\":%d,\"warn\":%d,\"fail\":%d,\"wait\":%d,", pass, warn, fail, wait);
    if (error) { rw_kv(&w, "error", error); rw_str(&w, ","); }
    rw_printf(&w, "\"record\":{\"locked\":%s,\"epoch\":%lu,\"zc_width_us\":%lu,\"noload_mw\":%lu,"
                  "\"voltage_dv\":%lu},\"checks\":[",
              B(have), (unsigned long)rec.epoch, (unsigned long)rec.zc_width_us,
              (unsigned long)rec.noload_mw, (unsigned long)rec.voltage_dv);
    for (int i = 0; i < n; i++) {
        rw_str(&w, i ? ",{" : "{");
        rw_kv(&w, "id", checks[i].id);      rw_str(&w, ",");
        rw_kv(&w, "what", checks[i].what);  rw_str(&w, ",");
        rw_kv(&w, "status", check_status_str(checks[i].status)); rw_str(&w, ",");
        rw_kv(&w, "note", checks[i].note);
        rw_str(&w, "}");
    }
    rw_str(&w, "]}");
    return rw_end(&w);
}

static esp_err_t h_bringup_get(httpd_req_t *req)
{
    return reply_bringup(req, NULL);
}

static esp_err_t h_bringup_post(httpd_req_t *req)
{
    char body[64], v[8];
    if (!guard(req) || !guard_code(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    const char *error = NULL;
    if (form_str(body, "lock", v, sizeof(v))) {
        if (v[0] == '1') error = bringup_lock();
        else bringup_unlock();
    }
    return reply_bringup(req, error);
}

#if CONFIG_OUTLET_TEST_HOOKS
// POST /api/test stall=pulse|meter : system tests ST-5a to ST-5c only.
static esp_err_t h_test(httpd_req_t *req)
{
    char body[64], v[16];
    if (!guard(req) || !read_body(req, body, sizeof(body))) return ESP_OK;
    if (form_str(body, "stall", v, sizeof(v))) {
        ESP_LOGE(TAG, "TEST HOOK: stalling the %s task", v);
        if (strcmp(v, "pulse") == 0) bl0937_test_stall();
        else if (strcmp(v, "meter") == 0) meter_test_stall();
        else return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "stall=pulse or stall=meter");
    }
    respw_t w = rw_begin(req);
    rw_str(&w, "{\"ok\":true}");
    return rw_end(&w);
}
#endif

static esp_err_t h_ota(httpd_req_t *req)
{
    if (!guard(req) || !guard_code(req)) return ESP_OK;
    const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
    if (!part) {
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "no OTA slot");
    }
    ESP_LOGW(TAG, "OTA: receiving %d bytes -> %s", (int)req->content_len, part->label);

    esp_ota_handle_t ota = 0;
    esp_err_t err = esp_ota_begin(part, OTA_WITH_SEQUENTIAL_WRITES, &ota);
    if (err != ESP_OK) {
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, esp_err_to_name(err));
    }

    char *buf = malloc(4096);
    if (!buf) {
        esp_ota_abort(ota);
        return httpd_resp_send_500(req);
    }
    int received = 0, total = 0, timeouts = 0;
    bool write_ok = true;
    while (total < (int)req->content_len) {
        received = httpd_req_recv(req, buf, 4096);
        if (received == HTTPD_SOCK_ERR_TIMEOUT && ++timeouts < RECV_TIMEOUTS_MAX) continue;
        if (received <= 0) break; // connection lost, or the sender has stalled
        timeouts = 0;
        if (esp_ota_write(ota, buf, received) != ESP_OK) { write_ok = false; break; }
        total += received;
    }
    free(buf);

    if (total < (int)req->content_len || !write_ok) {
        esp_ota_abort(ota);
        ESP_LOGE(TAG, "OTA: transfer failed at %d of %d bytes", total, (int)req->content_len);
        httpd_resp_send_err(req, received == HTTPD_SOCK_ERR_TIMEOUT ? HTTPD_408_REQ_TIMEOUT
                                                                    : HTTPD_400_BAD_REQUEST,
                            "upload failed");
        drop_client(req); // the rest of the image may still arrive: do not parse it as a request
        return ESP_OK;
    }
    err = esp_ota_end(ota); // validates the image
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "OTA: end failed: %s", esp_err_to_name(err));
        return httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST,
            err == ESP_ERR_OTA_VALIDATE_FAILED ? "not a valid firmware image"
                                               : esp_err_to_name(err));
    }
    err = esp_ota_set_boot_partition(part);
    if (err != ESP_OK) {
        return httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, esp_err_to_name(err));
    }

    ESP_LOGW(TAG, "OTA: %d bytes OK -> booting %s", total, part->label);
    respw_t w = rw_begin(req);
    rw_printf(&w, "{\"ok\":true,\"bytes\":%d,\"slot\":\"%s\",\"restarting\":true}", total, part->label);
    err = rw_end(&w);
    restart_soon();
    return err;
}

// ---------------------------------------------------------------------------
static const httpd_uri_t URIS[] = {
    { .uri = "/",                 .method = HTTP_GET,    .handler = h_index },
    { .uri = "/app.js",           .method = HTTP_GET,    .handler = h_appjs },
    { .uri = "/chart.min.js",     .method = HTTP_GET,    .handler = h_chartjs },
    { .uri = "/icon.svg",         .method = HTTP_GET,    .handler = h_icon_svg },
    { .uri = "/apple-touch-icon.png", .method = HTTP_GET, .handler = h_icon_180 },
    { .uri = "/icon-512.png",     .method = HTTP_GET,    .handler = h_icon_512 },
    { .uri = "/manifest.json",    .method = HTTP_GET,    .handler = h_manifest },
    { .uri = "/api/current",      .method = HTTP_GET,    .handler = h_current },
    { .uri = "/api/health",       .method = HTTP_GET,    .handler = h_health },
    { .uri = "/api/series",       .method = HTTP_GET,    .handler = h_series },
    { .uri = "/api/events",       .method = HTTP_GET,    .handler = h_events },
    { .uri = "/api/daily",        .method = HTTP_GET,    .handler = h_daily },
    { .uri = "/api/relay",        .method = HTTP_GET,    .handler = h_relay_get },
    { .uri = "/api/relay",        .method = HTTP_POST,   .handler = h_relay_post },
    { .uri = "/api/settings",     .method = HTTP_GET,    .handler = h_settings_get },
    { .uri = "/api/settings",     .method = HTTP_POST,   .handler = h_settings_post },
    { .uri = "/api/schedule",     .method = HTTP_GET,    .handler = h_schedule_get },
    { .uri = "/api/schedule",     .method = HTTP_POST,   .handler = h_schedule_post },
    { .uri = "/api/cal",          .method = HTTP_GET,    .handler = h_cal_get },
    { .uri = "/api/cal",          .method = HTTP_POST,   .handler = h_cal_post },
    { .uri = "/api/wifi",         .method = HTTP_GET,    .handler = h_wifi_get },
    { .uri = "/api/wifi",         .method = HTTP_POST,   .handler = h_wifi_post },
    { .uri = "/api/wifi/scan",    .method = HTTP_GET,    .handler = h_wifi_scan },
    { .uri = "/api/files",        .method = HTTP_GET,    .handler = h_files },
    { .uri = "/logs",             .method = HTTP_GET,    .handler = h_logs },
    { .uri = "/logs",             .method = HTTP_DELETE, .handler = h_logs_delete },
    { .uri = "/api/oled",         .method = HTTP_POST,   .handler = h_oled_post },
    { .uri = "/api/time",         .method = HTTP_POST,   .handler = h_time_post },
    { .uri = "/api/energy/reset", .method = HTTP_POST,   .handler = h_energy_reset },
    { .uri = "/api/restart",      .method = HTTP_POST,   .handler = h_restart },
    { .uri = "/api/ota",          .method = HTTP_POST,   .handler = h_ota },
    { .uri = "/api/settings/file", .method = HTTP_GET,   .handler = h_settings_file_get },
    { .uri = "/api/settings/file", .method = HTTP_POST,  .handler = h_settings_file_post },
    { .uri = "/api/bringup",      .method = HTTP_GET,    .handler = h_bringup_get },
    { .uri = "/api/bringup",      .method = HTTP_POST,   .handler = h_bringup_post },
#if CONFIG_OUTLET_TEST_HOOKS
    { .uri = "/api/test",         .method = HTTP_POST,   .handler = h_test },
#endif
};

esp_err_t web_server_start(void)
{
    httpd_handle_t server = NULL;
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.stack_size = 8192;
    config.core_id = CORE_SYSTEM;
    config.lru_purge_enable = true;
    config.max_uri_handlers = 40;
    config.max_open_sockets = 10;  // several browsers at once
    config.recv_wait_timeout = 20; // slow firmware uploads over Wi-Fi
    config.send_wait_timeout = 5;

    esp_err_t err = httpd_start(&server, &config);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "httpd_start failed: %s", esp_err_to_name(err));
        return err;
    }
    for (size_t i = 0; i < sizeof(URIS) / sizeof(URIS[0]); i++) {
        httpd_register_uri_handler(server, &URIS[i]);
    }
    ESP_LOGI(TAG, "HTTP server up on port %d", config.server_port);
    return ESP_OK;
}
