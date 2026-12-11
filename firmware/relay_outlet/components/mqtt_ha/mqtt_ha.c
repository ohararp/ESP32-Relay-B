#include "mqtt_ha.h"

#include "cores.h"
#include "meter.h"
#include "net_wifi.h"
#include "relay_ctrl.h"
#include "settings.h"
#include "storage.h"
#include "zcd.h"

#include "esp_app_desc.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mqtt_client.h"
#include <stdio.h>
#include <string.h>

static const char *TAG = "mqtt";

#define PUBLISH_PERIOD_MS 10000

static esp_mqtt_client_handle_t s_client;
static TaskHandle_t s_task;
static volatile bool s_connected;
static bool s_enabled;
static settings_net_t s_net; // the client keeps pointers into this
static char s_t_status[48], s_t_state[48], s_t_cmd[56], s_t_clear[56];

// ---------------------------------------------------------------------------
// Home Assistant discovery
// ---------------------------------------------------------------------------
typedef struct {
    const char *type;    // switch / sensor / binary_sensor / button
    const char *id;      // entity id suffix and JSON key in the state message
    const char *name;
    const char *extra;   // further config fields, each starting with a comma
} entity_t;

static const entity_t ENTITIES[] = {
    { "switch", "relay", "Relay",
      ",\"value_template\":\"{{ value_json.relay }}\"" },
    { "sensor", "power", "Power",
      ",\"device_class\":\"power\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"W\""
      ",\"value_template\":\"{{ value_json.power }}\"" },
    { "sensor", "voltage", "Voltage",
      ",\"device_class\":\"voltage\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"V\""
      ",\"value_template\":\"{{ value_json.voltage }}\"" },
    { "sensor", "current", "Current",
      ",\"device_class\":\"current\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"A\""
      ",\"value_template\":\"{{ value_json.current }}\"" },
    { "sensor", "energy", "Energy",
      ",\"device_class\":\"energy\",\"state_class\":\"total_increasing\",\"unit_of_measurement\":\"kWh\""
      ",\"value_template\":\"{{ value_json.energy }}\"" },
    { "sensor", "energy_today", "Energy today",
      ",\"device_class\":\"energy\",\"state_class\":\"total_increasing\",\"unit_of_measurement\":\"kWh\""
      ",\"value_template\":\"{{ value_json.energy_today }}\"" },
    { "sensor", "power_factor", "Power factor",
      ",\"device_class\":\"power_factor\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"%\""
      ",\"value_template\":\"{{ value_json.power_factor }}\"" },
    { "sensor", "frequency", "Mains frequency",
      ",\"device_class\":\"frequency\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"Hz\""
      ",\"entity_category\":\"diagnostic\",\"value_template\":\"{{ value_json.frequency }}\"" },
    { "sensor", "rssi", "Wi-Fi signal",
      ",\"device_class\":\"signal_strength\",\"state_class\":\"measurement\",\"unit_of_measurement\":\"dBm\""
      ",\"entity_category\":\"diagnostic\",\"value_template\":\"{{ value_json.rssi }}\"" },
    { "binary_sensor", "overload", "Tripped",
      ",\"device_class\":\"problem\",\"value_template\":\"{{ value_json.overload }}\"" },
    { "sensor", "trip_cause", "Trip cause",
      ",\"entity_category\":\"diagnostic\",\"value_template\":\"{{ value_json.trip_cause }}\"" },
    { "binary_sensor", "contact_stuck", "Contact stuck",
      ",\"device_class\":\"problem\",\"value_template\":\"{{ value_json.contact_stuck }}\"" },
    { "binary_sensor", "no_load", "No load",
      ",\"device_class\":\"problem\",\"value_template\":\"{{ value_json.no_load }}\"" },
    { "binary_sensor", "load", "Load drawing",
      ",\"device_class\":\"running\",\"value_template\":\"{{ value_json.load }}\"" },
    { "binary_sensor", "sd_low", "SD card nearly full",
      ",\"device_class\":\"problem\",\"entity_category\":\"diagnostic\""
      ",\"value_template\":\"{{ value_json.sd_low }}\"" },
    // Clears a latched trip. It never switches the relay on.
    { "button", "clear_trip", "Clear trip", "" },
};

