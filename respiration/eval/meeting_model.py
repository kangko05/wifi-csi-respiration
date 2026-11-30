"""회의실 후보 모델을 날짜별로 분리해 검증한다.

    python eval/meeting_model.py CACHE_DIR PREDICTIONS [--export MODEL.json]

CACHE_DIR은 meeting_cache.py로 만든 링크별 npz다. 같은 날짜의 두 링크와 모든
세션을 함께 제외하고, 빠진 날짜의 모든 갱신을 실시간 판정기로 재생한다.
검증용 무게는 PREDICTIONS/models/YYYYMMDD.json에 남긴다. --export 모델은
모든 날짜를 사용하므로 검증 기록을 만드는 데 쓰지 않는다.
"""
import argparse
import csv
import dataclasses
import json
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

import common
import combine
import features
import meeting_judge as meeting
import score


@dataclasses.dataclass
class Recording:
    name: str
    times: np.ndarray
    skipped: np.ndarray
    quality: np.ndarray
    tick: np.ndarray
    cands: np.ndarray
    bounds: np.ndarray
    label: np.ndarray
    quiet: np.ndarray
    stopped_rate: np.ndarray

    @property
    def session(self):
        return self.name.rsplit(".", 1)[0]


def load(path, truth):
    with np.load(path) as d:
        if tuple(d["cand_names"]) != meeting.COLUMNS or tuple(d["quality_names"]) != features.QUALITY:
            raise ValueError(f"{path}: 후보 특징 형식이 다름")
        t, skipped, q, tick, c = (d[k] for k in ("t", "skipped", "quality", "tick", "cand"))
    if not len(t) or not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
        raise ValueError(f"{path}: 갱신 시각 오류")
    if (tick.ndim != 1 or tick.dtype.kind not in "ui" or skipped.shape != t.shape or q.shape != (len(t), len(features.QUALITY))
            or c.shape != (len(tick), len(meeting.COLUMNS))
            or np.any(np.diff(tick) < 0) or np.any((tick < 0) | (tick >= len(t)))):
        raise ValueError(f"{path}: 갱신 또는 후보 배열 오류")

    # 경계에 섞인 창, 겹치는 서로 다른 참값, 움직임·멈춤*은 학습에서 뺀다.
    state = np.full(len(t), "", dtype=object)
    rpm = np.full(len(t), np.nan)
    ambiguous = np.zeros(len(t), dtype=bool)
    for a, b, kind, rate, *_ in truth:
        inside = (t - 60 >= a) & (t < b)
        number = float(rate) if rate else np.nan
        state[inside], rpm[inside] = kind, number
    for a, b, kind, rate, *_ in truth:
        overlaps = (t >= a) & (t - 60 < b)
        same_rate = np.isclose(rpm, float(rate) if rate else np.nan, equal_nan=True)
        ambiguous |= overlaps & (state != "") & ((state != kind) | ~same_rate)
    state[ambiguous | skipped] = ""
    quiet = np.isin(state, ("빈방", "멈춤"))
    known = (state[tick] == "숨") & np.isfinite(rpm[tick])
    r = c[:, 0]
    target = rpm[tick]
    hit = known & (np.abs(r - target) <= 1.5)
    harmonic = (np.abs(r - 2 * target) <= 2) | (np.abs(r - target / 2) <= 1.5) | (np.abs(r - 3 * target) <= 3)
    label = np.full(len(c), -1, dtype=np.int8)
    label[quiet[tick] | (known & ~harmonic & ~hit)] = 0
    label[hit] = 1
    # 멈춘 지 10~60초인 창에서 직전 인형 주기의 후보가 남아 있으면,
    # 창 끝 파형을 배우는 데 쓸 수 있다. 구간이 겹쳐 실제 상태가 모호하면 제외한다.
    stopped = np.zeros(len(c), dtype=bool)
    for a, b, kind, *_ in truth:
        if kind != "멈춤":
            continue
        previous = {rpm for lo, hi, st, rpm, *_ in truth if st == "숨" and rpm and lo < a and abs(hi - a) <= 1}
        if len(previous) != 1:
            continue
        inside = (t >= a + 10) & (t < min(b, a + 60)) & ~skipped
        for lo, hi, st, *_ in truth:
            if st != kind:
                inside &= ~((t >= lo) & (t < hi))
        stopped |= inside[tick] & (np.abs(r - previous.pop()) <= 1.5)
    bounds = np.searchsorted(tick, np.arange(len(t) + 1))
    return Recording(path.stem, t, skipped, q, tick, c, bounds, label, quiet, stopped)


def regression(x, y, names):
    if len(np.unique(y)) != 2:
        raise ValueError("학습에 호흡 예시와 음성 예시가 모두 필요함")
    low = np.where(np.isfinite(x), x, np.inf).min(axis=0)
    high = np.where(np.isfinite(x), x, -np.inf).max(axis=0)
    valid = high > low
    if not valid.any():
        raise ValueError("학습 표에 변화하는 특징이 없음")
    use = [name for name, keep in zip(names, valid) if keep]
    mu, sd, w, b = combine.fit(x[:, valid], y)
    return meeting.Regression(use, mu.tolist(), sd.tolist(), w.tolist(), float(b))


