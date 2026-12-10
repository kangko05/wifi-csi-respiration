/* Receiver-driven TX power loop.
 *
 * The controlled quantity is the AGC index, not the IQ peak: raw peak stays
 * flat across TX power because the AGC compensates, while gain lock only
 * works with the AGC in its lockable band. Raising the AGC means lowering
 * TX power.
 *
 * Control runs on the power the TX reports as applied, not the requested
 * one, because 5 GHz hardware clamps (84 requested -> 72 applied) and the
 * loop would otherwise believe it raised power when it did not. */

#include "power_ctrl.h"
#include "init.h"

#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_log.h"
#include "esp_now.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "power_wire.h"

typedef enum {
    POWER_SEEKING,
    POWER_SETTLING,
    POWER_CONVERGED,
    POWER_STUCK,
} power_state_t;

static const char *const STATE_NAMES[] = {
    [POWER_SEEKING] = "SEEKING",
    [POWER_SETTLING] = "SETTLING",
    [POWER_CONVERGED] = "CONVERGED",
    [POWER_STUCK] = "AGC_REGULATING",
};

typedef struct {
    uint32_t frames;
    int peak;
    int32_t rssi_sum;
    uint32_t agc_sum;
} window_t;

typedef struct {
    power_state_t state;
    uint32_t windows;
    uint8_t settle_left;
    uint16_t hold_left;
    uint8_t stable_windows;
    float last_power_db;
    float last_agc;
    uint8_t seq;
} controller_t;

static const rx_wifi_config_t *s_cfg;
static window_t s_window;
static controller_t s_ctl;

/* Written by the ESP-NOW receive callback in the Wi-Fi task. */
static volatile int8_t s_cur_qdbm;
static volatile int8_t s_applied_qdbm = -1;
static volatile bool s_at_max;
static volatile bool s_ack_pending;
static volatile int8_t s_ack_req;
static volatile int8_t s_ack_applied;
static volatile uint8_t s_ack_seq;

static void on_ack(const esp_now_recv_info_t *info, const uint8_t *data,
                   int len) {
    const uint8_t tx_mac[6] = {0x1A, 0x00, 0x00, 0x00, s_cfg->room, 0x00};

    if (info == NULL || data == NULL || len != sizeof(power_wire_ack_t)) {
        return;
    }

    if (data[0] != POWER_WIRE_MAGIC || data[1] != POWER_WIRE_ACK) {
        return;
    }

    if (memcmp(info->src_addr, tx_mac, sizeof(tx_mac)) != 0) {
        return;
    }

    power_wire_ack_t ack;
    memcpy(&ack, data, sizeof(ack));

    s_applied_qdbm = ack.applied_qdbm;
    s_cur_qdbm = ack.applied_qdbm;

    if (ack.req_qdbm > ack.applied_qdbm) {
        s_at_max = true;
    }

    s_ack_req = ack.req_qdbm;
    s_ack_applied = ack.applied_qdbm;
    s_ack_seq = ack.seq;
    s_ack_pending = true;
}

static void request_power(int8_t qdbm) {
    const power_ctrl_config_t *cfg = &s_cfg->power;

    s_cur_qdbm = qdbm;
    s_ctl.settle_left = cfg->settle_windows;
    s_ctl.state = POWER_SETTLING;
    s_ctl.seq++;

    power_wire_command_t cmd = {
        .magic = POWER_WIRE_MAGIC,
        .kind = POWER_WIRE_COMMAND,
        .qdbm = qdbm,
        .seq = s_ctl.seq,
        .tail = POWER_WIRE_COMMAND_TAIL,
    };

    /* Broadcast ESP-NOW has no delivery ack; repeats cover a lost frame. */
    for (uint8_t i = 0; i < cfg->command_repeats; i++) {
        esp_err_t err = esp_now_send(s_cfg->peer.peer_addr,
                                     (const uint8_t *)&cmd, sizeof(cmd));

        if (err != ESP_OK) {
            ESP_LOGW(TAG, "power command send: %s", esp_err_to_name(err));
        }

        vTaskDelay(pdMS_TO_TICKS(cfg->command_gap_ms));
    }
}

static void print_window(int peak, float rssi_mean, float agc_mean,
                         uint32_t frames) {
    printf("PWRCTL,%s,%d,%d,%d,%ld,%ld,%lu\n", STATE_NAMES[s_ctl.state],
           s_cur_qdbm, s_applied_qdbm, peak, lroundf(rssi_mean * 10.0f),
           lroundf(agc_mean * 10.0f), (unsigned long)frames);

    if (!s_ack_pending) {
        return;
    }

    s_ack_pending = false;
    printf("TX_POWER,%d,%d,%u\n", s_ack_req, s_ack_applied, s_ack_seq);
}