static void publish_discovery(void)
{
    const char *host = s_net.hostname;
    const esp_app_desc_t *app = esp_app_get_description();
    static char topic[96], payload[900];
    static char cmd[80], state[80];

    for (size_t i = 0; i < sizeof(ENTITIES) / sizeof(ENTITIES[0]); i++) {
        const entity_t *e = &ENTITIES[i];
        snprintf(topic, sizeof(topic), "homeassistant/%s/%s/%s/config", e->type, host, e->id);
        cmd[0] = 0;
        // A button has a command and no state.
        snprintf(state, sizeof(state), ",\"state_topic\":\"%s\"", s_t_state);
        if (strcmp(e->type, "button") == 0) state[0] = 0;
        if (strcmp(e->type, "switch") == 0) {
            snprintf(cmd, sizeof(cmd), ",\"command_topic\":\"%s\"", s_t_cmd);
        } else if (strcmp(e->type, "button") == 0) {
            snprintf(cmd, sizeof(cmd), ",\"command_topic\":\"%s\"", s_t_clear);
        }
        int n = snprintf(payload, sizeof(payload),
            "{\"name\":\"%s\",\"unique_id\":\"%s_%s\"%s"
            ",\"availability_topic\":\"%s\"%s%s"
            ",\"device\":{\"identifiers\":[\"%s\"],\"name\":\"%s\",\"manufacturer\":\"ohararp\""
            ",\"model\":\"ESP32-Relay-B\",\"sw_version\":\"%s\",\"configuration_url\":\"http://%s.local/\"}}",
            e->name, host, e->id, state, s_t_status, cmd,
            e->extra, host, host, app->version, host);
        if (n >= (int)sizeof(payload)) {
            ESP_LOGE(TAG, "discovery payload for %s too long", e->id);
            continue;
        }
        esp_mqtt_client_publish(s_client, topic, payload, n, 1, 1);
    }
}

static void publish_state(void)
{
    meter_reading_t m;
    meter_get(&m);
    relay_status_t st;
    relay_ctrl_get_status(&st);
    storage_status_t sto;
    storage_get_status(&sto);
    zcd_stats_t zc;
    zcd_get_stats(&zc);
    static char payload[640];
    int n = snprintf(payload, sizeof(payload),
        "{\"relay\":\"%s\",\"overload\":\"%s\",\"trip_cause\":\"%s\",\"trip_amps\":%.1f"
        ",\"contact_stuck\":\"%s\",\"no_load\":\"%s\",\"load\":\"%s\",\"sd_low\":\"%s\""
        ",\"power\":%.1f,\"voltage\":%.1f,\"current\":%.3f"
        ",\"power_factor\":%.0f,\"energy\":%.3f,\"energy_today\":%.3f,\"frequency\":%.2f"
        ",\"zc_width_us\":%lu,\"zc_refused\":%lu,\"start_wait_s\":%lu"
        ",\"rssi\":%d,\"source\":\"%s\"}",
        st.on ? "ON" : "OFF", st.tripped ? "ON" : "OFF", trip_cause_str(st.trip_cause), st.trip_amps,
        m.alarm_stuck ? "ON" : "OFF", m.alarm_no_load ? "ON" : "OFF", m.load_seen ? "ON" : "OFF",
        sto.card_low ? "ON" : "OFF", m.power_w, m.voltage_v, m.current_a,
        m.pf * 100.0f, m.energy_kwh, m.energy_today_kwh, m.freq_hz,
        (unsigned long)zc.width_us, (unsigned long)zc.refused, (unsigned long)st.start_wait_s,
        net_wifi_rssi(), relay_src_str(st.src));
    if (n >= (int)sizeof(payload)) n = sizeof(payload) - 1;
    esp_mqtt_client_publish(s_client, s_t_state, payload, n, 0, 1);
}

