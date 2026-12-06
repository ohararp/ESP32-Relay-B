#include "eeprom_at24.h"
#include "i2c_bus.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include <string.h>

static const char *TAG = "eeprom";

#define PAGE_SIZE 32

static i2c_master_dev_handle_t s_mem;
static i2c_master_dev_handle_t s_sn;
static bool s_present;
static int s_latest = -1;   // slot of the newest valid checkpoint
static uint32_t s_seq;

// Wait for the internal write cycle to finish (~5 ms max) by ACK-polling: the
// device NACKs its address while busy, then ACKs once the write completes.
// Re-setting the address pointer to 0 with no data is a harmless probe.
static void ack_poll(void)
{
    uint8_t addr_ptr[2] = {0, 0};
    for (int i = 0; i < 20; i++) {
        if (i2c_master_transmit(s_mem, addr_ptr, 2, 20) == ESP_OK) {
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(1));
    }
}

esp_err_t eeprom_at24_read(uint16_t addr, void *buf, size_t len)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    uint8_t a[2] = { (uint8_t)(addr >> 8), (uint8_t)(addr & 0xFF) };
    i2c_bus_lock();
    esp_err_t err = i2c_master_transmit_receive(s_mem, a, 2, buf, len, 200);
    i2c_bus_unlock();
    return err;
}

esp_err_t eeprom_at24_write(uint16_t addr, const void *buf, size_t len)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    const uint8_t *src = (const uint8_t *)buf;
    esp_err_t err = ESP_OK;

    i2c_bus_lock();
    while (len > 0) {
        // Bytes remaining in the current 32-byte page.
        size_t page_space = PAGE_SIZE - (addr % PAGE_SIZE);
        size_t chunk = len < page_space ? len : page_space;

        uint8_t tx[2 + PAGE_SIZE];
        tx[0] = (uint8_t)(addr >> 8);
        tx[1] = (uint8_t)(addr & 0xFF);
        memcpy(&tx[2], src, chunk);

        err = i2c_master_transmit(s_mem, tx, 2 + chunk, 200);
        if (err != ESP_OK) {
            break;
        }
        ack_poll(); // wait out the ~5 ms internal write cycle

        addr += chunk;
        src += chunk;
        len -= chunk;
    }
    i2c_bus_unlock();
    return err;
}

esp_err_t eeprom_at24_init(void)
{
    if (i2c_bus_probe(EEPROM_AT24_ADDR) != ESP_OK) {
        ESP_LOGW(TAG, "no EEPROM at 0x%02X: the energy total will not survive a power cut",
                 EEPROM_AT24_ADDR);
        return ESP_ERR_NOT_FOUND;
    }
    esp_err_t err = i2c_bus_add_device(EEPROM_AT24_ADDR, 400000, &s_mem);
    if (err != ESP_OK) return err;
    err = i2c_bus_add_device(EEPROM_AT24_SN_ADDR, 400000, &s_sn);
    if (err != ESP_OK) return err;
    s_present = true;
    return ESP_OK;
}

bool eeprom_at24_present(void) { return s_present; }

esp_err_t eeprom_at24_serial(uint8_t out[16])
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    uint8_t a[2] = { 0x00, 0x08 };
    i2c_bus_lock();
    esp_err_t err = i2c_master_transmit_receive(s_sn, a, 2, out, 16, 200);
    i2c_bus_unlock();
    return err;
}

bool eeprom_energy_load(energy_ckpt_t *out)
{
    memset(out, 0, sizeof(*out));
    s_latest = -1;
    s_seq = 0;
    if (!s_present) return false;

    static energy_ckpt_t slots[ENERGY_CKPT_SLOTS];
    if (eeprom_at24_read(EEPROM_ENERGY_BASE, slots, sizeof(slots)) != ESP_OK) {
        ESP_LOGE(TAG, "energy checkpoint read failed");
        return false;
    }
    s_latest = energy_ckpt_latest(slots, ENERGY_CKPT_SLOTS);
    if (s_latest < 0) {
        ESP_LOGI(TAG, "no energy checkpoint yet");
        return false;
    }
    *out = slots[s_latest];
    s_seq = out->seq;
    ESP_LOGI(TAG, "energy checkpoint: slot %d, seq %lu, %.3f kWh", s_latest,
             (unsigned long)s_seq, out->energy_mwh / 1e6);
    return true;
}

esp_err_t eeprom_energy_save(const energy_ckpt_t *in)
{
    if (!s_present) return ESP_ERR_INVALID_STATE;
    energy_ckpt_t c = *in;
    c.seq = s_seq + 1;
    c.crc = energy_ckpt_crc(&c);
    int slot = energy_ckpt_next_slot(s_latest, ENERGY_CKPT_SLOTS);
    uint16_t addr = (uint16_t)(EEPROM_ENERGY_BASE + slot * sizeof(energy_ckpt_t));

    esp_err_t err = eeprom_at24_write(addr, &c, sizeof(c));
    energy_ckpt_t back;
    if (err == ESP_OK) err = eeprom_at24_read(addr, &back, sizeof(back));
    if (err == ESP_OK && memcmp(&back, &c, sizeof(c)) != 0) err = ESP_ERR_INVALID_CRC;
    if (err != ESP_OK) {
        // The previous slot is untouched and still the newest valid one.
        ESP_LOGW(TAG, "energy checkpoint write failed: %s", esp_err_to_name(err));
        return err;
    }
    s_latest = slot;
    s_seq = c.seq;
    return ESP_OK;
}
