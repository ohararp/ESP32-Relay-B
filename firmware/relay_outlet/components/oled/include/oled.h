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

// Burn-in protection: the whole picture is drawn shifted right by dx (0..OLED_SHIFT_X)
// and down by dy (0..OLED_SHIFT_Y) pixels. Callers keep their content inside
// OLED_SAFE_W x OLED_SAFE_H so nothing is cut off, and step the shift slowly.
#define OLED_SHIFT_X 4
#define OLED_SHIFT_Y 1
#define OLED_SAFE_W  (OLED_WIDTH - OLED_SHIFT_X)   // 124
#define OLED_SAFE_H  (OLED_HEIGHT - OLED_SHIFT_Y)  // 63
void oled_set_shift(int dx, int dy);

// Switch the panel itself on or off (display RAM is kept).
void oled_panel(bool on);

// ---- Power policy (persisted in NVS) ---------------------------------------
//   AUTO   - on for `timeout_s` after a button press, otherwise off: this is
//            what protects the panel from burn-in. Any button lights it again.
//   ALWAYS - on until explicitly put to sleep (the pixel shift still applies).
typedef enum { OLED_POLICY_AUTO = 0, OLED_POLICY_ALWAYS = 1 } oled_policy_t;

void oled_wake(void);           // on now (AUTO: for timeout_s)
void oled_sleep(void);          // off now, until the next oled_wake()
bool oled_enabled(void);        // computed: should the panel be lit right now?

oled_policy_t oled_get_policy(void);
uint32_t      oled_get_timeout_s(void);
esp_err_t     oled_set_policy(oled_policy_t p, uint32_t timeout_s); // persists

#ifdef __cplusplus
}
#endif