// ---------------------------------------------------------------------------
static void on_command(const char *data, int len)
{
    char cmd[12] = {0};
    if (len <= 0 || len >= (int)sizeof(cmd)) return;
    memcpy(cmd, data, len);
    bool want;
    if (strcasecmp(cmd, "ON") == 0) want = true;
    else if (strcasecmp(cmd, "OFF") == 0) want = false;
    else if (strcasecmp(cmd, "TOGGLE") == 0) want = !relay_ctrl_is_on();
    else return;
    esp_err_t err = relay_ctrl_request(want, RELAY_SRC_MQTT);
    if (err != ESP_OK) ESP_LOGW(TAG, "command %s refused (%s)", cmd, esp_err_to_name(err));
    if (s_task) xTaskNotifyGive(s_task); // report the state that is actually in force
}

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    esp_mqtt_event_handle_t ev = data;
    switch ((esp_mqtt_event_id_t)id) {
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "connected to %s", s_net.mqtt_uri);
        s_connected = true;
        esp_mqtt_client_subscribe(s_client, s_t_cmd, 1);
        esp_mqtt_client_subscribe(s_client, s_t_clear, 1);
        publish_discovery();
        esp_mqtt_client_publish(s_client, s_t_status, "online", 0, 1, 1);
        if (s_task) xTaskNotifyGive(s_task);
        break;
    case MQTT_EVENT_DISCONNECTED:
        if (s_connected) ESP_LOGW(TAG, "disconnected");
        s_connected = false;
        break;
    case MQTT_EVENT_DATA:
        // Commands are short: only complete, unfragmented messages are accepted.
        if (ev->topic_len == (int)strlen(s_t_cmd) && memcmp(ev->topic, s_t_cmd, ev->topic_len) == 0 &&
            ev->current_data_offset == 0 && ev->data_len == ev->total_data_len) {
            on_command(ev->data, ev->data_len);
        } else if (ev->topic_len == (int)strlen(s_t_clear) &&
                   memcmp(ev->topic, s_t_clear, ev->topic_len) == 0) {
            // "Clear trip" button: clears the latch, never switches on.
            relay_ctrl_clear_trip();
            if (s_task) xTaskNotifyGive(s_task);
        }
        break;
    default:
        break;
    }
}

static void on_relay_change(const relay_event_t *ev, void *ctx)
{
    if (s_task) xTaskNotifyGive(s_task);
}

static void mqtt_task(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(PUBLISH_PERIOD_MS));
        if (s_connected) publish_state();
    }
}

void mqtt_ha_start(void)
{
    settings_get_net(&s_net);
    if (!s_net.mqtt_uri[0]) {
        ESP_LOGI(TAG, "no broker configured: MQTT off");
        return;
    }
    snprintf(s_t_status, sizeof(s_t_status), "%s/status", s_net.hostname);
    snprintf(s_t_state, sizeof(s_t_state), "%s/state", s_net.hostname);
    snprintf(s_t_cmd, sizeof(s_t_cmd), "%s/relay/set", s_net.hostname);
    snprintf(s_t_clear, sizeof(s_t_clear), "%s/trip/clear", s_net.hostname);

    esp_mqtt_client_config_t cfg = {
        .broker.address.uri = s_net.mqtt_uri,
        .credentials.client_id = s_net.hostname,
        .credentials.username = s_net.mqtt_user[0] ? s_net.mqtt_user : NULL,
        .credentials.authentication.password = s_net.mqtt_pass[0] ? s_net.mqtt_pass : NULL,
        .session.last_will = { .topic = s_t_status, .msg = "offline", .qos = 1, .retain = 1 },
        .session.keepalive = 30,
    };
    s_client = esp_mqtt_client_init(&cfg);
    if (!s_client) {
        ESP_LOGE(TAG, "client init failed (check the broker address \"%s\")", s_net.mqtt_uri);
        return;
    }
    s_enabled = true;
    esp_mqtt_client_register_event(s_client, ESP_EVENT_ANY_ID, on_event, NULL);
    xTaskCreatePinnedToCore(mqtt_task, "mqtt_pub", 4096, NULL, 4, &s_task, CORE_SYSTEM);
    relay_ctrl_on_change(on_relay_change, NULL);
    esp_mqtt_client_start(s_client); // connects and reconnects on its own
}

bool mqtt_ha_enabled(void) { return s_enabled; }
bool mqtt_ha_connected(void) { return s_connected; }
