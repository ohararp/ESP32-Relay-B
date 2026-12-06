// MQTT client with Home Assistant discovery. Off while no broker is set.
//
// Topics (<host> = the hostname from settings):
//   <host>/status      "online" / "offline" (last will), retained
//   <host>/state       JSON with the relay state and all readings, every 10 s and on a switch
//   <host>/relay/set   command: "ON", "OFF" or "TOGGLE"
//   homeassistant/<type>/<host>/<entity>/config   discovery, retained
#pragma once

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

void mqtt_ha_start(void);
bool mqtt_ha_enabled(void);   // a broker is configured
bool mqtt_ha_connected(void);

#ifdef __cplusplus
}
#endif
