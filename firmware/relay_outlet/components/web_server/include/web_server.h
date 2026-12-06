// HTTP server on port 80: the control page, its JSON API, CSV log download and
// firmware upload. There is no login: anyone on the local network can use it.
// Requests that change something must carry the header "X-Outlet: 1", which a
// page on another site cannot send, so a foreign web page cannot switch the relay.
#pragma once

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

esp_err_t web_server_start(void);

#ifdef __cplusplus
}
#endif
