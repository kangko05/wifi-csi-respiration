idf_component_register(SRCS "tx.c" "init.c" "config.c"
                    INCLUDE_DIRS "include"
                    PRIV_REQUIRES esp_wifi nvs_flash esp_netif esp_event power_wire)
