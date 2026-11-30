"""처리 결과(PipelineResult)를 갱신 때마다 받아 호흡 / 무호흡 / 모름을 낸다. 분류 단계는 없다.

    judge = Judge()
    tick = judge.feed(pipeline.run(window), time_s)   # 5초마다
    tick.state, tick.held, tick.rate_per_min

빈방 기준을 쓰지 않는다. 기준은 전부 그 창 안의 값이다.

호흡으로 들어가려면 창 스펙트럼에서 솟은 주기 신호(result.candidates)가 있어야 한다. 호흡 중에는 잡고 있던
호흡수 근처의 봉우리(result.peaks)로 이어 본다. 전 대역에서 새로 찾는 것과 아는 주기 하나를 따라가는 것은
잡음이 우연히 걸릴 자리 수가 다르다. 어느 쪽이든 창 끝에서 주기가 이어지는지(tail_ratio)가 판정을 정한다.
무호흡은 호흡이 잡힌 뒤에만 낸다. 잡힌 적이 없으면 숨이 없는 것과 이 자리에서 안 보이는 것을 가를 수 없어 모름이다.
"""

import dataclasses
import enum

import numpy as np

from pipeline import band_limit


class State(enum.Enum):
    UNKNOWN = "모름"
    BREATHING = "호흡"
    APNEA = "무호흡"


@dataclasses.dataclass(frozen=True)
class JudgeConfig:
    """판정에 쓰는 숫자 전부. 여기서만 바꾼다."""

    # tail_ratio: 창 끝 seg_s초가 1~tail_lags주기 앞 구간들의 평균과 겹치는 정도(상관)를, 같은 창에서 hop_s씩
    # 앞으로 옮긴 구간들의 같은 값 중 최댓값으로 나눈다. 이 비율이 tail_min 이상이면 주기가 지금도 이어지는 중.
    # 0.25는 11-16 인형 하루치에서 호흡 최솟값 0.25와 멈춘 뒤 최댓값 0.19 사이로 잡았고 다른 날로 확인하지 않았다.
    seg_s: float = 10.0
    hop_s: float = 5.0
    tail_lags: int = 3
    tail_spread: float = 0.15  # 창 끝 구간에서 주기를 이 비율 안에서 맞춘다(호흡수가 바뀌는 순간)
    tail_min: float = 0.25
    track_rpm: float = 2.0  # 호흡 중 후보가 없을 때, 잡고 있던 호흡수에서 이 안의 봉우리로 이어 본다
    confirm_ticks: int = 2  # 호흡으로 넘어가는 데 필요한 연속 갱신 수
    lost_ticks: int = 2  # 무호흡으로 넘어가는 데 필요한 연속 갱신 수
    disturb_ratio: float = 4.0  # 끝 10초의 1초 블록 변동이 창 중앙값의 이 배수를 넘으면 흐트러진 창
    apnea_timeout_s: float = 300.0  # 무호흡이 이만큼 이어지면 모름으로(사람이 나간 것과 못 가름)


@dataclasses.dataclass
class Tick:
    time_s: float
    state: State
    held: str  # 이번 갱신에서 판정을 안 한 이유. 비어 있으면 판정함. 상태는 앞의 것 그대로
    rate_per_min: float  # 가장 솟은 주기 후보의 호흡수. 후보가 없으면 nan
    stand_out: float  # 그 후보가 창 전체 스펙트럼에서 솟은 정도
    tail: float  # 창 끝 상관 ÷ 같은 창 앞 구간들의 최댓값
    disturb: float  # 끝 10초 블록 변동 ÷ 창 중앙값
    since_s: float  # 지금 상태가 시작된 시각


def segment_corr(x, end, n, p, lags):
    """x[end-n:end]를 1~lags주기(p표본) 앞 구간들의 평균과 맞댄 상관. 전 칸을 합쳐 하나. 앞이 모자라면 nan."""
    if end - n - lags * p < 0:
        return np.nan
    a = x[end - n : end]
    a = a - a.mean(axis=0)
    b = np.mean([x[end - n - k * p : end - k * p] for k in range(1, lags + 1)], axis=0)
    b = b - b.mean(axis=0)
    den = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / den) if den > 0 else np.nan


