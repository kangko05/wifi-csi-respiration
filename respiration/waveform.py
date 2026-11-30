"""주기 후보의 진폭(A), CIR(C), 위상(P) 파형을 현재 창 안에서 비교한다.

각 경로에서 rep는 한 주기 및 반 주기 지연의 내적 차이를 전체 창의 에너지로
나눈 값 중 상위 다섯 성분 평균이다. frac은 이 값이 0.3을 넘는 성분 수를
전체 성분 수로 나눈 값이다. end는 선택한 성분에서 마지막 두 주기와 직전
두 주기의 상관을 평균한다. 긴 주기는 각 비교 구간을 창의 1/3으로 제한한다.
"""

import numpy as np
from scipy.signal import savgol_filter

import pipeline

COLUMNS = tuple(f"{path}_{stat}" for path in ("A", "C", "P") for stat in ("rep", "frac", "end"))
GRID_HZ = 100
WAVE_HZ = 50


def _compare(z, energy, lag):
    full = np.einsum("ij,ij->j", z[lag:], z[:-lag])
    half = lag // 2
    partial = np.einsum("ij,ij->j", z[half:], z[:-half])
    repeat = (full - partial) / (energy + 1e-12)
    best = np.argsort(repeat)[-5:]
    width = min(2 * lag, len(z) // 3)
    last = z[-width:, best]
    prior = z[-2 * width:-width, best]
    last -= last.mean(axis=0)
    prior -= prior.mean(axis=0)
    corr = (last * prior).sum(axis=0) / (
        np.sqrt((last * last).sum(axis=0) * (prior * prior).sum(axis=0)) + 1e-12
    )
    return repeat[best].mean(), (repeat > 0.3).mean(), corr.mean()


def _ht20_taps(aligned, carriers):
    """ARI2 HT20의 k=-28..28을 64점 OFDM 격자에 두고 경로 지연 탭을 구한다."""
    spectrum = np.zeros((len(aligned), 64), dtype=aligned.dtype)
    spectrum[:, carriers % 64] = aligned
    return np.fft.ifft(spectrum, axis=1)[:, [0, 1, 2, 3, 4, -1, -2, -3]]


def measure(window, rates):
    """Window와 후보 주기율(회/분) → (후보 수, 9). 측정할 수 없는 값은 NaN."""
    rates = np.asarray(rates, dtype=float)
    values = np.full((len(rates), len(COLUMNS)), np.nan)
    if not len(rates) or len(window.t_us) < 2:
        return values
    t = (window.t_us - window.t_us[0]) / 1e6
    dt = np.diff(t)
    if np.any(dt <= 0) or dt.max() > 2 or t[-1] < 1.01:
        return values
    levels = np.abs(window.csi).mean(axis=0)
    if not len(levels) or not np.isfinite(levels).all():
        return values
    active = np.flatnonzero(levels > 0.05 * levels.max())
    if len(levels) == 57:
        active = active[active != 28]  # ARI2 HT20의 DC 칸에는 채널 추정값이 없다.
    h = window.csi[:, active]
    if h.shape[1] < 2:
        return values

    amplitude = np.abs(h)
    level = amplitude.mean(axis=1, keepdims=True)
    if np.any(level == 0):
        return values
    amplitude = amplitude / level
    paths = [(0, amplitude)]
    if len(levels) == 57:
        # 펌웨어 ari2_map_ht20은 송신 순서를 k=-28..28로 맞춘다.
        # 다른 칸 수의 기록에는 OFDM 격자 순서를 알려 주는 정보가 없다.
        carriers = active - 28
        k = carriers - carriers.mean()
        phase = np.unwrap(np.angle(h), axis=1)
        slope = np.einsum("ij,j->i", phase, k) / np.dot(k, k)
        line = phase.mean(axis=1, keepdims=True) + slope[:, None] * k
        aligned = h * np.exp(-1j * line)
        taps = _ht20_taps(aligned, carriers)
        cir_level = np.abs(taps[:, 0]).mean()
        if cir_level > 0:
            paths.append((1, np.c_[taps.real, taps.imag] / cir_level))
        paths.append((2, np.angle(aligned)))
    for i, path in paths:
        _, uniform = pipeline.to_grid(t, path, GRID_HZ, t[-1])
        wave = savgol_filter(uniform, 101, 3, axis=0)[::2]
        wave -= wave.mean(axis=0)
        energy = np.einsum("ij,ij->j", wave, wave)
        for row, rate in enumerate(rates):
            if np.isfinite(rate) and 60 * WAVE_HZ / len(wave) < rate <= 30 * WAVE_HZ:
                lag = round(60 * WAVE_HZ / rate)
                if lag < len(wave):
                    values[row, 3 * i:3 * i + 3] = _compare(wave, energy, lag)
    return values