def fit_evidence(records, names):
    x = np.concatenate([meeting.predictors(d.cands[d.label >= 0], names) for d in records])
    y = np.concatenate([d.label[d.label >= 0] for d in records])
    candidate = regression(x, y, names)
    end_names = [name for name in meeting.END_FEATURES if name in names]
    endpoint, continuing = [], []
    maxima, medians = [], []
    for d in records:
        active = d.label == 1
        selected = active | d.stopped_rate
        endpoint.append(meeting.predictors(d.cands[selected], end_names))
        continuing.append(active[selected])
        raw = candidate.score(d.cands)
        for i in np.flatnonzero(d.quiet):
            scores = raw[d.bounds[i]:d.bounds[i + 1]]
            if len(scores) >= 2:
                median = np.median(scores)
                medians.append(median)
                maxima.append(scores.max() - median)
    end = regression(np.concatenate(endpoint), np.concatenate(continuing), end_names)
    if not maxima:
        raise ValueError("진입선 학습에는 후보가 둘 이상인 멈춤·빈방 갱신이 필요함")
    background = float(np.median(medians))
    line = float(np.percentile(maxima, 95)) + background
    return meeting.Evidence(candidate, end, line, background)


def fit(records, names):
    wave_names = [name for name in names if name in meeting.waveform.COLUMNS]
    separate = bool(set(wave_names).intersection(meeting.END_FEATURES)) and len(wave_names) < len(names)
    waveform = fit_evidence(records, wave_names) if separate else None
    return meeting.Model(fit_evidence(records, names), waveform, [d.name for d in records])


def evaluate(session, records, model, output):
    times = records[0].times
    if any(not np.array_equal(r.times, times) for r in records):
        raise ValueError(f"{session}: 링크별 갱신 시각이 달라 meeting_cache.py로 다시 만들어야 함")
    links = {r.name.rsplit(".", 1)[1]: r for r in records}
    joint = meeting.System(model, links)
    single = {name: meeting.System(model, [name]) for name in links}
    with ExitStack() as files:
        writers = {}
        for name in [*links, "both"]:
            path = output / f"{session}.{name}.tsv"
            handle = files.enter_context(path.open("w", encoding="utf-8", newline=""))
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(("time_s", "state", "why", "rate_per_min", "score", "link"))
            writers[name] = writer
        for i, t in enumerate(times):
            observations = {name: (d.quality[i], d.cands[d.bounds[i]:d.bounds[i + 1]], d.skipped[i])
                            for name, d in links.items()}
            state, name, ticks = joint.decide(observations, t)
            pick = ticks[name]
            writers["both"].writerow((t, state, pick.why, pick.rate_per_min, pick.score, name))
            for name, detector in single.items():
                state, _, ticks = detector.decide({name: observations[name]}, t)
                pick = ticks[name]
                writers[name].writerow((t, state, pick.why, pick.rate_per_min, pick.score, name))


def save_model(model, path):
    text = json.dumps(dataclasses.asdict(model), ensure_ascii=False, indent=2, allow_nan=False)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        tmp.write(text + "\n")
    Path(tmp.name).replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cache", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--export", type=Path)
    p.add_argument("--features", choices=("all", "original", "wave"), default="all", help="날짜 분리 특징군 대조")
    p.add_argument("--without", choices=meeting.COLUMNS[1:], action="append", default=[],
                   help="지정한 후보 특징을 제외하고 같은 날짜 분리로 대조한다")
    args = p.parse_args()
    truth = score.load_truth()
    sessions = defaultdict(list)
    for path in sorted(args.cache.glob("*.npz")):
        if path.name.endswith(".tmp.npz"):
            continue
        s = path.stem.rsplit(".", 1)[0]
        if s not in truth:
            raise ValueError(f"{path}: 참값 표에 없는 세션")
        sessions[s].append(load(path, truth[s]))
    dates = sorted({s[:8] for s in sessions})
    if len(dates) < 2:
        p.error("날짜가 다른 회의실 녹화가 둘 이상 필요함")
    args.output.mkdir(parents=True, exist_ok=True)
    names = {"all": meeting.COLUMNS[1:], "original": features.CAND[1:], "wave": meeting.waveform.COLUMNS}[args.features]
    names = [name for name in names if name not in args.without]
    if not set(names).intersection(meeting.END_FEATURES):
        p.error("창 끝을 검증할 특징이 하나 이상 필요함")
    fold_models = args.output / "models"
    fold_models.mkdir(exist_ok=True)
    for date in dates:
        others = [r for s, records in sessions.items() if s[:8] != date for r in records]
        model = fit(others, names)
        save_model(model, fold_models / f"{date}.json")
        for s, records in sessions.items():
            if s.startswith(date):
                evaluate(s, records, model, args.output)
                print(f"{s}  {len(records[0].times)}회  학습 {len(others)}개 링크  진입선 {model.evidence.line:.3f}", flush=True)
    if args.export:
        model = fit([r for group in sessions.values() for r in group], names)
        save_model(model, args.export)


if __name__ == "__main__":
    main()
