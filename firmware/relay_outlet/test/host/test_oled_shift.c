#include "check.h"
#include "oled_shift.h"

static uint8_t fb[128 * 8], out[128 * 8];

static void set(uint8_t *b, int x, int y) { b[(y >> 3) * 128 + x] |= (uint8_t)(1u << (y & 7)); }
static int get(const uint8_t *b, int x, int y) { return (b[(y >> 3) * 128 + x] >> (y & 7)) & 1; }

int main(void)
{
    // A pseudo-random picture.
    unsigned seed = 12345;
    for (int y = 0; y < 64; y++)
        for (int x = 0; x < 128; x++) {
            seed = seed * 1103515245u + 12345u;
            if ((seed >> 16) & 1) set(fb, x, y);
        }

    // No shift: identical.
    oled_shift_apply(fb, out, 0, 0);
    CHECK(memcmp(fb, out, sizeof(fb)) == 0);

    // Every shift used by the firmware: pixel (x, y) lands on (x + dx, y + dy),
    // the vacated edge is dark, and what leaves the panel is dropped.
    for (int dx = 0; dx <= 4; dx++) {
        for (int dy = 0; dy <= 1; dy++) {
            oled_shift_apply(fb, out, dx, dy);
            int bad = 0;
            for (int y = 0; y < 64; y++)
                for (int x = 0; x < 128; x++) {
                    int want = (x >= dx && y >= dy) ? get(fb, x - dx, y - dy) : 0;
                    bad += get(out, x, y) != want;
                }
            CHECK(bad == 0);
        }
    }

    // A pixel on a page boundary crosses into the next page.
    memset(fb, 0, sizeof(fb));
    set(fb, 10, 7);
    oled_shift_apply(fb, out, 0, 1);
    CHECK(get(out, 10, 8) && !get(out, 10, 7));

    // Content inside the 124 x 63 safe area is never lost at the largest shift.
    memset(fb, 0, sizeof(fb));
    set(fb, 123, 62);
    oled_shift_apply(fb, out, 4, 1);
    CHECK(get(out, 127, 63));

    TEST_DONE("oled_shift");
    return 0;
}
