// Burn-in shift of a 128 x 64 page-major framebuffer: pure logic, host-testable.
// fb[page * 128 + x], bit n of a byte = pixel row page * 8 + n.
#pragma once

#include <stdint.h>
#include <string.h>

#define OLED_SHIFT_COLS 128
#define OLED_SHIFT_PAGES 8

// Copy `fb` to `out` moved right by dx and down by dy pixels (both >= 0).
// Pixels pushed past the right or bottom edge are dropped; the vacated
// columns and rows are dark.
static inline void oled_shift_apply(const uint8_t *fb, uint8_t *out, int dx, int dy)
{
    memset(out, 0, OLED_SHIFT_COLS * OLED_SHIFT_PAGES);
    for (int x = 0; x + dx < OLED_SHIFT_COLS; x++) {
        uint64_t col = 0; // one column as a 64-bit strip, bit = row
        for (int p = 0; p < OLED_SHIFT_PAGES; p++) {
            col |= (uint64_t)fb[p * OLED_SHIFT_COLS + x] << (8 * p);
        }
        col <<= dy;
        for (int p = 0; p < OLED_SHIFT_PAGES; p++) {
            out[p * OLED_SHIFT_COLS + x + dx] = (uint8_t)(col >> (8 * p));
        }
    }
}
