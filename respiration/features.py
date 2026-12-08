"""창 하나에서 주기 후보(스펙트럼 봉우리)마다 "이것이 호흡인가"를 가르는 데 쓸 값을 잰다. 판정은 하지 않는다.

    f = features.extract(window, result)      # result = pipeline.run(window)
    f.quality    # 창 전체의 값 (QUALITY 순서)
    f.cands      # (후보 수, len(CAND)) 후보마다의 값 (CAND 순서). 후보는 result.peaks와 같은 순서

파이프는 둘이다. 같은 창을 서로 다른 처리로 본다.
    진폭  pipeline.run이 만든 result.filtered (|CSI|, 2 Hz 저역, 느린 흐름 제거)
    위상  패킷마다의 공통 위상과 기울기를 뺀 뒤, 가장 센 칸에 대한 각 칸의 위상 (phase_signal)

후보 하나(주기 P, 주파수 f)에 대해 재는 값. 단위가 없거나 초다.
    rate      호흡수(회/분)
    so        솟음: 진폭 스펙트럼에서 f의 세기 ÷ 주변 주파수 세기의 중앙값 (세기끼리의 비)
    c_end     창 끝 10초가 1~3주기 앞 구간들의 평균과 겹치는 정도(상관, -1~1)
    c_max     같은 값을 5초씩 앞으로 옮겨 가며 잰 것 중 최댓값
    tail      창 끝 크기 비: 후보 파형의 마지막 5초 RMS ÷ 같은 창 앞쪽 5초 조각들의 RMS 중앙값. 숨이 멈추면 5~10초 안에
              떨어진다(겹침 비 c_end ÷ c_max는 15~20초 걸렸다)
    duty      창 안에서 주기가 이어지는 비율: 위 구간들 가운데 c_max의 절반 이상인 구간의 비율
    run_s     주기가 창 끝에서부터 끊기지 않고 이어진 길이(초): 끝에서 거슬러 가며 c_max의 절반 이상인 동안
    cv        숨 간격의 표준편차 ÷ 평균
    count     센 숨 수 ÷ (창 길이 ÷ P)
    amp_cv    숨 깊이(봉우리-골)의 표준편차 ÷ 평균
    rise      들숨 비율: 골에서 봉우리까지 걸린 시간 ÷ 한 주기. 부호를 모르므로 0.5에서 벗어난 크기
    rise_sd   숨마다 잰 들숨 비율의 표준편차
    coh       칸 정렬: f에서 칸들의 위상이 같거나 정반대로 모인 정도(0~1). |Σ F²| ÷ Σ|F|²
    share     f(±1칸)에 자기 봉우리가 있는 칸의 비율
    h2        배음: 2f의 세기 ÷ f의 세기
    sub       f/2의 세기 ÷ f의 세기 (크면 이 후보가 더 느린 주기의 배음이다)
    depth     움직인 폭: f 주변 대역의 진폭 흔들림 ÷ 평균 진폭 (칸 중앙값)
    ph_so     위상 파이프의 같은 자리(±1칸) 솟음. 그 자리에 봉우리가 없으면 0
    ph_coh    위상 파이프의 칸 정렬
    ph_c_end, ph_duty   위상 파이프에서 잰 c_end, duty

창 전체의 값.
    disturb   끝 10초의 1초 블록 흔들림 최댓값 ÷ 창 중앙값 (고치기 전 판정기가 쓰던 값)
    move      움직인 시간 비율: 1초 블록 흔들림이 창 중앙값의 2배를 넘는 블록의 비율
    top_so    진폭 스펙트럼에서 가장 솟은 봉우리의 솟음
    ph_top_so 위상 스펙트럼에서 가장 솟은 봉우리의 솟음
    hampel    튀는 값으로 바뀐 표본 비율
"""

import dataclasses

import numpy as np
from scipy import signal

import pipeline
import waveform
from judge import disturbance, segment_corr

