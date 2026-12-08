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
import collections
import dataclasses
import os
import json
from pathlib import Path

import numpy as np

import features
import judge2
import waveform

COLUMNS = features.CAND + waveform.COLUMNS
LOG_FEATURES = {"so", "ph_so", "h2", "sub", "depth"}
END_FEATURES = ("A_end", "C_end", "P_end", "c_end", "ph_c_end", "tail", "run_s")
WARMUP_S = 30.0
"""쓸 수 있는 첫 창 뒤 이만큼은 '따라가기 전'이다(가장 긴 진입 길 6번 갱신). 그 뒤의 '모름'은 재실 가정에서 신호 나쁨이다."""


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


@dataclasses.dataclass(frozen=True)
class Fixes:
    """판정 고침. 전부 끄면 고치기 전 판정이다. 실행기는 ADOPTED를 기본으로 켠다(live2.py --fix)."""
    seen: bool = False  # 잡음 선 위로 따라가던 호흡이 끊겼을 때만 '무호흡'. 약하게 따라가던 것이 꺼지면 판정불가(신호 나쁨)
    fuse: bool = False  # 잡음 선 위인 호흡만 다른 링크의 확인한 무호흡을 이긴다
    exit: bool = False  # 확인한 무호흡에서는 잡음 선 위인 후보로만 호흡에 다시 들어간다
    enter: bool = False  # 어느 상태에서든 잡음 선 위인 후보로만 호흡에 들어간다(exit를 품는다)
    back: bool = False  # 확인한 무호흡에서 선 아래 후보로 들어간 호흡이 꺼지면 무호흡으로 돌아간다(exit의 무른 꼴)
    hold: bool = False  # 확인한 무호흡을 시간 제한 없이 유지한다(갱신마다 후보를 다시 본다)
    motion: bool = False  # 쓸 수 있는 링크 하나라도 움직임이면 '움직임'
    resume: bool = False  # 확인한 무호흡 도중의 짧은 움직임 뒤 호흡 후보가 서지 않으면 무호흡으로 돌아간다
    presence: bool = False  # 재실 가정: 따라가기 전이 아닌 '모름'은 판정불가(신호 나쁨)
    own: bool = False  # 호흡 진입을 그 흐름 자신의 점수 선(ScoreLine)과 견준다. 모델 파일의 고정 진입선·배경값을 쓰지 않는다
    move: bool = False  # 호흡 중에 잡은 후보의 c_max가 그 흐름 자신의 c_max 선 아래이면 같은 창의 선 위 후보로 옮긴다

    @classmethod
    def parse(cls, text):
        names = [n for n in (text or "").split(",") if n]
        if names == ["all"]:
            names = [f.name for f in dataclasses.fields(cls)]
        return cls(**{n: True for n in names})

    @property
    def line(self):
        return self.seen or self.fuse or self.exit or self.enter or self.hold

    @property
    def tag(self):
        return ",".join(f.name for f in dataclasses.fields(self) if getattr(self, f.name))


ADOPTED = "fuse,exit,hold,resume,presence,own,move"
"""Fix bundle the runner turns on by default. Measured on recordings with the recorded day left out of training."""

NOISE_SPAN_S = 600.0
NOISE_Q = 0.99
NOISE_MIN = 30
NOISE_NEAR = 1.5
NOISE_TOP = os.environ.get("RESP_NOISE_TOP", "drop")  # 견주기용: drop이면 창마다 가장 솟은 봉우리를 모으지 않는다
SO = COLUMNS.index("so")


class NoiseLine:
    """링크 하나의 잡음 솟음 선. 그 흐름의 지난 창(NOISE_SPAN_S)에서 호흡 자리가 아닌 봉우리의 솟음을 모아 NOISE_Q 분위수를 낸다.

    솟음(so)은 봉우리 세기 ÷ 같은 창 이웃 주파수의 중앙값이다. 이웃 바닥은 주파수에 따라 기울어 있으므로 후보마다 제 주파수
    둘레(호흡수 비 NOISE_NEAR배 안)의 지난 값에 견준다. 그 둘레의 지난 값이 NOISE_MIN개 아래면 모든 자리의 값을 쓰고, 그것도
    모자라면 선이 없다(무한: 뚜렷하다고 하지 않는다). 따라가는 자리와 그 배음·절반 자리, 그리고 창마다 가장 솟은 봉우리는
    모으지 않는다(호흡이나 기계의 선이 잡음 선을 올리지 않게). 빈 방 측정은 쓰지 않는다.
    """

    def __init__(self):
        self.pool = collections.deque()

    def line(self, time_s, cands):
        while self.pool and time_s - self.pool[0][0] > NOISE_SPAN_S:
            self.pool.popleft()
        out = np.full(len(cands), np.inf)
        if not self.pool or not len(cands):
            return out
        rate = np.concatenate([r for _, r, _ in self.pool])
        so = np.concatenate([v for _, _, v in self.pool])
        everywhere = np.quantile(so, NOISE_Q) if len(so) >= NOISE_MIN else np.inf
        for i, r in enumerate(cands[:, 0]):
            near = so[(rate >= r / NOISE_NEAR) & (rate <= r * NOISE_NEAR)]
            out[i] = np.quantile(near, NOISE_Q) if len(near) >= NOISE_MIN else everywhere
        return out

    def add(self, time_s, cands, tracked):
        if not len(cands):
            return
        rate, so = cands[:, 0], cands[:, SO]
        keep = np.isfinite(so)
        if NOISE_TOP == "drop":
            keep[np.argmax(np.where(keep, so, -np.inf))] = False
        for t in tracked:
            for k in (0.5, 1.0, 2.0, 3.0):
                keep &= np.abs(rate - k * t) > max(1.5, 0.15 * k * t)
        self.pool.append((time_s, rate[keep], so[keep]))


