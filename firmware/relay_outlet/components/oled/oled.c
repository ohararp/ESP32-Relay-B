#include "oled.h"
#include "font8x8.h"
#include "i2c_bus.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "nvs.h"
#include "sdkconfig.h"
#include <string.h>

#define OLED_VIEWER_WINDOW_S 15   // a page poll within this = "someone is watching"
#define OLED_NVS_NS "oled"

#if CONFIG_OUTLET_OLED_SSD1306
#define COL_OFFSET 0
#define PANEL_NAME "SSD1306"
#else
#define COL_OFFSET 2              // the SH1106 RAM is 132 columns wide; the glass shows 2..129
#define PANEL_NAME "SH1106"
#endif

static const char *TAG = "oled";

static i2c_master_dev_handle_t s_dev;
static uint8_t s_addr;
static bool s_ok;
static bool s_panel_on;
static uint8_t s_fb[OLED_WIDTH * OLED_ROWS]; // page-major: s_fb[page * 128 + x], bit = y % 8

// ---------------------------------------------------------------------------
// Power policy. All timestamps are monotonic seconds (esp_timer), so NTP jumps
// cannot blank or stick the display.
// ---------------------------------------------------------------------------
static volatile oled_policy_t s_policy = OLED_POLICY_AUTO;
static volatile uint32_t s_timeout_s = CONFIG_OUTLET_OLED_TIMEOUT_S;
static volatile uint32_t s_wake_until;   // mono seconds; lit while now < this
static volatile uint32_t s_last_viewer;  // mono seconds of the last page poll
static volatile bool s_sleep;            // explicit off; cleared on wake or when viewers leave

static inline uint32_t mono_s(void) { return (uint32_t)(esp_timer_get_time() / 1000000LL); }

void oled_wake(void)
{
    s_sleep = false;
    s_wake_until = mono_s() + s_timeout_s;
}

void oled_sleep(void)
{
    s_sleep = true;
    s_wake_until = 0;
}

void oled_viewer_seen(void) { s_last_viewer = mono_s(); }

bool oled_viewer_active(void)
{
    uint32_t lv = s_last_viewer;
    return lv && (mono_s() - lv) <= OLED_VIEWER_WINDOW_S;
}

bool oled_enabled(void)
{
    bool viewer = oled_viewer_active();
    // An explicit "off" only suppresses the current viewing session: once the
    // page is closed (no polls), the next visit lights the panel again.
    if (s_sleep && !viewer) s_sleep = false;
    if (s_sleep) return false;
    if (s_policy == OLED_POLICY_ALWAYS) return true;
    uint32_t now = mono_s();
    if (s_wake_until && now < s_wake_until) return true;
    return viewer;
}

oled_policy_t oled_get_policy(void)    { return s_policy; }
uint32_t      oled_get_timeout_s(void) { return s_timeout_s; }

static void policy_load(void)
{
    nvs_handle_t h;
    if (nvs_open(OLED_NVS_NS, NVS_READONLY, &h) != ESP_OK) return;
    uint8_t p; uint32_t t;
    if (nvs_get_u8(h, "policy", &p) == ESP_OK) s_policy = p ? OLED_POLICY_ALWAYS : OLED_POLICY_AUTO;
    if (nvs_get_u32(h, "timeout", &t) == ESP_OK && t >= 5 && t <= 3600) s_timeout_s = t;
    nvs_close(h);
}

esp_err_t oled_set_policy(oled_policy_t p, uint32_t timeout_s)
{
    if (timeout_s < 5) timeout_s = 5;
    if (timeout_s > 3600) timeout_s = 3600;
    s_policy = p ? OLED_POLICY_ALWAYS : OLED_POLICY_AUTO;
    s_timeout_s = timeout_s;
    nvs_handle_t h;
    esp_err_t err = nvs_open(OLED_NVS_NS, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    nvs_set_u8(h, "policy", (uint8_t)s_policy);
    nvs_set_u32(h, "timeout", s_timeout_s);
    err = nvs_commit(h);
    nvs_close(h);
    ESP_LOGI(TAG, "policy %s, timeout %lus", s_policy ? "always" : "auto", (unsigned long)s_timeout_s);
    return err;
}

// ---------------------------------------------------------------------------
// Panel
// ---------------------------------------------------------------------------
static const uint8_t INIT[] = {
    0xAE,             // display off
    0xD5, 0x80,       // clock divide
    0xA8, 0x3F,       // multiplex = 63 (64 rows)
    0xD3, 0x00,       // display offset
    0x40,             // start line 0
#if CONFIG_OUTLET_OLED_SSD1306
    0x8D, 0x14,       // charge pump on
    0x20, 0x02,       // page addressing mode
#else
    0xAD, 0x8B,       // SH1106: DC-DC converter on
#endif
    0xA1,             // segment remap
    0xC8,             // COM scan direction remapped
    0xDA, 0x12,       // COM pins config for 128x64
    0x81, 0x80,       // contrast
    0xD9, 0x22,       // pre-charge
    0xDB, 0x40,       // VCOMH deselect
    0xA4,             // resume to RAM content
    0xA6,             // normal (not inverted)
    0xAF,             // display on
};

static esp_err_t send_cmds(const uint8_t *cmds, size_t n)
{
    // Control byte 0x00: the following bytes are commands.
    uint8_t buf[1 + sizeof(INIT)];
    buf[0] = 0x00;
    memcpy(&buf[1], cmds, n);
    return i2c_master_transmit(s_dev, buf, n + 1, 200);
}

esp_err_t oled_init(void)
{
    policy_load(); // settings apply even if no panel is found
    const uint8_t candidates[] = { 0x3C, 0x3D };
    for (size_t i = 0; i < sizeof(candidates); i++) {
        if (i2c_bus_probe(candidates[i]) == ESP_OK) {
            s_addr = candidates[i];
            break;
        }
    }
    if (!s_addr) {
        ESP_LOGW(TAG, "no display found at 0x3C / 0x3D");
        return ESP_ERR_NOT_FOUND;
    }

    esp_err_t err = i2c_bus_add_device(s_addr, 400000, &s_dev);
    if (err != ESP_OK) return err;

    i2c_bus_lock();
    err = send_cmds(INIT, sizeof(INIT));
    i2c_bus_unlock();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "init failed: %s", esp_err_to_name(err));
        return err;
    }
    s_ok = true;
    s_panel_on = true;
    oled_clear();
    oled_flush();
    oled_wake();
    ESP_LOGI(TAG, PANEL_NAME " 128x64 ready at 0x%02X", s_addr);
    return ESP_OK;
}

