"""같은 갱신의 링크별 주기 후보와 파형 끝을 함께 보는 회의실 판정기.

후보 회귀는 창 전체의 알려진 호흡 후보와 비호흡 후보를 가른다. 창 끝 회귀는
진행 중인 호흡과 멈춤 뒤 그 주기 자리에 남은 파형을 가른다. 한 창에 후보가
둘 이상이면 그 점수들의 중앙값을 빼고 학습 중 멈춤·빈방에서 잰 중앙값을 더한다. 후보 점수가
양수면 같은 주기의 다른 유효 링크가 낸 양수 점수 중 최댓값과 창 끝 점수를
더한다. 합은 추적용 점수다. 창 끝 점수도 음수이고 합도 진입선 미만이면
그 후보의 창 끝을 끊긴 것으로 본다. 멈춤 확인 횟수와 창 품질은 judge2가 맡는다.
파형 특징으로 추적한 숨이 끊긴 직후에는, 전체 모델이 다른 주기로 옮겨간 경우
그 새 주기가 현재 파형에서도 지지되는지 확인한다.
"""
import dataclasses
import json
from pathlib import Path

import numpy as np

import features
import judge2
import waveform

COLUMNS = features.CAND + waveform.COLUMNS
LOG_FEATURES = {"so", "ph_so", "h2", "sub", "depth"}
END_FEATURES = ("A_end", "C_end", "P_end", "c_end", "ph_c_end", "tail", "run_s")


def predictors(cands, names):
    """후보 행에서 학습과 실시간 판정에 같은 순서와 변환을 적용한다."""
    if cands.ndim != 2 or cands.shape[1] != len(COLUMNS):
        raise ValueError(f"회의실 후보는 {len(COLUMNS)}열이어야 함")
    x = cands[:, [COLUMNS.index(name) for name in names]].astype(float, copy=False)
    x[~np.isfinite(x)] = np.nan
    for j, name in enumerate(names):
        if name in LOG_FEATURES:
            x[:, j] = np.log(np.clip(x[:, j], 1e-3, None))
    return x


@dataclasses.dataclass(frozen=True)
class Regression:
    use: list
    mean: list
    sd: list
    weight: list
    bias: float

    def __post_init__(self):
        n = len(self.use)
        if not n or len(set(self.use)) != n or set(self.use) - set(COLUMNS[1:]):
            raise ValueError("알 수 없거나 중복된 회의실 특징 이름")
        if any(len(a) != n for a in (self.mean, self.sd, self.weight)):
            raise ValueError("회의실 모델의 특징과 계수 개수가 다름")
        if not np.isfinite([*self.mean, *self.sd, *self.weight, self.bias]).all() or min(self.sd) <= 0:
            raise ValueError("유한한 회의실 모델 계수와 양의 표준편차가 필요함")

    def score(self, cands):
        x = predictors(cands, self.use)
        return np.where(np.isfinite(x), (x - self.mean) / self.sd, 0) @ self.weight + self.bias


@dataclasses.dataclass(frozen=True)
class Evidence:
    candidate: Regression
    end: Regression
    line: float
    background: float

    def __post_init__(self):
        if not np.isfinite([self.line, self.background]).all():
            raise ValueError("회의실 모델 진입선과 배경 점수가 유한해야 함")

    def window_scores(self, cands):
        scores = self.candidate.score(cands)
        if len(scores) >= 2:
            scores += self.background - np.median(scores)
        return scores

    @classmethod
    def from_fields(cls, fields):
        return cls(**{**fields, "candidate": Regression(**fields["candidate"]), "end": Regression(**fields["end"])})


@dataclasses.dataclass(frozen=True)
class Model:
    evidence: Evidence
    waveform: Evidence | None
    made_from: list

    @classmethod
    def load(cls, path):
        fields = json.loads(Path(path).read_text(encoding="utf-8"))
        wave = fields["waveform"]
        return cls(Evidence.from_fields(fields["evidence"]), Evidence.from_fields(wave) if wave else None, fields["made_from"])


