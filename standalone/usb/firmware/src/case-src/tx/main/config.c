#include "config.h"

#include "sdkconfig.h"

const char *TAG = "csi-tx";

const tx_wifi_config_t TX_WIFI_CONFIG = {
    .channel = 157,
    .storage = WIFI_STORAGE_RAM,
    .mode = WIFI_MODE_STA,
    .mode_if = WIFI_IF_STA,
    .second_channel = WIFI_SECOND_CHAN_NONE,
    .band_mode = WIFI_BAND_MODE_5G_ONLY,
    .protocols = {.ghz_2g = WIFI_PROTOCOL_11N, .ghz_5g = WIFI_PROTOCOL_11N},
    .bandwidths = {.ghz_2g = WIFI_BW20, .ghz_5g = WIFI_BW20},
    .power_save = WIFI_PS_NONE,

    .pmk = (const uint8_t *)"pmk1234567890123",
    .peer =
        {
            .channel = 157,
            .ifidx = WIFI_IF_STA,
            .encrypt = false,
            .peer_addr = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff},
        },
    .rate_config =
        {
            .phymode = WIFI_PHY_MODE_HT20,
            .rate = WIFI_PHY_RATE_MCS0_LGI,
            .ersu = false,
            .dcm = false,
        },

    .room = CONFIG_ROOM_ID,
    .send_hz = 100,
    .initial_qdbm = 8,
};