OWN_Q = 0.90
"""점수 선의 분위수. 진입은 점수를 여러 갱신에 걸쳐 평균해 견주므로 한 번 튀는 값은 평균에서 걸러진다. 사람 녹화 9묶음에서
0.99는 숨 후보와 같은 높이에 걸렸고(숨 창 호흡 표시 62%), 0.90에서 82%였다(docs/respiration/2026-12-07-human-hold-recordings.md)."""


class ScoreLine:
    """링크 하나의 점수 선. 그 흐름의 지난 창(NOISE_SPAN_S)에서 호흡 자리가 아닌 후보의 점수 여유(점수 - 같은 창 중앙값)를
    모아 OWN_Q 분위수를 낸다. 방과 날마다 점수 높이가 달라서, 다른 녹화에서 굳힌 선 대신 이 선에 견준다.

    NoiseLine과 같은 틀이다: 후보마다 제 호흡수 둘레(NOISE_NEAR배 안)의 지난 값에 견주고, 그 둘레 값이 NOISE_MIN개 아래면
    모든 자리의 값을 쓰고, 그것도 모자라면 선이 없다(무한). 따라가는 자리와 그 배음·절반 자리, 창마다 가장 높은 값은 모으지 않는다.
    """

    def __init__(self):
        self.pool = collections.deque()

    def line(self, time_s, rate):
        while self.pool and time_s - self.pool[0][0] > NOISE_SPAN_S:
            self.pool.popleft()
        out = np.full(len(rate), np.inf)
        if not self.pool or not len(rate):
            return out
        past_rate = np.concatenate([r for _, r, _ in self.pool])
        past = np.concatenate([v for _, _, v in self.pool])
        everywhere = np.quantile(past, OWN_Q) if len(past) >= NOISE_MIN else np.inf
        for i, r in enumerate(rate):
            near = past[(past_rate >= r / NOISE_NEAR) & (past_rate <= r * NOISE_NEAR)]
            out[i] = np.quantile(near, OWN_Q) if len(near) >= NOISE_MIN else everywhere
        return out

    def add(self, time_s, rate, margin, tracked):
        if not len(rate):
            return
        keep = np.isfinite(margin)
        keep[np.argmax(np.where(keep, margin, -np.inf))] = False
        for t in tracked:
            for k in (0.5, 1.0, 2.0, 3.0):
                keep &= np.abs(rate - k * t) > max(1.5, 0.15 * k * t)
        self.pool.append((time_s, rate[keep], margin[keep]))


OWN_CLIP = 20.0
"""선이 아직 없을 때(무한)의 점수 여유를 평균에 넣을 수 있게 자르는 폭."""


