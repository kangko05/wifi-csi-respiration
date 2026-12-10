#include "config.h"
#include "sdkconfig.h"

const char *TAG = "csi-rx";

const rx_wifi_config_t RX_WIFI_CONFIG = {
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

    .power =
        {
            .baseline_frames = 100,
            .lock_gain = false,

            .window_frames = 100,
            .target_agc = 40.0f,
            .agc_low = 30.0f,
            .agc_high = 55.0f,
            .db_per_agc = 1.10f,
            .damping = 0.6f,
            .min_qdbm = 8,
            .max_qdbm = 72,
            .initial_qdbm = 8,
            .settle_windows = 2,
            .recheck_windows = 60,
            .stuck_power_db = 2.0f,
            .stuck_agc = 1.0f,
            .command_repeats = 3,
            .command_gap_ms = 2,
        },
};
