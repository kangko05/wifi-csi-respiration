"""후보마다 호흡인지 점수를 매기고, 그 점수로 호흡 / 무호흡 / 움직임 / 판정불가 / 모름을 낸다.

구조 (사용자, 11-25): 주기 신호를 전부 검출한다 → 각각이 호흡인지 판단한다 → 호흡이 없으면 무호흡, 있으면 호흡.
약한 창은 판정불가, 움직이는 창은 움직임으로 표시한다.

1. 점수: 후보 하나의 특징들을 무게를 줘서 더한 값(model.json의 표). 높을수록 호흡에 가깝다.
2. 이어 봄: 같은 호흡수 자리(±near_rpm)의 점수를 최근 갱신들에 걸쳐 평균한다. 잡음 봉우리는 자리가 매번 바뀌어서 평균이 낮다.
3. 호흡: 느린 후보일수록 오래 본다(어느 길이든 최소 숨 min_breaths번 분량). 10초·30초·90초 세 길이 가운데 하나라도 평균이 그 길의 선 이상이고 창 끝까지 이어지면(tail ≥ tail_min) 호흡이고, 그 후보가 지금 잡은 호흡이다.
4. 호흡 중에는 잡은 호흡수 자리의 후보만 본다. 그 창에서 숨이 얼마나 또렷한가(c_max: 창 앞부분에서 숨이 한 주기 뒤의 자신과 겹치는 정도)로 세 단계로 나눈다.
     또렷함(c_max ≥ clear_corr): 창 끝에서도 이어지면(tail ≥ tail_min) 호흡. lost_ticks번 연속 끊기면 무호흡.
     중간(mid_corr ≤ c_max < clear_corr): tail ≥ mid_tail이면 호흡. mid_lost_ticks번 연속 끊기면 무호흡.
         숨이 이어져도 tail이 우연히 낮게 나오는 일이 잦아서 선을 낮추고 더 오래 본다.
     흐림(c_max < mid_corr): 멈춤을 판정하지 않는다. 그 후보의 점수가 stay 이상이면 호흡을 유지하고, 아래로 내려가면 판정불가(약함).
   tail = 후보 파형의 마지막 5초 크기 ÷ 같은 창 앞쪽 5초 조각들의 크기 중앙값. 같은 창 안의 비율이라 그날 신호 세기와 무관하다.
5. 움직이는 창(move ≥ move_max 또는 disturb ≥ disturb_max)은 움직임으로 표시하고 다시 추적한다.
6. 무호흡은 호흡이 다시 잡힐 때까지 이어지고, 기본 유지 시간이 지나면 모름으로 간다. 유효한 창에서 후보가 계속 진입선 아래일 때만 설정한 추가 시간까지 유지한다.
"""
import collections
import dataclasses
import json
from pathlib import Path

import numpy as np

import features

CAND = features.CAND
RATE, SO, TAIL, C_MAX, C_END = (CAND.index(n) for n in ("rate", "so", "tail", "c_max", "c_end"))
DISTURB, MOVE = features.QUALITY.index("disturb"), features.QUALITY.index("move")


@dataclasses.dataclass
class Model:
    """점수 = bias + Σ weight × (값 - mean) ÷ sd.  logs에 든 특징은 로그를 취한 값으로 본다. 빈 값은 0(평균)으로 친다."""

    use: list
    logs: list
    mean: list
    sd: list
    weight: list
    bias: float
    routes: list = None  # [(이어 보는 갱신 수, 선)]. 무게를 잡은 녹화들의 숨 없는 창에서 잡은 선
    made_from: list = None  # 무게와 선을 잡는 데 쓴 녹화

    def score(self, cands):
        x = np.stack([cands[:, CAND.index(f)] for f in self.use], axis=1)
        for j, f in enumerate(self.use):
            if f == "sub":
                x[x[:, j] == 0, j] = np.nan  # 3회/분 아래라 잴 수 없던 자리
            if f in self.logs:
                x[:, j] = np.log(np.clip(x[:, j], 1e-3, None))
        return np.nan_to_num((x - np.array(self.mean)) / np.array(self.sd)) @ np.array(self.weight) + self.bias

    @classmethod
    def load(cls, stream):
        """model.<스트림>.json. 무게는 링크마다 따로 잡는다(eval/make_model.py)."""
        return cls(**json.loads(Path(__file__).with_name(f"model.{stream}.json").read_text(encoding="utf-8")))

    def config(self, **over):
        return Config(**{"routes": tuple((int(h), float(l)) for h, l in self.routes), "enter": float(dict(self.routes).get(6, self.routes[0][1])), **over})