class Tracking:
    def __init__(self, model, names, recent_entry_line=None, fixes=Fixes()):
        self.model = model
        self.fixes = fixes
        self.config = judge2.Config(routes=((2, model.line), (6, model.line)), enter=model.line, switch=False,
                                    recent_entry_line=recent_entry_line, stop_extension_s=300.0,
                                    seen_share=0.9 if fixes.seen else None, clear_exit=fixes.exit, clear_enter=fixes.enter, back_stop=fixes.back, hold_stop=fixes.hold,
                                    resume_stop=fixes.resume, move_clear=fixes.move)
        if fixes.own:
            self.config = dataclasses.replace(self.config, routes=tuple((hold, 0.0) for hold, _ in self.config.routes), enter=0.0,
                                              recent_entry_line=None if recent_entry_line is None else 0.0)
        self.own = {name: ScoreLine() for name in names} if fixes.own else None
        self.sharp = {name: ScoreLine() for name in names} if fixes.move else None  # 같은 틀로 c_max의 선을 낸다
        self.margins = {}
        self.judges = {name: judge2.Judge(model.candidate, self.config) for name in names}
        self.fuser = judge2.Fuser(self.config.window_s)

    def _own_scores(self, name, cands, time_s):
        """점수 여유에서 그 흐름의 점수 선을 뺀 값. 0 이상이면 제 선 위다."""
        raw = self.model.candidate.score(cands) if len(cands) else np.empty(0)
        margin = raw - np.median(raw) if len(raw) >= 2 else raw
        self.margins[name] = margin
        if not len(cands):
            return margin
        line = self.own[name].line(time_s, cands[:, 0])
        if len(margin) >= 2 and not np.isfinite(line).any():
            # 시작 직후: 지난 값이 NOISE_MIN개 모이기 전에는 지금까지의 값과 이 창의 1등 아래 후보로 선을 낸다.
            # 선 없이 두면 첫 3~5번 갱신의 점수가 전부 -OWN_CLIP이라 호흡 진입이 20~30초 늦는다
            rest = np.delete(margin, np.argmax(margin))
            known = np.concatenate([*(v for _, _, v in self.own[name].pool), rest[np.isfinite(rest)]])
            if len(known):
                line = np.quantile(known, OWN_Q)
        return np.clip(margin - line, -OWN_CLIP, OWN_CLIP)

    def decide(self, observations, time_s, lines=None):
        if observations.keys() != self.judges.keys():
            raise ValueError("모든 링크의 입력 또는 skipped 상태가 필요함")
        scores, usable, invalid = {}, {}, {}
        for name, (quality, cands, skipped) in observations.items():
            scores[name] = self._own_scores(name, cands, time_s) if self.own is not None else self.model.window_scores(cands)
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
                if self.own is not None:
                    strength = np.where(strength > 0, strength + support, strength)
                else:
                    end_score = self.model.end.score(cands)
                    strength = np.where(strength > 0, strength + support + end_score, strength)
                    visible = (end_score >= 0) | (strength >= self.model.line)
            sharp = self.sharp[name] if self.sharp is not None and len(cands) else None
            ticks[name] = self.judges[name].decide(quality, cands, time_s, skipped=invalid[name],
                                                    candidate_scores=strength, end_visible=visible,
                                                    seen_line=lines[name] if lines is not None else None,
                                                    clear_line=sharp.line(time_s, cands[:, 0]) if sharp is not None else None)
            if sharp is not None and not skipped:
                rate = self.judges[name].rate
                sharp.add(time_s, cands[:, 0], cands[:, judge2.C_MAX], [] if rate is None else [rate])
            if self.own is not None and not skipped and len(cands):
                rate = self.judges[name].rate
                self.own[name].add(time_s, cands[:, 0], self.margins[name], [] if rate is None else [rate])
        clear = {k: j.clear for k, j in self.judges.items()} if lines is not None and self.fixes.fuse else None
        state, source = self.fuser.feed(time_s, {k: (v.state, v.why) for k, v in ticks.items()}, clear)
        return state, source, ticks


class System:
    """같은 갱신의 링크별 관측으로 판정한다. 각 링크의 추적 상태는 따로 유지한다."""

    def __init__(self, model, names, fixes=Fixes()):
        names = tuple(names)
        dual_wave = len(names) > 1 and model.waveform is not None
        self.fixes = fixes
        self.full = Tracking(model.evidence, names, 0.0 if dual_wave else None, fixes)
        self.wave = (Tracking(model.waveform, names, model.waveform.line if dual_wave else None, fixes)
                     if model.waveform is not None else None)
        self.last_breath = None
        self.noise = {name: NoiseLine() for name in names} if fixes.line else None
        self.lines = None
        self.usable_since = None

    def decide(self, observations, time_s):
        if self.noise is not None:
            self.lines = {name: self.noise[name].line(time_s, cands) for name, (_, cands, _) in observations.items()}
        state, source, ticks = self._decide(observations, time_s)
        self.last_breath = (time_s, ticks[source].rate_per_min) if state == "호흡" else None
        if self.noise is not None:
            for name, (_, cands, skipped) in observations.items():
                if not skipped:
                    tracked = [j.rate for t in (self.full, self.wave) if t is not None
                               for j in (t.judges[name],) if j.rate is not None]
                    self.noise[name].add(time_s, cands, tracked)
        if self.fixes.motion and state != "움직임":
            moving = [name for name, tick in ticks.items() if tick.state == "움직임"]
            if moving:
                state, source = "움직임", moving[0]
        if self.fixes.presence:
            if self.usable_since is None and any(not skipped and len(cands) for _, cands, skipped in observations.values()):
                self.usable_since = time_s
            if state == "모름" and self.usable_since is not None and time_s - self.usable_since >= WARMUP_S:
                state = "판정불가"
                ticks[source] = dataclasses.replace(ticks[source], state="판정불가", why="호흡도 확인한 멈춤도 없음")
        return state, source, ticks

    def _decide(self, observations, time_s):
        state, source, ticks = self.full.decide(observations, time_s, self.lines)
        if self.wave is None:
            return state, source, ticks
        wave_state, wave_source, wave_ticks = self.wave.decide(observations, time_s, self.lines)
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