bool oled_present(void) { return s_ok; }

void oled_panel(bool on)
{
    if (!s_ok || on == s_panel_on) return;
    uint8_t cmd = on ? 0xAF : 0xAE;
    i2c_bus_lock();
    if (send_cmds(&cmd, 1) == ESP_OK) s_panel_on = on;
    i2c_bus_unlock();
}

esp_err_t oled_flush(void)
{
    if (!s_ok) return ESP_ERR_INVALID_STATE;
    esp_err_t err = ESP_OK;
    i2c_bus_lock();
    // Page by page: the SH1106 has no horizontal addressing mode.
    for (int page = 0; page < OLED_ROWS && err == ESP_OK; page++) {
        const uint8_t pos[] = {
            (uint8_t)(0xB0 | page),          // page address
            (uint8_t)(0x00 | (COL_OFFSET & 0x0F)), // column low nibble
            (uint8_t)(0x10 | (COL_OFFSET >> 4)),   // column high nibble
        };
        err = send_cmds(pos, sizeof(pos));
        if (err != ESP_OK) break;
        uint8_t data[1 + OLED_WIDTH];
        data[0] = 0x40; // control byte: display data follows
        memcpy(&data[1], &s_fb[page * OLED_WIDTH], OLED_WIDTH);
        err = i2c_master_transmit(s_dev, data, sizeof(data), 200);
    }
    i2c_bus_unlock();
    return err;
}

// ---------------------------------------------------------------------------
// Drawing
// ---------------------------------------------------------------------------
void oled_clear(void) { memset(s_fb, 0, sizeof(s_fb)); }

void oled_pixel(int x, int y, bool on)
{
    if (x < 0 || x >= OLED_WIDTH || y < 0 || y >= OLED_HEIGHT) return;
    uint8_t *b = &s_fb[(y >> 3) * OLED_WIDTH + x];
    uint8_t m = (uint8_t)(1u << (y & 7));
    if (on) *b |= m; else *b &= (uint8_t)~m;
}

void oled_fill(int x, int y, int w, int h, bool on)
{
    for (int j = 0; j < h; j++) {
        for (int i = 0; i < w; i++) oled_pixel(x + i, y + j, on);
    }
}

void oled_hline(int x, int y, int w) { oled_fill(x, y, w, 1, true); }
void oled_vline(int x, int y, int h) { oled_fill(x, y, 1, h, true); }

void oled_text_scaled(int x, int y, int scale, const char *s)
{
    if (scale < 1) scale = 1;
    for (; *s; s++) {
        uint8_t ch = (uint8_t)*s;
        if (ch >= 128) ch = '?';
        const uint8_t *g = font8x8_basic[ch];
        for (int r = 0; r < 8; r++) {
            for (int c = 0; c < 8; c++) {
                bool on = (g[r] >> c) & 1;
                if (scale == 1) oled_pixel(x + c, y + r, on);
                else oled_fill(x + c * scale, y + r * scale, scale, scale, on);
            }
        }
        x += 8 * scale;
    }
}

void oled_text(int x, int row, const char *s)
{
    oled_text_scaled(x, row * 8, 1, s);
}

void oled_text_right(int x_right, int row, const char *s)
{
    oled_text(x_right - 8 * (int)strlen(s) + 1, row, s);
}

void oled_invert_row(int row)
{
    if (row < 0 || row >= OLED_ROWS) return;
    for (int x = 0; x < OLED_WIDTH; x++) s_fb[row * OLED_WIDTH + x] ^= 0xFF;
}
