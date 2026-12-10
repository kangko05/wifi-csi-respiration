#include "init.h"

#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "esp_csi_gain_ctrl.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "power_ctrl.h"
#include "relay.h"

#define RX_CSI_MAX_BYTES 256
#define RX_LINE_BYTES 2048
#define RX_QUEUE_LENGTH 32
#define RX_TASK_NAME "csi_proc"
#define RX_TASK_STACK_BYTES 8192
#define RX_TASK_PRIORITY 5

static const wifi_csi_config_t CSI_CONFIG = {
    .enable = true,
    .acquire_csi_legacy = false,
    .acquire_csi_force_lltf = false,
    .acquire_csi_ht20 = true,
    .acquire_csi_ht40 = true,
    .acquire_csi_vht = false,
    .acquire_csi_su = false,
    .acquire_csi_mu = false,
    .acquire_csi_dcm = false,
    .acquire_csi_beamformed = false,
    .acquire_csi_he_stbc_mode = 2,
    .val_scale_cfg = 0,
    .dump_ack_en = false,
    .reserved = false,
};

typedef struct {
    uint32_t seq;
    uint32_t hardware_timestamp_us; /**< rx_ctrl.timestamp, wraps at 2^32 */
    int64_t queued_at_us;           /**< esp_timer time in the callback */
    float compensate_gain;          /**< reported only, never applied */
    int8_t rssi;
    int8_t noise_floor;
    int8_t fft_gain;
    uint8_t agc_gain;
    uint8_t channel;
    uint8_t rx_format;
    uint8_t first_word_invalid;
    uint8_t channel_estimate_valid; /**< rx_ctrl.rx_channel_estimate_info_vld */
    uint16_t sig_len;
    uint16_t len;
    int8_t csi[RX_CSI_MAX_BYTES];
} rx_record_t;

/* Builds the whole line first so one write puts it on the console; any
 * other output can then only land between lines, never inside one. */
static void print_csv_line(const rx_record_t *rec) {
    static char line[RX_LINE_BYTES];
    size_t used = 0;

    used += snprintf(line, sizeof(line),
                     "CSI,%" PRIu32 ",%" PRIu32 ",%d,%d,%d,%u,%u,%u,\"[",
                     rec->seq, rec->hardware_timestamp_us, rec->rssi,
                     rec->noise_floor, rec->fft_gain, rec->agc_gain,
                     rec->channel, rec->len);

    for (uint16_t i = 0; i < rec->len && used < sizeof(line); i++) {
        used += snprintf(line + used, sizeof(line) - used,
                         i == 0 ? "%d" : ",%d", rec->csi[i]);
    }

    if (used < sizeof(line)) {
        snprintf(line + used, sizeof(line) - used, "]\"\n");
    }

    fputs(line, stdout);
}

/* Drains the CSI queue, prints one CSV line per frame and runs the power
 * loop. Runs in its own task so the Wi-Fi callback only copies and returns. */
static void processing_task(void *arg) {
    QueueHandle_t queue = (QueueHandle_t)arg;
    rx_record_t rec;

    for (;;) {
        if (xQueueReceive(queue, &rec, portMAX_DELAY) != pdTRUE) {
            continue;
        }

        print_csv_line(&rec);
        relay_send(rec.seq, rec.hardware_timestamp_us, rec.rssi, rec.agc_gain, rec.fft_gain,
                   rec.channel, rec.first_word_invalid != 0, rec.csi, rec.len);
        power_ctrl_on_frame(rec.csi, rec.len, rec.rssi, rec.agc_gain);
    }
}

/* Wi-Fi task context. The CSI bytes are never compensated; the gain is only
 * reported next to them. */
static void read_gain(const wifi_pkt_rx_ctrl_t *rx_ctrl, rx_record_t *record) {
    const power_ctrl_config_t *cfg = &RX_WIFI_CONFIG.power;
    static uint32_t frames;
    uint8_t agc = 0;
    int8_t fft = 0;

    esp_csi_gain_ctrl_get_rx_gain(rx_ctrl, &agc, &fft);

    if (frames < cfg->baseline_frames) {
        esp_csi_gain_ctrl_record_rx_gain(agc, fft);
    } else if (frames == cfg->baseline_frames) {
        uint8_t agc_baseline = 0;
        int8_t fft_baseline = 0;

        esp_csi_gain_ctrl_get_rx_gain_baseline(&agc_baseline, &fft_baseline);

        if (cfg->lock_gain) {
            esp_csi_gain_ctrl_set_rx_force_gain(agc_baseline, fft_baseline);
        }
    }

    if (frames <= cfg->baseline_frames) {
        frames++;
    }

    float compensate_gain = 1.0f;

    if (esp_csi_gain_ctrl_get_gain_compensation(&compensate_gain, agc, fft) ==
        ESP_OK) {
        record->compensate_gain = compensate_gain;
    }

    record->agc_gain = agc;
    record->fft_gain = fft;
}

/* Wi-Fi task context: copy the frame into the queue and return. */
static void csi_cb(void *context, wifi_csi_info_t *info) {
    QueueHandle_t queue = (QueueHandle_t)context;
    static uint32_t seq;

    const uint8_t tx_mac[6] = {0x1A, 0x00, 0x00, 0x00, RX_WIFI_CONFIG.room,
                               0x00};

    if (queue == NULL || info == NULL || info->buf == NULL) {
        return;
    }

    if (memcmp(info->mac, tx_mac, sizeof(tx_mac)) != 0) {
        return;
    }

    const wifi_pkt_rx_ctrl_t *rx_ctrl = &info->rx_ctrl;
    uint16_t len = info->len;

    if (len > RX_CSI_MAX_BYTES) {
        len = RX_CSI_MAX_BYTES;
    }

    rx_record_t record = {
        .seq = seq++,
        .hardware_timestamp_us = rx_ctrl->timestamp,
        .queued_at_us = esp_timer_get_time(),
        .compensate_gain = 1.0f,
        .rssi = rx_ctrl->rssi,
        .noise_floor = rx_ctrl->noise_floor,
        .channel = rx_ctrl->channel,
        .rx_format = 0,
        .first_word_invalid = info->first_word_invalid,
        .channel_estimate_valid = 0,
        .sig_len = rx_ctrl->sig_len,
        .len = len,
    };

    read_gain(rx_ctrl, &record);
    memcpy(record.csi, info->buf, len);

    /* Never block the Wi-Fi task; a full queue drops this frame. */
    xQueueSend(queue, &record, 0);
}

void app_main(void) {
    init_rx(&RX_WIFI_CONFIG);
    power_ctrl_init(&RX_WIFI_CONFIG);
    relay_init(&RX_WIFI_CONFIG);

    QueueHandle_t queue = xQueueCreate(RX_QUEUE_LENGTH, sizeof(rx_record_t));

    if (queue == NULL) {
        ESP_LOGE(TAG, "xQueueCreate failed");
        abort();
    }

    BaseType_t created =
        xTaskCreate(processing_task, RX_TASK_NAME, RX_TASK_STACK_BYTES, queue,
                    RX_TASK_PRIORITY, NULL);

    if (created != pdPASS) {
        ESP_LOGE(TAG, "xTaskCreate failed");
        abort();
    }

    wifi_csi_config_t csi_config = CSI_CONFIG;

    ERR_CHECK(esp_wifi_set_promiscuous(true));
    ERR_CHECK(esp_wifi_set_csi_config(&csi_config));
    ERR_CHECK(esp_wifi_set_csi_rx_cb(csi_cb, queue));
    ERR_CHECK(esp_wifi_set_csi(true));
}
