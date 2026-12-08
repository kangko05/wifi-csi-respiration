"""창 하나(Window)에서 주기 신호 후보를 뽑는 처리. 진폭만 쓴다. 호흡인지 판단하지 않는다.

    from pipeline import run
    r = run(window)
    r.skipped        # 비어 있으면 처리함
    r.candidates     # [Candidate], 솟은 정도가 큰 순서. 주기 신호가 없으면 비어 있다
    r.peaks          # [Candidate], 문턱을 안 건 스펙트럼 봉우리 전부(candidates를 포함)

단계마다 배열을 받고 배열을 돌려주는 함수라서 하나만 바꾸거나 따로 부를 수 있다.
위치(초)는 전부 창의 첫 패킷 기준(WindowState와 같다).
"""

import dataclasses

import numpy as np
from scipy import ndimage, signal

from window import WindowState


@dataclasses.dataclass(frozen=True)
class PipelineConfig:
    """처리에 쓰는 숫자 전부. 여기서만 바꾼다."""

    grid_hz: float = 100.0  # 보간 격자
    max_gap_s: float = 1.0  # 이보다 긴 끊김은 채우지 않는다 → 그 창은 처리 안 함
    hampel_s: float = 1.0  # Hampel 창 길이(전체)
    hampel_k: float = 3.0  # 중앙값에서 k × (1.4826·MAD) 넘으면 튀는 값
    sg_s: float = 1.0  # Savitzky-Golay 창 길이(전체)
    sg_order: int = 3  # Savitzky-Golay 다항식 차수
    lowpass_hz: float = 2.0  # 저역 차단
    lowpass_order: int = 4
    out_hz: float = 10.0  # 저역 뒤 줄인 속도
    trend_hz: float = 0.04  # 이보다 느린 흐름 제거
    n_components: int = 3  # PCA 앞쪽 성분 수
    period_s: tuple = (1.5, 20.0)  # 주기 탐색 범위 (40~3 회/분)
    # 스펙트럼 칸 하나가 주변 칸(±floor_bins, 바로 옆 ±floor_skip 제외) 중앙값의 몇 배여야 주기 신호로 치는가.
    # 세기끼리의 비율이다. 5는 11-16 인형 끔 30분의 최댓값 4.9를 보고 잡았고 다른 날로 확인하지 않았다.
    min_stand_out: float = 5.0
    floor_bins: int = 8
    floor_skip: int = 2


@dataclasses.dataclass
class Candidate:
    component: int  # PCA 성분 번호(0부터)
    period_s: float  # 스펙트럼 봉우리의 주기
    stand_out: float  # 그 칸의 세기 ÷ 주변 칸 세기의 중앙값
    breaths_s: np.ndarray  # 숨 하나하나의 봉우리 위치(창 시작 기준 초)


@dataclasses.dataclass
class PipelineResult:
    state: WindowState  # window.check() 결과
    skipped: list  # 처리 안 한 이유들(비어 있으면 처리함)
    gain_step_db: tuple  # (agc 1단계, fft_gain 1단계)에 진폭이 변하는 dB 추정값
    hampel_fraction: float  # Hampel을 쓰지 않으므로 항상 0 (모델 입력 자리만 유지)
    t_s: np.ndarray  # (T,) out_hz 격자, 창 시작 기준 초
    bins: np.ndarray  # 쓴 칸 번호
    filtered: np.ndarray  # (T, 칸) 저역·흐름 제거 뒤 진폭
    components: np.ndarray  # (T, n_components) PCA 성분 시계열
    explained: np.ndarray  # (n_components,) 각 성분의 분산 비율
    candidates: list  # [Candidate], peaks 가운데 min_stand_out 이상인 것
    peaks: list  # [Candidate], 탐색 범위 안 스펙트럼 봉우리 전부. 이미 잡은 주기를 이어 볼 때 쓴다


