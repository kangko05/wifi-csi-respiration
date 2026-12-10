#pragma once

#include "config.h"

/* Forwards every received CSI frame to the main unit (csi-main, ARI2 relay
 * mode) as one ARI2 packet per ESP-NOW broadcast, the caselink relay=2 path.
 * ESP-NOW and the broadcast peer must already be set up (init_rx). */
void relay_init(const rx_wifi_config_t *cfg);

void relay_send(uint32_t seq, uint32_t timestamp_us, int8_t rssi, uint8_t agc_gain, int8_t fft_gain,
                uint8_t channel, bool first_word_invalid, const int8_t *csi, uint16_t csi_bytes);