class Tracking:
    def __init__(self, model, names, recent_entry_line=None):
        self.model = model
        self.config = judge2.Config(routes=((2, model.line), (6, model.line)), enter=model.line, switch=False,
                                    recent_entry_line=recent_entry_line, stop_extension_s=300.0)
        self.judges = {name: judge2.Judge(model.candidate, self.config) for name in names}
        self.fuser = judge2.Fuser(self.config.window_s)

    def decide(self, observations, time_s):
        if observations.keys() != self.judges.keys():
            raise ValueError("모든 링크의 입력 또는 skipped 상태가 필요함")
        scores, usable, invalid = {}, {}, {}
        for name, (quality, cands, skipped) in observations.items():
            scores[name] = self.model.window_scores(cands)
            invalid[name] = skipped or quality is None or not np.isfinite(quality[[judge2.MOVE, judge2.DISTURB]]).all()
            usable[name] = (not invalid[name] and len(cands) > 0
                            and quality[judge2.MOVE] < self.config.move_max
                            and quality[judge2.DISTURB] < self.config.disturb_max)

        ticks = {}
        for name, (quality, cands, skipped) in observations.items():
            strength = scores[name]
            visible = None
            if usable[name]:
                # 두 링크가 각자 호흡 쪽으로 분류한 같은 주기의 후보에 보조 근거를 더한다.
                support = np.zeros(len(cands))
                for other, (_, peers, _) in observations.items():
                    if other != name and usable[other]:
                        near = np.abs(cands[:, 0, None] - peers[None, :, 0]) <= self.config.near_rpm
                        support = np.maximum(support, np.where(near, scores[other], -np.inf).max(axis=1))
                end_score = self.model.end.score(cands)
                strength = np.where(strength > 0, strength + support + end_score, strength)
                visible = (end_score >= 0) | (strength >= self.model.line)
            ticks[name] = self.judges[name].decide(quality, cands, time_s, skipped=invalid[name],
                                                    candidate_scores=strength, end_visible=visible)
        state, source = self.fuser.feed(time_s, {k: (v.state, v.why) for k, v in ticks.items()})
        return state, source, ticks


class System:
    """같은 갱신의 링크별 관측으로 판정한다. 각 링크의 추적 상태는 따로 유지한다."""

    def __init__(self, model, names):
        names = tuple(names)
        dual_wave = len(names) > 1 and model.waveform is not None
        self.full = Tracking(model.evidence, names, 0.0 if dual_wave else None)
        self.wave = (Tracking(model.waveform, names, model.waveform.line if dual_wave else None)
                     if model.waveform is not None else None)
        self.last_breath = None

    def decide(self, observations, time_s):
        state, source, ticks = self._decide(observations, time_s)
        self.last_breath = (time_s, ticks[source].rate_per_min) if state == "호흡" else None
        return state, source, ticks

    def _decide(self, observations, time_s):
        state, source, ticks = self.full.decide(observations, time_s)
        if self.wave is None:
            return state, source, ticks
        wave_state, wave_source, wave_ticks = self.wave.decide(observations, time_s)
        rate = wave_ticks[wave_source].rate_per_min
        continuing = (self.last_breath is not None and 0 < time_s - self.last_breath[0] <= self.full.config.update_s
                      and abs(rate - self.last_breath[1]) <= self.wave.config.near_rpm)
        if len(self.full.judges) > 1 and continuing and state == "무호흡" and wave_state == "호흡":
            cands = observations[wave_source][1]
            row = cands[np.isclose(cands[:, 0], rate, atol=1e-6, rtol=0)][:1]
            if len(row) and all(np.isfinite(predictors(row, model.end.use)).any() and model.end.score(row)[0] > 0
                                for model in (self.full.model, self.wave.model)):
                ticks[wave_source] = dataclasses.replace(wave_ticks[wave_source], why="두 모델의 창 끝에서 호흡 지속")
                return wave_state, wave_source, ticks
        if state != "호흡" or wave_state != "무호흡":
            return state, source, ticks

        stopped = self.wave.judges[wave_source]
        if stopped.ref is None or time_s - stopped.since >= self.wave.config.window_s:
            return state, source, ticks
        rate = ticks[source].rate_per_min
        if abs(rate - stopped.ref[0]) <= self.wave.config.near_rpm:
            return state, source, ticks

        # 직전 숨이 창 안에 남은 동안 새 주기(예: 절반 주기)가 보이면
        # 현재 창의 파형 후보 점수와 끝 파형 점수가 모두 이를 지지할 때만 옮긴다.
        cands = observations[source][1]
        match = np.flatnonzero(np.isclose(cands[:, 0], rate, atol=1e-6, rtol=0))
        if len(match):
            row = match[0]
            if self.wave.model.window_scores(cands)[row] > 0 and self.wave.model.end.score(cands[row:row + 1])[0] > 0:
                return state, source, ticks
        tick = wave_ticks[wave_source]
        ticks[wave_source] = dataclasses.replace(tick, why="파형에서 멈춤 확인, 다른 주기의 파형 근거 부족")
        return wave_state, wave_source, ticks