@dataclasses.dataclass(frozen=True)
class Config:
    # 호흡으로 들어가는 길: (이어 보는 갱신 수, 그 평균 점수가 넘어야 하는 선). 하나라도 넘으면 호흡 후보다.
    # 5초 갱신이면 10초·30초·90초다. 센 숨은 짧게 보고도 잡고, 약한 숨은 오래 지켜보고 잡는다.
    routes: tuple = ((2, 0.0), (6, 0.0), (18, 0.0))
    min_breaths: float = 3.0  # 어느 길이든 최소 이만큼의 숨 분량은 본다(6회/분이면 30초)
    update_s: float = 5.0  # 갱신 주기
    window_s: float = 60.0  # 창 길이
    enter: float = 0.0  # 끊겼을 때 다른 자리로 옮길지 볼 때 쓰는 한 갱신 점수의 선
    floor: float = -6.0  # 그 자리에 후보가 없던 갱신의 점수
    near_rpm: float = 1.5
    tail_min: float = 0.2  # 창 끝 크기 비(features의 tail). 이 아래면 끝에서 끊긴 것
    lost_ticks: int = 2
    clear_corr: float = 0.45  # 잡은 숨의 c_max가 이 이상이면 또렷한 창. 그 아래에서는 멈춤을 판정하지 않는다
    mid_corr: float = 0.2  # c_max가 이 이상 clear_corr 미만이면 중간. 멈춤을 더 엄하게 판정한다
    mid_tail: float = 0.2  # 중간 창에서 tail이 이 아래면 끊긴 것 (tail_min과 같은 값)
    mid_lost_ticks: int = 3  # 중간 창에서 이만큼 연속으로 끊겨야 무호흡
    stay: float = 0.0  # 흐릴 때, 잡은 후보의 점수가 이 이상이면 호흡 유지
    entry_tail: bool = True  # 들어갈 때 창 끝까지 이어지는 후보만 받을지
    switch: bool = True  # 끊겼을 때 다른 호흡수 자리로 옮겨 볼지
    move_max: float = 0.25
    disturb_max: float = 4.0
    apnea_timeout_s: float = 300.0
    stop_extension_s: float = 0.0  # 창을 계속 측정하며 호흡 후보가 진입선을 넘지 않을 때의 추가 시간
    recent_entry_line: float | None = None  # 설정하면 현재 창도 호흡을 지지해야 진입한다
    # 아래 셋은 decide에 seen_line(그 흐름의 지난 창에서 낸 잡음 솟음의 선)을 줄 때만 쓴다.
    # 잡은 숨의 솟음이 그 선 위였던 갱신이 최근 seen_ticks번 가운데 이 몫 이상일 때만 '무호흡'을 낸다. 아니면 판정불가(신호 나쁨)
    seen_share: float | None = None
    seen_ticks: int = 12
    clear_exit: bool = False  # 확인한 무호흡에서는 솟음이 그 선 위인 후보로만 호흡에 다시 들어간다
    clear_enter: bool = False  # 어느 상태에서든 솟음이 그 선 위인 후보로만 호흡에 들어간다
    # 확인한 무호흡에서 선 아래 후보로 호흡에 들어갔다가 선 위로 올라서지 못한 채 꺼지면 무호흡으로 돌아간다
    back_stop: bool = False
    hold_stop: bool = False  # 확인한 무호흡은 유효한 창에서 호흡 후보가 서지 않는 동안 시간 제한 없이 유지한다
    # 확인한 무호흡 도중의 움직임·못 쓰는 창이 window_s 안에 끝나면, 그 뒤 resume_s 동안 호흡 후보가 서지 않을 때 무호흡으로 돌아간다
    resume_stop: bool = False
    resume_s: float = 30.0
    # decide에 clear_line(그 흐름의 지난 창에서 낸 c_max의 선)을 줄 때만 쓴다. 호흡 중에 잡은 후보의 c_max가 그 선 아래이고,
    # 같은 창의 다른 자리에 선 위이며 창 끝까지 이어지고 점수가 enter 이상인 후보가 있으면 그쪽으로 옮긴다.
    # 점수가 더 높은 후보로 옮기는 꼴(들어갈 때의 점수 그대로)은 사람 녹화에서 더 나빴다(2026-12-07 기록)
    move_clear: bool = False


