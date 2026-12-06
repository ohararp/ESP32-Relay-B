#include "ds3231.h"
#include "i2c_bus.h"

#include "esp_log.h"

static const char *TAG = "ds3231";

#define REG_SECONDS 0x00
#define REG_STATUS  0x0F
#define REG_TEMP_MSB 0x11

#define STATUS_OSF 0x80 // oscillator stop flag

static i2c_master_dev_handle_t s_dev;
static bool s_present;

static uint8_t bcd2dec(uint8_t b) { return (uint8_t)((b >> 4) * 10 + (b & 0x0F)); }
static uint8_t dec2bcd(uint8_t d) { return (uint8_t)(((d / 10) << 4) | (d % 10)); }

// Portable UTC struct-tm <-> days-since-epoch (Howard Hinnant's algorithm),
// avoiding any dependence on the process TZ.
static long days_from_civil(int y, unsigned m, unsigned d)
{
    y -= m <= 2;
    long era = (y >= 0 ? y : y - 399) / 400;
    unsigned yoe = (unsigned)(y - era * 400);
    unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097L + (long)doe - 719468L;
}

static void civil_from_days(long z, int *y, unsigned *m, unsigned *d)
{
    z += 719468L;
    long era = (z >= 0 ? z : z - 146096) / 146097;
    unsigned doe = (unsigned)(z - era * 146097);
    unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int yy = (int)(yoe) + (int)(era * 400);
    unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    unsigned mp = (5 * doy + 2) / 153;
    *d = doy - (153 * mp + 2) / 5 + 1;
    *m = mp + (mp < 10 ? 3 : -9);
    *y = yy + (*m <= 2);
}

static esp_err_t read_regs(uint8_t start, uint8_t *buf, size_t len)
{
    return i2c_master_transmit_receive(s_dev, &start, 1, buf, len, 100);
}

esp_err_t ds3231_init(void)
{
    if (i2c_bus_probe(DS3231_I2C_ADDR) != ESP_OK) {
        ESP_LOGI(TAG, "no RTC fitted: the clock comes from the network or a browser");
        return ESP_ERR_NOT_FOUND;
    }
    esp_err_t err = i2c_bus_add_device(DS3231_I2C_ADDR, 400000, &s_dev);
    if (err != ESP_OK) {
        return err;
    }
    s_present = true;
    bool invalid = false;
    if (ds3231_time_invalid(&invalid) == ESP_OK && invalid) {
        ESP_LOGW(TAG, "RTC found, but its time is not set (new chip or empty coin cell)");
    } else {
        ESP_LOGI(TAG, "RTC found");
    }
    return ESP_OK;
}

bool ds3231_present(void) { return s_present; }

esp_err_t ds3231_get_epoch(time_t *out_epoch)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    uint8_t r[7];
    i2c_bus_lock();
    esp_err_t err = read_regs(REG_SECONDS, r, sizeof(r));
    i2c_bus_unlock();
    if (err != ESP_OK) {
        return err;
    }

    int sec = bcd2dec(r[0] & 0x7F);
    int min = bcd2dec(r[1] & 0x7F);
    int hour = bcd2dec(r[2] & 0x3F); // 24h mode (bit6 = 0)
    int mday = bcd2dec(r[4] & 0x3F);
    int mon = bcd2dec(r[5] & 0x1F);          // 1..12
    int year = 2000 + bcd2dec(r[6]);         // assume 20xx

    long days = days_from_civil(year, (unsigned)mon, (unsigned)mday);
    *out_epoch = (time_t)(days * 86400L + hour * 3600L + min * 60L + sec);
    return ESP_OK;
}

esp_err_t ds3231_set_epoch(time_t epoch)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    long days = (long)(epoch / 86400);
    long rem = (long)(epoch % 86400);
    if (rem < 0) { rem += 86400; days -= 1; }

    int hour = (int)(rem / 3600);
    int min = (int)((rem % 3600) / 60);
    int sec = (int)(rem % 60);

    int year; unsigned mon, mday;
    civil_from_days(days, &year, &mon, &mday);

    uint8_t w[8];
    w[0] = REG_SECONDS;
    w[1] = dec2bcd((uint8_t)sec);
    w[2] = dec2bcd((uint8_t)min);
    w[3] = dec2bcd((uint8_t)hour); // 24h
    w[4] = 1;                      // day-of-week (unused, keep valid 1..7)
    w[5] = dec2bcd((uint8_t)mday);
    w[6] = dec2bcd((uint8_t)mon);
    w[7] = dec2bcd((uint8_t)(year - 2000));

    i2c_bus_lock();
    esp_err_t err = i2c_master_transmit(s_dev, w, sizeof(w), 100);
    if (err == ESP_OK) {
        // Clear OSF so subsequent reads report valid time.
        uint8_t st[2];
        uint8_t addr = REG_STATUS;
        if (i2c_master_transmit_receive(s_dev, &addr, 1, &st[1], 1, 100) == ESP_OK) {
            st[0] = REG_STATUS;
            st[1] &= (uint8_t)~STATUS_OSF;
            i2c_master_transmit(s_dev, st, 2, 100);
        }
    }
    i2c_bus_unlock();
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "RTC set to %04d-%02u-%02u %02d:%02d:%02d UTC",
                 year, mon, mday, hour, min, sec);
    }
    return err;
}

esp_err_t ds3231_time_invalid(bool *invalid)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    uint8_t st;
    i2c_bus_lock();
    esp_err_t err = read_regs(REG_STATUS, &st, 1);
    i2c_bus_unlock();
    if (err != ESP_OK) {
        return err;
    }
    if (invalid) *invalid = (st & STATUS_OSF) != 0;
    return ESP_OK;
}

esp_err_t ds3231_temperature(float *temp_c)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    uint8_t t[2];
    i2c_bus_lock();
    esp_err_t err = read_regs(REG_TEMP_MSB, t, 2);
    i2c_bus_unlock();
    if (err != ESP_OK) {
        return err;
    }
    int8_t msb = (int8_t)t[0];
    if (temp_c) *temp_c = (float)msb + ((t[1] >> 6) * 0.25f);
    return ESP_OK;
}