def tail_ratio(filtered, fs, period_s, seg_s=10.0, hop_s=5.0, lags=3, spread=0.15):
    """창 끝 seg_s초의 상관 ÷ 같은 창에서 hop_s씩 앞으로 옮긴 구간들의 상관 최댓값.

    주기 주변 대역만 남기고 칸마다 z-score한 신호에서 잰다. 앞 구간이 셋이 안 되거나 최댓값이 0 이하면 nan.
    창 끝 구간만 주기를 ±spread 안에서 맞춰 가장 높은 상관을 쓴다. 호흡수가 막 바뀌면 60초 스펙트럼의
    주기는 아직 예전 값이라, 그 주기로만 재면 숨이 이어지는데도 어긋나서 낮게 나온다.
    """
    x = band_limit(filtered, fs, period_s)
    sd = x.std(axis=0)
    x = np.divide(x - x.mean(axis=0), sd, out=np.zeros_like(x), where=sd > 0)
    p, n, hop = int(round(period_s * fs)), int(round(seg_s * fs)), int(round(hop_s * fs))
    before = [segment_corr(x, end, n, p, lags) for end in range(len(x) - hop, n + lags * p - 1, -hop)]
    near = range(int(np.floor(p * (1 - spread))), int(np.ceil(p * (1 + spread))) + 1)
    tail = [c for q in near if q > 0 and np.isfinite(c := segment_corr(x, len(x), n, q, lags))]
    if len(before) < 3 or not tail:
        return np.nan
    ref = np.nanmax(before)
    return float(max(tail) / ref) if ref > 0 else np.nan


def disturbance(filtered, fs, tail_s=10.0):
    """칸마다 z-score한 신호의 1초 블록 RMS. 끝 tail_s초의 최댓값 ÷ 창 전체 중앙값."""
    z = (filtered - filtered.mean(axis=0)) / (filtered.std(axis=0) + 1e-12)
    step = int(round(fs))
    n = len(z) // step
    if n < 2:
        return np.nan
    rms = np.sqrt((z[len(z) - n * step :].reshape(n, step, -1) ** 2).mean(axis=(1, 2)))
    med = np.median(rms)
    return float(rms[-int(round(tail_s)) :].max() / med) if med > 0 else np.nan


class Judge:
    def __init__(self, config=JudgeConfig()):
        self.config = config
        self._rate = None  # 호흡 중에 잡고 있는 호흡수(회/분)
        self.state = State.UNKNOWN
        self.since_s = None
        self._alive_run = 0
        self._lost_run = 0

    def feed(self, result, time_s):
        c = self.config
        if self.since_s is None:
            self.since_s = time_s
        if result.skipped:
            return self._tick(time_s, "; ".join(result.skipped))

        fs = 1.0 / float(result.t_s[1] - result.t_s[0])
        disturb = disturbance(result.filtered, fs)
        best = result.candidates[0] if result.candidates else self._tracked(result.peaks)
        stand, tail, rate = np.nan, np.nan, np.nan
        if best:
            stand, rate = best.stand_out, 60.0 / best.period_s
            tail = tail_ratio(result.filtered, fs, best.period_s, c.seg_s, c.hop_s, c.tail_lags, c.tail_spread)

        if disturb > c.disturb_ratio:
            return self._tick(time_s, f"흐트러짐({disturb:.1f}배)", rate, stand, tail, disturb)

        alive = best is not None and tail >= c.tail_min
        self._alive_run = self._alive_run + 1 if alive else 0
        self._lost_run = 0 if alive else self._lost_run + 1

        if self.state is not State.BREATHING and self._alive_run >= c.confirm_ticks:
            self._enter(State.BREATHING, time_s)
        elif self.state is State.BREATHING and self._lost_run >= c.lost_ticks:
            self._enter(State.APNEA, time_s)
        elif self.state is State.APNEA and time_s - self.since_s >= c.apnea_timeout_s:
            self._enter(State.UNKNOWN, time_s)
        self._rate = (rate if alive else self._rate) if self.state is State.BREATHING else None
        return self._tick(time_s, "", rate, stand, tail, disturb)

    def _tracked(self, peaks):
        """호흡 중이면 잡고 있던 호흡수 근처에서 가장 솟은 봉우리. peaks는 솟은 순서다."""
        if self.state is not State.BREATHING or self._rate is None:
            return None
        near = [k for k in peaks if abs(60.0 / k.period_s - self._rate) <= self.config.track_rpm]
        return near[0] if near else None

    def _enter(self, state, time_s):
        self.state, self.since_s = state, time_s

    def _tick(self, time_s, held, rate=np.nan, stand=np.nan, tail=np.nan, disturb=np.nan):
        if held:  # 판정을 안 한 갱신은 연속 횟수를 끊는다
            self._alive_run = self._lost_run = 0
        return Tick(time_s, self.state, held, rate, stand, tail, disturb, self.since_s)