@dataclasses.dataclass
class Tick:
    time_s: float
    state: str  # 호흡 / 무호흡 / 움직임 / 판정불가 / 모름
    why: str  # 이 상태인 이유
    rate_per_min: float
    score: float  # 가장 여유 있는 길의 (평균 점수 - 선). 0 이상이면 호흡 후보


class Judge:
    def __init__(self, model, config=Config()):
        self.model, self.config = model, config
        self.state, self.since = "모름", None
        self.past = []  # 최근 hold-1번 갱신의 (시각, 호흡수들, 점수들)
        self.rate = None
        self.lost = 0
        self.ref = None  # (호흡수, c_max): 마지막으로 숨이 이어지던 갱신의 값
        self.probe = False  # True면 상태를 바꾸지 않고 점수만 낸다(선을 잡을 때 쓴다)
        self.seen = collections.deque(maxlen=config.seen_ticks)  # 호흡 중 갱신마다: 잡은 숨이 잡음 선 위였는가
        self.prior_stop = False  # 확인한 무호흡에서 선 아래 후보로 들어온 호흡인가
        self.broke = None  # 확인한 무호흡이 움직임·못 쓰는 창으로 끊긴 시각
        self.back = None  # 그 뒤 쓸 수 있는 창이 다시 온 시각

    def feed(self, window, result, time_s):
        f = features.extract(window, result)
        return self.decide(f.quality, f.cands, time_s, bool(result.skipped))

    @property
    def clear(self):
        """지금 잡고 있는 숨이 이번 갱신에 잡음 선 위였는가."""
        return self.state == "호흡" and bool(self.seen) and self.seen[-1]

    def decide(self, quality, cands, time_s, skipped=False, *, candidate_scores=None, end_visible=None, seen_line=None, clear_line=None):
        c = self.config
        if self.since is None:
            self.since = time_s
        quality_ok = quality is not None and np.isfinite(quality[MOVE]) and np.isfinite(quality[DISTURB])
        moving = not skipped and quality_ok and (
            quality[MOVE] >= c.move_max or quality[DISTURB] >= c.disturb_max
        )
        if skipped or not quality_ok or moving or len(cands) == 0:
            self.past.clear()
            if c.resume_stop and (self.state == "무호흡" or self.state == "호흡" and self.prior_stop):
                self.broke = time_s
            self.prior_stop = False
            self.back = None
            self.rate, self.ref, self.lost = None, None, 0
            state = "판정불가" if moving or self.state != "모름" else "모름"
            return self._enter(time_s, state, "움직임" if moving else "창을 쓸 수 없음")
        rate = cands[:, RATE]
        s = self.model.score(cands) if candidate_scores is None else candidate_scores
        tail = cands[:, TAIL] if end_visible is None else np.where(end_visible, cands[:, TAIL], 0.)
        # 길마다 (평균 점수 - 선). 0 이상이면 그 길로 호흡 후보다. 후보마다 가장 여유 있는 길의 값을 쓴다
        means = self._means(rate, s)  # (보는 갱신 수 - 1, 후보)
        need = np.ceil(c.min_breaths * 60.0 / rate / c.update_s).astype(int)  # 후보마다 숨 min_breaths번 분량의 갱신 수
        col = np.arange(len(rate))
        held = np.max([means[np.clip(np.maximum(hold, need), 1, len(means)) - 1, col] - line for hold, line in c.routes], axis=0)
        self.past.append((time_s, rate, s))
        if len(self.past) >= len(means):
            self.past.pop(0)
        best = int(np.argmax(held))
        if self.probe:
            return self._out(time_s, "모름", "", held[best])

        if self.rate is None or self.state in ("모름", "무호흡", "판정불가"):
            # 창 끝에서 끊긴 후보로는 들어가지 않는다. 멈춘 뒤에도 창 앞쪽에는 옛 숨이 남아 있기 때문이다
            live = (held >= 0) & ((tail >= c.tail_min) | (not c.entry_tail))
            if c.recent_entry_line is not None:
                # 이전 창들의 평균을 통과해도 현재 후보가 비호흡 쪽이면 새로 진입하지 않는다.
                live &= s > 0
                if self.state == "무호흡" and time_s - self.since < c.window_s:
                    live &= s >= c.recent_entry_line
            if self.state == "무호흡" and self.ref is not None and time_s - self.since < c.window_s:
                # 멈춘 지 창 길이가 안 지났으면 창 앞쪽에 옛 숨이 남아 있다. 옛 호흡수 자리로 다시 들어가려면
                # 창 끝의 겹침이 멈추기 전 겹침(ref)의 tail_min배는 돼야 한다
                old = np.abs(rate - self.ref[0]) <= 2 * c.near_rpm
                live &= ~old | (cands[:, C_END] >= c.tail_min * self.ref[1])
            if seen_line is not None and (c.clear_enter or c.clear_exit and self.state == "무호흡"):
                live &= cands[:, SO] >= seen_line
            live = np.flatnonzero(live)
            if len(live):
                pick = int(live[np.argmax(held[live])])
                self.rate, self.lost = float(rate[pick]), 0
                self.seen.clear()
                self.broke = None
                if seen_line is not None:
                    self.seen.append(bool(cands[pick, SO] >= seen_line[pick]))
                    self.prior_stop = c.back_stop and self.state == "무호흡" and not self.seen[-1]
                return self._enter(time_s, "호흡", "호흡 후보가 이어짐", held[best])
            if self.broke is not None:
                if self.back is None:
                    self.back = time_s
                    if time_s - self.broke > c.window_s:
                        self.broke = None
                if self.broke is not None and time_s - self.back >= c.resume_s:
                    self.broke = None
                    return self._enter(time_s, "무호흡", "움직임 전 확인한 멈춤이 이어짐", held[best])
                if self.broke is not None:
                    return self._out(time_s, self.state, "움직임 뒤 복귀 중", held[best])
            timeout = c.apnea_timeout_s
            if self.state == "무호흡" and held[best] < 0:
                timeout += c.stop_extension_s
            if self.state == "무호흡" and c.hold_stop and seen_line is not None:
                timeout = np.inf
            if self.state in ("무호흡", "판정불가") and time_s - self.since >= timeout:
                self.rate = None
                return self._enter(time_s, "모름", f"{self.state}가 오래 이어짐", held[best])
            return self._out(time_s, self.state, "호흡 후보 없음", held[best])

        # 호흡 중: 잡은 호흡수 자리의 후보
        if c.move_clear and clear_line is not None:
            here = np.abs(rate - self.rate) <= c.near_rpm
            sharp = cands[:, C_MAX] >= clear_line
            if not (here & sharp).any():
                other = np.flatnonzero(~here & sharp & (tail >= c.tail_min) & (s >= c.enter))
                if len(other):
                    self.rate, self.lost = float(rate[other[np.argmax(s[other])]]), 0
        near = np.flatnonzero(np.abs(rate - self.rate) <= c.near_rpm)
        tracked = int(near[np.argmax(s[near])]) if len(near) else None
        # 이 창에서 멈춤을 판정할 수 있는가: 잡은 숨이 창 앞부분에서 자기 자신과 겹치는 정도(c_max)로 세 단계
        corr = cands[tracked, C_MAX] if tracked is not None else np.nan
        level = "또렷함" if corr >= c.clear_corr else "중간" if corr >= c.mid_corr else "흐림"
        clear = level == "또렷함"
        if tracked is None:
            alive, need = False, c.lost_ticks
        elif level == "또렷함":
            alive, need = tail[tracked] >= c.tail_min, c.lost_ticks
        elif level == "중간":
            alive, need = tail[tracked] >= c.mid_tail, c.mid_lost_ticks
        else:
            visible = end_visible is None or end_visible[tracked]
            alive, need = visible and s[tracked] >= c.stay, c.lost_ticks
        if not alive:
            # 호흡수가 바뀌었을 수 있다: 다른 자리에 호흡 점수가 enter 이상이고 창 끝에서도 이어지는 후보가 있으면 그쪽으로 옮긴다
            other = np.flatnonzero((s >= c.enter) & (tail >= c.tail_min)) if c.switch else np.empty(0, int)
            if len(other):
                tracked, alive = int(other[np.argmax(s[other])]), True
            elif c.switch and held[best] >= 0 and tail[best] >= c.tail_min and abs(rate[best] - self.rate) > c.near_rpm:
                tracked, alive = best, True
        if seen_line is not None:
            at = tracked if tracked is not None else None
            self.seen.append(bool(at is not None and cands[at, SO] >= seen_line[at]))
        if alive:
            self.lost = 0
            self.rate = float(rate[tracked])
            if np.isfinite(cands[tracked, C_MAX]):
                self.ref = (self.rate, float(cands[tracked, C_MAX]))
            return self._out(time_s, "호흡", level, held[best])
        self.lost += 1
        if self.lost < need:
            return self._out(time_s, "호흡", "끊김을 세는 중", held[best])
        weak = seen_line is not None and c.seen_share is not None and np.mean(self.seen) < c.seen_share
        if self.prior_stop and weak:
            self.prior_stop = False
            return self._enter(time_s, "무호흡", "약한 후보가 꺼져 확인한 멈춤으로 돌아감", held[best])
        self.prior_stop = False
        if tracked is not None and level != "흐림":
            if weak:
                return self._enter(time_s, "판정불가", "약하게 따라가던 호흡이 꺼짐", held[best])
            return self._enter(time_s, "무호흡", f"{level} 숨이 창 끝에서 끊김", held[best])
        return self._enter(time_s, "판정불가", "신호가 약해짐", held[best])

    def _means(self, rate, s):
        """[h-1, 후보] = 같은 호흡수 자리의 점수를 이번까지 h번 갱신에 걸쳐 평균한 값. 그 자리에 후보가 없던 갱신은 floor."""
        c = self.config
        longest = max(h for h, _ in c.routes)
        rows = [s]
        for back in range(1, longest):
            if back > len(self.past):
                rows.append(np.full(len(s), c.floor))
                continue
            t, r, v = self.past[-back]
            near = np.abs(r[None, :] - rate[:, None]) <= c.near_rpm
            rows.append(np.where(near.any(axis=1), np.where(near, v[None, :], -np.inf).max(axis=1), c.floor))
        return np.cumsum(rows, axis=0) / np.arange(1, longest + 1)[:, None]

    def _enter(self, time_s, state, why, score=np.nan):
        if state != self.state:
            self.state, self.since = state, time_s
        return self._out(time_s, state, why, score)

    def _out(self, time_s, state, why, score=np.nan):
        return Tick(time_s, "움직임" if why == "움직임" else state, why, self.rate if self.rate is not None and state == "호흡" else np.nan, float(score))


