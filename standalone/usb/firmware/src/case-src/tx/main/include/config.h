#pragma once

#include <stdint.h>

#include "esp_now.h"
#include "esp_wifi_types_generic.h"

typedef struct {
  uint8_t channel;
  wifi_storage_t storage;
  wifi_mode_t mode;
  wifi_interface_t mode_if;
  wifi_second_chan_t second_channel;
  wifi_band_mode_t band_mode;
  wifi_protocols_t protocols;
  wifi_bandwidths_t bandwidths;
  wifi_ps_type_t power_save;

  const uint8_t *pmk;
  esp_now_peer_info_t peer;
  esp_now_rate_config_t rate_config;

  uint8_t room;
  uint8_t send_hz;
  int8_t initial_qdbm; /**< max TX power at boot, quarter dBm */
} tx_wifi_config_t;

extern const tx_wifi_config_t TX_WIFI_CONFIG;
extern const char *TAG;
