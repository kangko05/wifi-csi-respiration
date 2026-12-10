#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_now.h"
#include "esp_wifi_types_generic.h"

typedef struct {
  uint16_t baseline_frames; /**< gain samples recorded before the baseline */
  bool lock_gain;           /**< force the baseline gain once it is known */

  uint16_t window_frames;
  float target_agc;
  float agc_low;
  float agc_high;
  float db_per_agc;
  float damping;
  int8_t min_qdbm;
  int8_t max_qdbm;
  int8_t initial_qdbm; /**< what the TX boots at */
  uint8_t settle_windows;
  uint16_t recheck_windows;
  float stuck_power_db;
  float stuck_agc;
  uint8_t command_repeats;
  uint8_t command_gap_ms;
} power_ctrl_config_t;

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

  power_ctrl_config_t power;
} rx_wifi_config_t;

extern const rx_wifi_config_t RX_WIFI_CONFIG;
extern const char *TAG;