CAND = ("rate", "so", "c_end", "c_max", "tail", "duty", "run_s", "cv", "count", "amp_cv", "rise", "rise_sd",
        "coh", "share", "h2", "sub", "depth", "ph_so", "ph_coh", "ph_c_end", "ph_duty")
QUALITY = ("disturb", "move", "top_so", "ph_top_so", "hampel")

SEG_S, HOP_S, LAGS, SPREAD = 10.0, 5.0, 3, 0.15


@dataclasses.dataclass
class Features:
    quality: np.ndarray
    cands: np.ndarray


def phase_signal(window, bins, config, span_s):
    """위상 파이프: 패킷마다의 공통 위상과 기울기를 빼고, 가장 센 칸에 대한 각 칸의 위상을 진폭과 같은 순서로 처리한 (T, 칸-1).

    보드의 위상은 패킷마다 통째로 돌고(주파수 어긋남) 칸 번호에 비례해 기운다(표본 시각 어긋남). 둘 다 사람과 무관하다.
    칸 번호에 대한 직선을 패킷마다 맞춰 빼면 남는 것은 경로가 바뀌어 생기는 칸 사이의 위상 차다.
    """
    h = window.csi[:, bins].astype(np.complex128)
    weight = np.abs(h).mean(axis=0)
    line = np.stack([np.ones(len(bins)), bins - bins.mean()], axis=1)
    coef = np.linalg.lstsq(line * weight[:, None], (np.unwrap(np.angle(h), axis=1) * weight).T, rcond=None)[0]
    h = h * np.exp(-1j * (line @ coef).T)
    ref = int(np.argmax(weight))
    ratio = np.delete(h * np.conj(h[:, [ref]]), ref, axis=1)
    still = ratio.mean(axis=0, keepdims=True)
    phi = np.angle(ratio * np.conj(still / (np.abs(still) + 1e-12)))  # 칸마다의 고정 위상을 빼서 ±π 접힘을 피한다
    c = config
    t_s = (window.t_us - window.t_us[0]) / 1e6
    _, x = pipeline.to_grid(t_s, phi, c.grid_hz, span_s)
    x = pipeline.smooth(x, int(c.sg_s * c.grid_hz) // 2 * 2 + 1, c.sg_order)
    x, fs = pipeline.lowpass(x, c.grid_hz, c.lowpass_hz, c.lowpass_order, c.out_hz)
    return pipeline.detrend(x, fs, c.trend_hz)


def _zscore(x):
    sd = x.std(axis=0)
    return np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0)


class Spectrum:
    """칸마다 z-score, Hann 뒤 복소 스펙트럼. pipeline.spectrum과 같은 세기를 낸다."""

    def __init__(self, x, fs, config):
        self.z = _zscore(x)
        self.F = np.fft.rfft(self.z * np.hanning(len(x))[:, None], axis=0)
        self.P = np.abs(self.F) ** 2
        self.power = self.P.mean(axis=1)
        self.freq = np.fft.rfftfreq(len(x), 1.0 / fs)
        self.so = pipeline.stand_out(self.power, config.floor_bins, config.floor_skip)
        self.is_peak = np.zeros(len(self.power), dtype=bool)
        self.is_peak[1:-1] = (self.power[1:-1] >= self.power[:-2]) & (self.power[1:-1] > self.power[2:])
        self.bin_peak = np.zeros(self.P.shape, dtype=bool)
        self.bin_peak[1:-1] = (self.P[1:-1] >= self.P[:-2]) & (self.P[1:-1] > self.P[2:])

    def index(self, f):
        return int(np.clip(round(f / self.freq[1]), 1, len(self.freq) - 2))

    def coh(self, i):
        den = self.P[i].sum()
        return float(np.abs((self.F[i] ** 2).sum()) / den) if den > 0 else 0.0

    def share(self, i):
        return float(self.bin_peak[i - 1 : i + 2].any(axis=0).mean())

    def near(self, i):
        """i±1칸 안에서 가장 센 칸이 봉우리면 그 칸, 아니면 None."""
        j = i - 1 + int(np.argmax(self.power[i - 1 : i + 2]))
        return j if self.is_peak[j] else None


