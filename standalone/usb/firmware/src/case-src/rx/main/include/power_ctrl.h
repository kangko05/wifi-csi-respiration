#pragma once

#include <stdint.h>

#include "config.h"

void power_ctrl_init(const rx_wifi_config_t *cfg);

/* Call from a normal task for every CSI frame; it may send ESP-NOW and delay. */
void power_ctrl_on_frame(const int8_t *csi, uint16_t len, int8_t rssi,
                         uint8_t agc_gain);

/* TX power the transmitter last acknowledged, quarter dBm; -1 before the first ack. */
int8_t power_ctrl_applied_qdbm(void);
