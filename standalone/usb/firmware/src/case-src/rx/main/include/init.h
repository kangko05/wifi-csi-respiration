#pragma once

#include <stdlib.h>

#include "esp_err.h"
#include "esp_log.h"

#include "config.h"

#define ERR_CHECK(call)                                                        \
  do {                                                                         \
    esp_err_t check_err = (call);                                              \
    if (check_err != ESP_OK) {                                                 \
      ESP_LOGE(TAG, "%s failed: %s", #call, esp_err_to_name(check_err));       \
      abort();                                                                 \
    }                                                                          \
  } while (0)

void init_rx(const rx_wifi_config_t *cfg);
