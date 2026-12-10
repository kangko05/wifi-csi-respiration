idf_component_register(SRCS "rx.c" "init.c" "config.c" "power_ctrl.c" "ari2_packet.c" "relay.c"
                    INCLUDE_DIRS "include"
                    PRIV_REQUIRES esp_wifi esp_timer nvs_flash esp_netif esp_event power_wire)
