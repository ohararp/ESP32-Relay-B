idf_component_register(
    SRCS "web_server.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_http_server esp_timer esp_app_format app_update
             access bl0937 bringup zcd cores meter relay_ctrl scheduler settings sd_log storage sntp_time net_wifi live_buf oled mqtt_ha ds3231
    EMBED_FILES "www/index.html" "www/app.js" "www/chart.min.js"
                "www/icon.svg" "www/apple-touch-icon.png" "www/icon-512.png"
)
