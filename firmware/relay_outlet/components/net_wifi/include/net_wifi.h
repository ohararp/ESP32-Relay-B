// Wi-Fi. Normal mode: station on the network saved in settings, reconnecting
// with backoff. Setup mode: when no network is saved (or the caller forces it)
// the device runs its own access point, named after the hostname, at
// 192.168.4.1 so the setup page can be reached. The access point is WPA2 with
// a password made at random on every start and shown on the display.
#pragma once

#include "esp_err.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define NET_WIFI_SETUP_IP "192.168.4.1"

// Start Wi-Fi. force_setup = true starts the setup access point even if a
// network is saved (buttons B + C held at boot).
esp_err_t net_wifi_start(bool force_setup);

// True while the setup access point is running.
bool net_wifi_in_setup_mode(void);

// Name of the setup access point (empty when not in setup mode).
const char *net_wifi_ap_ssid(void);

// Its password: 8 digits made at random on every start, shown on the display
// and written to the log. Empty when the access point is open (bench build
// option) or not running.
const char *net_wifi_ap_password(void);

// True once the station has an IP address.
bool net_wifi_is_connected(void);

// Blocks up to timeout_ms for connectivity. Returns true if connected.
bool net_wifi_wait_connected(uint32_t timeout_ms);

// Fills a dotted-quad string (needs >= 16 bytes): the station address, or the
// access point address in setup mode. Empty if neither.
void net_wifi_ip_str(char *buf, size_t len);

// Current AP RSSI in dBm (0 if unknown).
int net_wifi_rssi(void);

typedef struct {
    char   ssid[33];
    int8_t rssi;
    bool   secure;
} net_wifi_ap_t;

// Scan for networks (blocks 2-3 s). Strongest first, duplicates removed.
// Returns the number written to `out`.
int net_wifi_scan(net_wifi_ap_t *out, int max);

#ifdef __cplusplus
}
#endif