STRONG = ("또렷함", "중간", "호흡 후보가 이어짐")


class Fuser:
    """링크마다의 판정을 하나로 합친다.

    1. 한 링크라도 숨이 이어지는 것을 또렷하게 보면(이유가 STRONG) 호흡. 숨은 링크마다 보이는 날이 다르다.
    2. 아니면, 어느 링크가 무호흡이면 무호흡. 단 다른 링크가 흐리게 호흡을 잡고 있을 때는
       그 무호흡이 시작된 지 window_s 안일 때만이다. 그 동안은 흐린 링크의 창에 멈추기 전 숨이 남아 있어서 따로 본 증거가 아니다.
    3. 아니면 흐린 호흡 > 움직임 > 판정불가 > 모름.
    """

    def __init__(self, window_s=60.0):
        self.window_s = window_s
        self.apnea_since = {}

    def feed(self, time_s, links, clear=None):
        """links = {링크 이름: (상태, 이유)}. (상태, 그 상태를 낸 링크)를 돌려준다.

        clear = {링크 이름: 잡은 숨이 잡음 선 위인가}를 주면, 선 위인 호흡만 다른 링크의 확인한 무호흡을 이긴다.
        선 아래인 호흡은 무호흡이 오래됐어도 이기지 못한다.
        """
        for name in self.apnea_since.keys() - links.keys():
            del self.apnea_since[name]
        for name, (state, why) in links.items():
            if state != "무호흡":
                self.apnea_since.pop(name, None)
            else:
                self.apnea_since.setdefault(name, time_s)
        strong = [n for n, (s, w) in links.items() if s == "호흡" and w in STRONG]
        weak = [n for n, (s, w) in links.items() if s == "호흡" and w not in STRONG]
        if clear is not None and self.apnea_since:
            weak += [n for n in strong if not clear[n]]
            strong = [n for n in strong if clear[n]]
        if strong:
            return "호흡", strong[0]
        fresh = [n for n, t in self.apnea_since.items() if time_s - t < self.window_s]
        if fresh or (self.apnea_since and (not weak or clear is not None)):
            return "무호흡", (fresh or list(self.apnea_since))[0]
        if weak:
            return "호흡", weak[0]
        for state in ("움직임", "판정불가", "모름"):
            for n, (s, w) in links.items():
                if s == state:
                    return state, n
        return "모름", next(iter(links))
