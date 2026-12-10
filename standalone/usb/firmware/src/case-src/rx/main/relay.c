#include "relay.h"

#include <string.h>

#include "ari2_packet.h"
#include "esp_log.h"
#include "esp_now.h"
#include "esp_random.h"
#include "power_ctrl.h"

/* ARI2 identity of this receiver's stream: room = ROOM_ID, node 1 = case link
 * (the PC judges room 1 node 1; node 2 is the main unit's own capture). */
#define RELAY_ARI2_NODE 1
#define RELAY_ARI2_FLAGS 0

static const rx_wifi_config_t *s_cfg;
static uint32_t s_boot_id;
static uint32_t s_sent;
static uint32_t s_failed;
static uint32_t s_unmapped;

void relay_init(const rx_wifi_config_t *cfg) {
    s_cfg = cfg;
    s_boot_id = esp_random();

    ESP_LOGI(TAG, "ari2 relay: room %u node %u over ESP-NOW broadcast, boot id %08lx", cfg->room,
             RELAY_ARI2_NODE, (unsigned long)s_boot_id);
}

/* esp_now_send copies the payload. A failed send is not retried: the PC sees
 * the gap in packet_seq. Broadcast, not unicast: a unicast frame waits for the
 * main unit's ACK and its retries would fill the ESP-NOW queue at 100 Hz. */
void relay_send(uint32_t seq, uint32_t timestamp_us, int8_t rssi, uint8_t agc_gain, int8_t fft_gain,
                uint8_t channel, bool first_word_invalid, const int8_t *csi, uint16_t csi_bytes) {
    static uint8_t packet[ARI2_HT20_PACKET_BYTES];
    int8_t iq[ARI2_HT20_IQ_BYTES];

    if (!ari2_map_ht20(csi, csi_bytes, first_word_invalid, ARI2_SOURCE_ASCENDING, iq)) {
        s_unmapped++;
        return;
    }

    ari2_header_t header = {
        .room = s_cfg->room,
        .node = RELAY_ARI2_NODE,
        .channel = channel,
        .flags = RELAY_ARI2_FLAGS,
        .boot_id = s_boot_id,
        .packet_seq = seq,
        .sample_seq = seq,
        .timestamp_us = timestamp_us,
        .rssi = rssi,
        .agc_gain = agc_gain,
        .fft_gain = fft_gain,
        .tx_power_quarter_dbm = power_ctrl_applied_qdbm(),
    };
    ari2_pack_ht20(&header, iq, packet);

    if (esp_now_send(s_cfg->peer.peer_addr, packet, sizeof(packet)) == ESP_OK) {
        s_sent++;
    } else {
        s_failed++;
    }
}