def gain_correct(amp, agc, fft_gain):
    """이득 단계를 데이터에서 추정해 진폭에서 뺀다. (보정한 진폭, (agc_db, fft_db))."""
    agc, fft = np.asarray(agc, dtype=np.int64), np.asarray(fft_gain, dtype=np.int64)
    level = amp.mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        d = 20 * np.log10(level[1:] / level[:-1])
    d_agc, d_fft = np.diff(agc), np.diff(fft)
    ok = np.isfinite(d)

    m = ok & (d_agc == 0) & (d_fft != 0)
    fft_db = float(np.median(d[m] / d_fft[m])) if m.any() else 0.0
    m = ok & (d_agc != 0)
    agc_db = float(np.median((d[m] - fft_db * d_fft[m]) / d_agc[m])) if m.any() else 0.0

    pairs, counts = np.unique(np.stack([agc, fft], axis=1), axis=0, return_counts=True)
    ref_agc, ref_fft = pairs[np.argmax(counts)]
    db = agc_db * (agc - ref_agc) + fft_db * (fft - ref_fft)
    return amp / 10 ** (db / 20)[:, None], (agc_db, fft_db)


def to_grid(t_s, amp, grid_hz, duration_s):
    """칸마다 진폭을 고른 격자로 선형 보간. 격자는 첫 패킷(0 s)부터 duration_s까지."""
    grid_t = np.arange(int(np.floor(duration_s * grid_hz)) + 1) / grid_hz
    grid_amp = np.stack([np.interp(grid_t, t_s, amp[:, b]) for b in range(amp.shape[1])], axis=1)
    return grid_t, grid_amp


def hampel(x, n, k):
    """시간 축 Hampel. n은 홀수 표본 수. (바꾼 값, 바뀐 자리 mask)."""

    def median(a):
        # 2차원에 size (n, 1)을 주면 일반 순위 필터로 가서 20배쯤 느리다. 1차원은 빠른 경로를 타고 값은 같다
        out = np.empty_like(a)
        for b in range(a.shape[1]):
            out[:, b] = ndimage.median_filter(a[:, b], size=n, mode="nearest")
        return out

    med = median(x)
    mad = median(np.abs(x - med))
    mask = np.abs(x - med) > k * 1.4826 * mad
    return np.where(mask, med, x), mask


def smooth(x, n, order):
    """시간 축 Savitzky-Golay. n은 홀수 표본 수. 창마다 order차 다항식을 맞춘 값으로 바꾼다."""
    return signal.savgol_filter(x, n, order, axis=0, mode="nearest")


def lowpass(x, fs, cutoff_hz, order, out_hz):
    """영위상 Butterworth 저역 뒤 out_hz로 솎는다. 뒤 단계가 시각을 재므로 위상이 밀리면 안 된다."""
    sos = signal.butter(order, cutoff_hz, fs=fs, output="sos")
    step = int(round(fs / out_hz))
    return signal.sosfiltfilt(sos, x, axis=0)[::step], fs / step


def detrend(x, fs, trend_hz):
    """영위상 2차 Butterworth 고역으로 trend_hz보다 느린 흐름을 뺀다."""
    sos = signal.butter(2, trend_hz, btype="highpass", fs=fs, output="sos")
    # 기본 덧댐은 몇 표본뿐인데 이 필터의 시간 상수는 수 초라 창 끝 숨의 봉우리가 밀린다
    return signal.sosfiltfilt(sos, x, axis=0, padlen=len(x) - 1)


def pca(x, n):
    """칸마다 z-score 뒤 SVD. (앞쪽 n개 성분 시계열 U·S, 분산 비율)."""
    sd = x.std(axis=0)
    z = np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0)
    u, s, _ = np.linalg.svd(z, full_matrices=False)
    total = (s**2).sum()
    explained = s[:n] ** 2 / total if total > 0 else np.zeros(min(n, len(s)))
    return u[:, :n] * s[:n], explained


def spectrum(x, fs):
    """칸마다 z-score, Hann 뒤 세기 스펙트럼을 칸에 걸쳐 평균. (주파수 Hz, 세기)."""
    sd = x.std(axis=0)
    z = np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0)
    power = (np.abs(np.fft.rfft(z * np.hanning(len(z))[:, None], axis=0)) ** 2).mean(axis=1)
    return np.fft.rfftfreq(len(z), 1.0 / fs), power