/* True when the loop should stop for this window. */
static bool check_stuck(float agc_mean) {
    const power_ctrl_config_t *cfg = &s_cfg->power;
    float power_db = s_cur_qdbm / 4.0f;

    if (s_ctl.windows > 1) {
        float dp = power_db - s_ctl.last_power_db;
        float da = agc_mean - s_ctl.last_agc;

        if (fabsf(dp) >= cfg->stuck_power_db && fabsf(da) < cfg->stuck_agc) {
            s_ctl.state = POWER_STUCK;
            ESP_LOGW(TAG,
                     "AGC does not follow power (dP=%.1fdB dAGC=%.1f), "
                     "holding at %d qdBm",
                     dp, da, s_cur_qdbm);
            return true;
        }
    }

    s_ctl.last_power_db = power_db;
    s_ctl.last_agc = agc_mean;
    return false;
}

static void track_band(float agc_mean, float rssi_mean, int peak) {
    const power_ctrl_config_t *cfg = &s_cfg->power;

    if (agc_mean < cfg->agc_low || agc_mean > cfg->agc_high) {
        s_ctl.stable_windows = 0;
        return;
    }

    if (s_ctl.stable_windows < 2) {
        s_ctl.stable_windows++;
    }

    if (s_ctl.stable_windows < 2) {
        return;
    }

    if (s_ctl.state != POWER_CONVERGED) {
        ESP_LOGI(TAG, "converged: %d qdBm, agc %.1f, rssi %.1f, peak %d",
                 s_cur_qdbm, agc_mean, rssi_mean, peak);
    }

    s_ctl.state = POWER_CONVERGED;
    s_ctl.hold_left = cfg->recheck_windows;
}

static void hold(void) {
    s_ctl.state = POWER_CONVERGED;
    s_ctl.hold_left = s_cfg->power.recheck_windows;
}

static void step_power(float agc_mean) {
    const power_ctrl_config_t *cfg = &s_cfg->power;
    int8_t cur = s_cur_qdbm;
    int8_t applied = s_applied_qdbm;

    float err = cfg->target_agc - agc_mean;
    int step = (int)lroundf(-err * cfg->db_per_agc * 4.0f * cfg->damping);

    if (step == 0) {
        step = err > 0 ? -1 : 1;
    }

    int q = cur + step;

    if (q < cfg->min_qdbm) {
        q = cfg->min_qdbm;
    }

    if (q > cfg->max_qdbm) {
        q = cfg->max_qdbm;
    }

    if (s_at_max && applied > 0 && q > applied) {
        q = applied;
    }

    if (q != cur) {
        request_power((int8_t)q);
        return;
    }

    if (agc_mean < cfg->agc_low && q <= cfg->min_qdbm) {
        ESP_LOGW(TAG,
                 "at min power %d qdBm but AGC only %.1f (need >=%.0f, %.1f dB "
                 "short), gain lock impossible",
                 q, agc_mean, cfg->agc_low,
                 (cfg->agc_low - agc_mean) * cfg->db_per_agc);
        hold();
    } else if (agc_mean > cfg->agc_high && (q >= cfg->max_qdbm || s_at_max)) {
        ESP_LOGW(TAG, "at max power %d qdBm but AGC still %.1f (signal too weak)",
                 q, agc_mean);
        hold();
    }
}

static void on_window(int peak, float rssi_mean, float agc_mean) {
    s_ctl.windows++;

    switch (s_ctl.state) {
    case POWER_SETTLING:
        s_ctl.settle_left--;

        if (s_ctl.settle_left == 0) {
            s_ctl.state = POWER_SEEKING;
        }
        return;

    case POWER_STUCK:
        return;

    case POWER_SEEKING:
    case POWER_CONVERGED:
        break;
    }

    if (check_stuck(agc_mean)) {
        return;
    }

    track_band(agc_mean, rssi_mean, peak);

    if (s_ctl.state == POWER_CONVERGED) {
        s_ctl.hold_left--;

        if (s_ctl.hold_left == 0) {
            s_ctl.state = POWER_SEEKING;
        }
        return;
    }

    step_power(agc_mean);
}

void power_ctrl_init(const rx_wifi_config_t *cfg) {
    s_cfg = cfg;
    s_cur_qdbm = cfg->power.initial_qdbm;

    ERR_CHECK(esp_now_register_recv_cb(on_ack));

    printf("PWRCTL_HDR,state,req_qdbm,applied_qdbm,peak,rssi_x10,agc_x10,"
           "frames\n");
}

void power_ctrl_on_frame(const int8_t *csi, uint16_t len, int8_t rssi,
                         uint8_t agc_gain) {
    /* Peak is taken on raw bytes: ADC fill is the question, not the
     * gain-compensated amplitude. */
    for (uint16_t i = 0; i < len; i++) {
        int magnitude = abs(csi[i]);

        if (magnitude > s_window.peak) {
            s_window.peak = magnitude;
        }
    }

    s_window.rssi_sum += rssi;
    s_window.agc_sum += agc_gain;
    s_window.frames++;

    if (s_window.frames < s_cfg->power.window_frames) {
        return;
    }

    window_t done = s_window;
    memset(&s_window, 0, sizeof(s_window));

    float rssi_mean = (float)done.rssi_sum / (float)done.frames;
    float agc_mean = (float)done.agc_sum / (float)done.frames;

    print_window(done.peak, rssi_mean, agc_mean, done.frames);
    on_window(done.peak, rssi_mean, agc_mean);
}

int8_t power_ctrl_applied_qdbm(void) {
    return s_applied_qdbm;
}
