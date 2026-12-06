// 128x64 monochrome OLED over I2C: the 1.3" SH1106 module on the lid (default)
// or a 0.96" SSD1306 (CONFIG_OUTLET_OLED_SSD1306). Framebuffer drawing with an
// 8x8 font, scaled text and simple graphics; power policy for the panel.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define OLED_WIDTH  128
#define OLED_HEIGHT 64
#define OLED_ROWS   (OLED_HEIGHT / 8) // 8 rows of 8-pixel text, 16 characters each

// Probe for the panel (0x3C / 0x3D) and initialise it. ESP_ERR_NOT_FOUND if absent.
esp_err_t oled_init(void);
bool      oled_present(void);

// ---- Drawing into the framebuffer (oled_flush pushes it to the panel) ------
void oled_clear(void);
void oled_pixel(int x, int y, bool on);
void oled_hline(int x, int y, int w);
void oled_vline(int x, int y, int h);
void oled_fill(int x, int y, int w, int h, bool on);
// 8x8 text at pixel column x, text row 0..7.
void oled_text(int x, int row, const char *s);
// 8x8 text right-aligned so that it ends at pixel column x_right.
void oled_text_right(int x_right, int row, const char *s);
// Text scaled by an integer factor, top-left corner at pixel (x, y).
void oled_text_scaled(int x, int y, int scale, const char *s);
// Invert a text row (menu highlight).
void oled_invert_row(int row);
esp_err_t oled_flush(void);

// Switch the panel itself on or off (display RAM is kept).
void oled_panel(bool on);

// ---- Power policy (persisted in NVS) ---------------------------------------
//   AUTO   - on while a browser has the page open, or for `timeout_s` after
//            a button press; otherwise off (protects the panel from burn-in).
//   ALWAYS - on until explicitly put to sleep.
typedef enum { OLED_POLICY_AUTO = 0, OLED_POLICY_ALWAYS = 1 } oled_policy_t;

void oled_wake(void);           // on now (AUTO: for timeout_s)
void oled_sleep(void);          // off now; viewers are ignored until they go away
bool oled_enabled(void);        // computed: should the panel be lit right now?
void oled_viewer_seen(void);    // web server: a browser just polled the page
bool oled_viewer_active(void);

oled_policy_t oled_get_policy(void);
uint32_t      oled_get_timeout_s(void);
esp_err_t     oled_set_policy(oled_policy_t p, uint32_t timeout_s); // persists

#ifdef __cplusplus
}
#endif