def stand_out(power, half, skip):
    """칸마다 그 칸의 세기 ÷ 주변 칸 세기의 중앙값. 0 Hz 칸과 바로 옆 skip칸은 주변에서 뺀다."""
    out = np.full(len(power), np.nan)
    for i in range(1, len(power)):
        near = np.r_[max(1, i - half) : max(1, i - skip), i + skip + 1 : min(len(power), i + half + 1)]
        if len(near) >= 4:
            out[i] = power[i] / np.median(power[near])
    return out


def band_limit(x, fs, period_s, band=(0.5, 2.5)):
    """주기 period_s인 신호일 수 없는 주파수(1/주기의 band배 밖)를 뺀다. 영위상."""
    sos = signal.butter(2, [band[0] / period_s, min(band[1] / period_s, 0.45 * fs)], btype="bandpass", fs=fs, output="sos")
    return signal.sosfiltfilt(sos, x, axis=0)


def detect(filtered, components, fs, config):
    """탐색 범위 안 스펙트럼 봉우리마다 Candidate 하나, 솟은 정도가 큰 순서.

    문턱은 걸지 않는다. 잡음뿐인 창에서도 봉우리는 나오므로, 주기 신호로 치는 것은 min_stand_out 이상인 것뿐이다(run이 가른다).
    """
    c = config
    freq, power = spectrum(filtered, fs)
    ratio = stand_out(power, c.floor_bins, c.floor_skip)
    inside = (freq >= 1.0 / c.period_s[1]) & (freq <= 1.0 / c.period_s[0])
    peak = np.zeros(len(power), dtype=bool)
    peak[1:-1] = (power[1:-1] >= power[:-2]) & (power[1:-1] > power[2:])
    comp_power = np.abs(np.fft.rfft(components * np.hanning(len(components))[:, None], axis=0)) ** 2

    out = []
    for i in np.flatnonzero(inside & peak & np.isfinite(ratio)):
        a, b, d = np.log(power[i - 1 : i + 2])  # 칸 사이에 있는 봉우리는 포물선으로 보간
        shift = 0.5 * (a - d) / (a - 2 * b + d) if a - 2 * b + d != 0 else 0.0
        period = 1.0 / (freq[i] + shift * (freq[1] - freq[0]))
        comp = int(np.argmax(comp_power[i]))
        wave = band_limit(components[:, comp], fs, period)
        peaks, _ = signal.find_peaks(wave, distance=max(1, int(0.6 * period * fs)))
        out.append(Candidate(comp, float(period), float(ratio[i]), peaks / fs))
    return sorted(out, key=lambda k: -k.stand_out)


def run(window, config=PipelineConfig()):
    c = config
    state = window.check()
    skipped = list(state.problems)
    if not skipped and state.gaps and state.gaps[0][1] > c.max_gap_s:
        at, length = state.gaps[0]
        skipped.append(f"끊김이 {c.max_gap_s:g} s보다 김({at:.1f} s에서 {length:.2f} s)")
    bins = np.setdiff1d(np.arange(window.csi.shape[1]), state.dead_bins)
    if not skipped and len(bins) == 0:
        skipped.append("쓸 칸이 없음")
    if skipped:
        empty = np.empty((0, 0))
        return PipelineResult(state, skipped, (0.0, 0.0), 0.0, np.empty(0), bins, empty, empty, np.empty(0), [], [])

    amp = np.abs(window.csi[:, bins]).astype(np.float64)
    amp, step_db = gain_correct(amp, window.agc, window.fft_gain)
    t_s = (window.t_us - window.t_us[0]) / 1e6
    _, x = to_grid(t_s, amp, c.grid_hz, state.span_s)
    x = smooth(x, int(c.sg_s * c.grid_hz) // 2 * 2 + 1, c.sg_order)
    x, fs = lowpass(x, c.grid_hz, c.lowpass_hz, c.lowpass_order, c.out_hz)
    x = detrend(x, fs, c.trend_hz)
    comps, explained = pca(x, c.n_components)

    peaks = detect(x, comps, fs, c)
    return PipelineResult(
        state=state,
        skipped=[],
        gain_step_db=step_db,
        hampel_fraction=0.0,
        t_s=np.arange(len(x)) / fs,
        bins=bins,
        filtered=x,
        components=comps,
        explained=explained,
        candidates=[k for k in peaks if k.stand_out >= c.min_stand_out],
        peaks=peaks,
    )
