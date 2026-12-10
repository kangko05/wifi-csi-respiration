#include "init.h"

#include "esp_event.h"
#include "esp_netif.h"
#include "esp_now.h"
#include "esp_wifi.h"
#include "nvs_flash.h"

static void nvs_init() {
    esp_err_t err = nvs_flash_init();

    if (err == ESP_ERR_NVS_NO_FREE_PAGES ||
        err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ERR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }

    ERR_CHECK(err);
}

static void wifi_init(const rx_wifi_config_t *cfg) {
    ERR_CHECK(esp_netif_init());
    ERR_CHECK(esp_event_loop_create_default());

    wifi_init_config_t init_config = WIFI_INIT_CONFIG_DEFAULT();

    ERR_CHECK(esp_wifi_init(&init_config));
    ERR_CHECK(esp_wifi_set_storage(cfg->storage));
    ERR_CHECK(esp_wifi_set_mode(cfg->mode));
    ERR_CHECK(esp_wifi_start());
    ERR_CHECK(esp_wifi_set_band_mode(cfg->band_mode));

    wifi_protocols_t protocols = cfg->protocols;
    wifi_bandwidths_t bandwidths = cfg->bandwidths;
    uint8_t mac[6] = {0x1A, 0x00, 0x00, 0x00, cfg->room, 0x01};

    ERR_CHECK(esp_wifi_set_protocols(cfg->mode_if, &protocols));
    ERR_CHECK(esp_wifi_set_bandwidths(cfg->mode_if, &bandwidths));
    ERR_CHECK(esp_wifi_set_ps(cfg->power_save));
    ERR_CHECK(esp_wifi_set_mac(cfg->mode_if, mac));
    ERR_CHECK(esp_wifi_set_channel(cfg->channel, cfg->second_channel));
}

static void espnow_init(const rx_wifi_config_t *cfg) {
    ERR_CHECK(esp_now_init());
    ERR_CHECK(esp_now_set_pmk((const uint8_t *)"pmk1234567890123"));

    esp_now_peer_info_t peer = cfg->peer;
    esp_now_rate_config_t rate_config = cfg->rate_config;

    ERR_CHECK(esp_now_add_peer(&peer));
    ERR_CHECK(esp_now_set_peer_rate_config(peer.peer_addr, &rate_config));
}

void init_rx(const rx_wifi_config_t *cfg) {
    nvs_init();
    wifi_init(cfg);
    espnow_init(cfg);
}