def periodicity(x, fs, period_s):
    """주기 주변 대역만 남긴 신호 x(T, 칸)에서 (c_end, c_max, duty, run_s). 앞 구간이 셋이 안 되면 전부 nan."""
    z = _zscore(x)
    p, n, hop = int(round(period_s * fs)), int(round(SEG_S * fs)), int(round(HOP_S * fs))
    before = [segment_corr(z, end, n, p, LAGS) for end in range(len(z) - hop, n + LAGS * p - 1, -hop)]
    near = range(int(np.floor(p * (1 - SPREAD))), int(np.ceil(p * (1 + SPREAD))) + 1)
    ends = [c for q in near if q > 0 and np.isfinite(c := segment_corr(z, len(z), n, q, LAGS))]
    if len(before) < 3 or not ends:
        return np.nan, np.nan, np.nan, np.nan
    c_end, c_max = max(ends), float(np.nanmax(before))
    seq = np.array([c_end, *before])  # 창 끝에서부터 거슬러 가는 순서
    on = seq >= 0.5 * max(c_max, c_end) if max(c_max, c_end) > 0 else np.zeros(len(seq), dtype=bool)
    run = len(on) if on.all() else int(np.argmin(on))
    return c_end, c_max, float(on.mean()), run * HOP_S


def breaths(wave, fs, period_s):
    """파형 하나에서 (cv, count, amp_cv, rise, rise_sd). 숨이 넷이 안 되면 전부 nan.

    봉우리와 골의 자리는 기본 주기만 남긴 파형에서 찾고, 들숨 비율과 깊이는 배음을 살린 파형(4f까지)에서 잰다.
    """
    f = 1.0 / period_s
    base = signal.sosfiltfilt(signal.butter(2, [0.6 * f, min(1.6 * f, 0.45 * fs)], btype="bandpass", fs=fs, output="sos"), wave)
    shape = signal.sosfiltfilt(signal.butter(2, [0.6 * f, min(4.5 * f, 0.45 * fs)], btype="bandpass", fs=fs, output="sos"), wave)
    tops, _ = signal.find_peaks(base, distance=max(1, int(0.6 * period_s * fs)))
    if len(tops) < 4:
        return (np.nan,) * 5
    gaps = np.diff(tops) / fs
    half = max(1, int(0.25 * period_s * fs))
    rises, depths = [], []
    for a, b in zip(tops[:-1], tops[1:]):
        lo = a + int(np.argmin(shape[a:b]))  # 두 봉우리 사이의 골
        hi_a = max(0, a - half) + int(np.argmax(shape[max(0, a - half) : a + half + 1]))
        hi_b = max(0, b - half) + int(np.argmax(shape[max(0, b - half) : b + half + 1]))
        if hi_b > hi_a:
            rises.append((hi_b - lo) / (hi_b - hi_a))
            depths.append(0.5 * (shape[hi_a] + shape[hi_b]) - shape[lo])
    if len(rises) < 3:
        return float(gaps.std() / gaps.mean()), float(len(gaps) * period_s / (len(wave) / fs)), np.nan, np.nan, np.nan
    rises, depths = np.array(rises), np.array(depths)
    amp_cv = float(depths.std() / depths.mean()) if depths.mean() > 0 else np.nan
    return (float(gaps.std() / gaps.mean()), float(len(gaps) * period_s / (len(wave) / fs)), amp_cv,
            float(abs(rises.mean() - 0.5)), float(rises.std()))


END_S = 5.0


def end_ratio(wave, fs):
    """파형의 마지막 END_S초 RMS ÷ 그 앞 END_S초 조각들의 RMS 중앙값. 다른 녹화의 수준을 쓰지 않는다."""
    n = int(round(END_S * fs))
    k = len(wave) // n
    rms = np.sqrt((wave[len(wave) - k * n:].reshape(k, n) ** 2).mean(axis=1))
    base = np.median(rms[:-1])
    return float(rms[-1] / base) if base > 0 else np.nan


