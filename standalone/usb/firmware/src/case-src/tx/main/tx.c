#include "init.h"

#include <stdbool.h>
#include <string.h>

#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "power_wire.h"

/* Written by the ESP-NOW receive callback in the Wi-Fi task. */
static volatile bool pending;
static volatile int8_t pending_qdbm;
static volatile uint8_t pending_seq;

/* Wi-Fi task context. esp_wifi_set_max_tx_power() waits on the Wi-Fi task,
 * so calling it here deadlocks; the send loop applies the request. */
static void on_command(const esp_now_recv_info_t *info, const uint8_t *data,
                       int len) {
    const uint8_t rx_mac[6] = {0x1A, 0x00, 0x00, 0x00, TX_WIFI_CONFIG.room,
                               0x01};

    if (info == NULL || data == NULL || len != sizeof(power_wire_command_t)) {
        return;
    }

    if (data[0] != POWER_WIRE_MAGIC || data[1] != POWER_WIRE_COMMAND) {
        return;
    }

    if (memcmp(info->src_addr, rx_mac, sizeof(rx_mac)) != 0) {
        return;
    }

    power_wire_command_t cmd;
    memcpy(&cmd, data, sizeof(cmd));

    pending_qdbm = cmd.qdbm;
    pending_seq = cmd.seq;
    pending = true;
}

static void apply_pending_power(void) {
    if (!pending) {
        return;
    }

    pending = false;

    int8_t req = pending_qdbm;
    uint8_t seq = pending_seq;
    esp_err_t err = esp_wifi_set_max_tx_power(req);

    if (err != ESP_OK) {
        ESP_LOGW(TAG, "set tx power %d: %s", req, esp_err_to_name(err));
    }

    int8_t applied = 0;
    err = esp_wifi_get_max_tx_power(&applied);

    if (err != ESP_OK) {
        ESP_LOGW(TAG, "get tx power: %s", esp_err_to_name(err));
        return;
    }

    power_wire_ack_t ack = {
        .magic = POWER_WIRE_MAGIC,
        .kind = POWER_WIRE_ACK,
        .req_qdbm = req,
        .applied_qdbm = applied,
        .seq = seq,
    };

    err = esp_now_send(TX_WIFI_CONFIG.peer.peer_addr, (const uint8_t *)&ack,
                       sizeof(ack));

    if (err != ESP_OK) {
        ESP_LOGW(TAG, "power ack send: %s", esp_err_to_name(err));
    }

    ESP_LOGI(TAG, "remote power: req=%d applied=%d qdBm", req, applied);
}

void app_main(void) {

    init_tx(&TX_WIFI_CONFIG);

    ERR_CHECK(esp_now_register_recv_cb(on_command));
    ERR_CHECK(esp_wifi_set_max_tx_power(TX_WIFI_CONFIG.initial_qdbm));

    int8_t applied = 0;

    ERR_CHECK(esp_wifi_get_max_tx_power(&applied));
    ESP_LOGI(TAG, "tx power: req=%d applied=%d qdBm",
             TX_WIFI_CONFIG.initial_qdbm, applied);

    TickType_t period = pdMS_TO_TICKS(1000 / TX_WIFI_CONFIG.send_hz);
    uint32_t count = 0;

    for (;;) {
        apply_pending_power();

        esp_err_t err = esp_now_send(TX_WIFI_CONFIG.peer.peer_addr,
                                     (uint8_t *)&count, sizeof(count));

        if (err != ESP_OK) {
            ESP_LOGW(TAG, "send: %s", esp_err_to_name(err));
        }

        count++;
        vTaskDelay(period);
    }
}