def extract(window, result, config=pipeline.PipelineConfig()):
    if result.skipped:
        return Features(np.full(len(QUALITY), np.nan), np.empty((0, len(CAND))))
    x = result.filtered
    fs = 1.0 / float(result.t_s[1] - result.t_s[0])
    amp = Spectrum(x, fs, config)
    ph_x = phase_signal(window, result.bins, config, result.state.span_s)
    ph = Spectrum(ph_x, fs, config)
    level = np.abs(window.csi[:, result.bins]).mean(axis=0)

    z = amp.z
    step = int(round(fs))
    n = len(z) // step
    rms = np.sqrt((z[len(z) - n * step :].reshape(n, step, -1) ** 2).mean(axis=(1, 2)))
    inside = (ph.freq >= 1.0 / config.period_s[1]) & (ph.freq <= 1.0 / config.period_s[0]) & ph.is_peak & np.isfinite(ph.so)
    quality = np.array([
        disturbance(x, fs),
        float((rms > 2.0 * np.median(rms)).mean()),
        result.peaks[0].stand_out if result.peaks else np.nan,
        float(ph.so[inside].max()) if inside.any() else np.nan,
        result.hampel_fraction,
    ])

    rows = []
    for k in result.peaks:
        f = 1.0 / k.period_s
        i = amp.index(f)
        band = pipeline.band_limit(x, fs, k.period_s)
        c_end, c_max, duty, run_s = periodicity(band, fs, k.period_s)
        # 파형: 칸마다 f에서의 위상에 맞춰 부호와 무게를 준 합. 한 방향으로 정렬된 칸들이 더해진다
        axis = 0.5 * np.angle((amp.F[i] ** 2).sum())
        w = (amp.F[i] * np.exp(-1j * axis)).real
        wave = z @ (w / (np.linalg.norm(w) + 1e-12))
        cv, count, amp_cv, rise, rise_sd = breaths(wave, fs, k.period_s)
        i2, ih = min(2 * i, len(amp.power) - 2), i // 2
        h2 = float(amp.power[i2 - 1 : i2 + 2].max() / amp.power[i])
        sub = float(amp.power[max(1, ih - 1) : ih + 2].max() / amp.power[i]) if ih >= 3 else np.nan  # 3회/분 아래는 안 본다
        depth = float(np.median(band.std(axis=0) / np.where(level > 0, level, np.nan)))
        j = ph.near(ph.index(f))
        if j is None:
            ph_so, ph_coh, ph_c_end, ph_duty = 0.0, 0.0, np.nan, np.nan
        else:
            ph_c_end, _, ph_duty, _ = periodicity(pipeline.band_limit(ph_x, fs, k.period_s), fs, k.period_s)
            ph_so, ph_coh = float(ph.so[j]) if np.isfinite(ph.so[j]) else 0.0, ph.coh(j)
        tail = end_ratio(pipeline.band_limit(wave, fs, k.period_s), fs)
        rows.append([60.0 * f, k.stand_out, c_end, c_max, tail, duty, run_s, cv, count, amp_cv, rise, rise_sd,
                     amp.coh(i), amp.share(i), h2, sub, depth, ph_so, ph_coh, ph_c_end, ph_duty])
    return Features(quality, np.array(rows, dtype=np.float64).reshape(-1, len(CAND)))


def meeting(window):
    """회의실 실시간·재생 공통 입력. quality, 기존 후보 21열 + 파형 9열, 건너뜀."""
    if window is None:
        return np.full(len(QUALITY), np.nan), np.empty((0, len(CAND) + len(waveform.COLUMNS))), True
    result = pipeline.run(window)
    f = extract(window, result)
    extra = waveform.measure(window, f.cands[:, 0])
    return f.quality, np.column_stack((f.cands, extra)), bool(result.skipped)
