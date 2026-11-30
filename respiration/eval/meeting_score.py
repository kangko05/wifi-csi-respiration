"""회의실 판정을 같은 5초 격자와 참값으로 비교한다.

    python eval/meeting_score.py /tmp/meeting-predictions [세션 ...]
    python eval/meeting_score.py old --stream r1n2

각 격자 시각에 마지막 출력을 쓴다. TSV는 5초, demo-ui의 원본(5~10초 갱신)은 10초 뒤 만료한다. 참값 구간 시작 직후도 센다.
멈춤 사건은 숨 직후 시작된 10초 이상의 멈춤이다. 직전 출력이 호흡이어야 하고,
구간 안에서 실제로 출력한 첫 무호흡 시각으로 지연을 잰다. 누락·판정불가도 분모에 남는다.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import numpy as np

import common
import labels
import score

STEP = 5.0
MISSING = "출력없음"
STATES = ("호흡", "무호흡", "움직임", "판정불가", "모름")


class StopEvent(NamedTuple):
    start: float
    end: float
    delay: float
    reason: str


def load_output(path):
    with path.open(encoding="utf-8") as source:
        if path.suffix == ".jsonl":
            rows = [json.loads(line) for line in source if line.strip()]
            times = np.array([float(row["time"]) for row in rows])
            names = {"BREATHING": "호흡", "APNEA": "무호흡"}
            states = np.array([names.get(row["state"], "모름") for row in rows], dtype=str)
        else:
            rows = list(csv.DictReader(source, delimiter="\t"))
            times = np.array([float(row["time_s"]) for row in rows])
            states = np.array([row["state"] for row in rows], dtype=str)
    if not np.all(np.isfinite(times)) or np.any(np.diff(times) <= 0):
        raise ValueError(f"{path}: 시각이 유한하고 증가해야 함")
    if set(states) - set(STATES):
        raise ValueError(f"{path}: 알 수 없는 상태 {set(states) - set(STATES)}")
    return times, states


def timeline(session, truth, feature_dir):
    starts = [row[0] for row in truth]
    ends = [row[1] for row in truth]
    for link in ("r1n2", "r2n2"):
        path = feature_dir / f"{session}.{link}.npz"
        if path.exists():
            with np.load(path) as data:
                ticks = data["t"]
                if len(ticks):
                    starts.append(ticks[0])
                    ends.append(ticks[-1])
    grid = STEP * np.arange(np.ceil(min(starts) / STEP), np.floor(max(ends) / STEP) + 1)
    target = np.full(len(grid), "미표기", dtype=object)
    for start, end, label, *_ in truth:
        inside = (grid >= start) & (grid < end)
        conflict = inside & (target != "미표기") & (target != label)
        target[inside] = label
        target[conflict] = "참값중복"
    return grid, target


def score_output(grid, target, truth, times, states, cadence=STEP):
    output = np.full(len(grid), MISSING, dtype=object)
    if len(times):
        index = np.searchsorted(times, grid, side="right") - 1
        fresh = (index >= 0) & (grid - times[index] < cadence)
        output[fresh] = states[index[fresh]]
    return Counter(zip(target, output)), stop_events(truth, times, states, cadence)


def stop_events(truth, times, states, cadence=STEP):
    events = []
    for start, end, label, *_ in truth:
        if label != "멈춤" or end - start < 10:
            continue
        # 마커와 손표 시각은 서로 1초 이내에서 반올림될 수 있다.
        if not any(st == "숨" and a < start and abs(b - start) <= 1 for a, b, st, *_ in truth):
            continue
        idx, stop = times.searchsorted([start, end])
        hits = times[idx:stop][states[idx:stop] == "무호흡"]
        for a, b, other, *_ in truth:
            if other != "멈춤" and a < end and b > start:
                hits = hits[(hits < a) | (hits >= b)]
        delay = np.nan
        if not idx or start - times[idx - 1] > cadence:
            why = "직전 출력 없음"
        elif states[idx - 1] != "호흡":
            why = f"직전 {states[idx - 1]}"
        elif stop == idx:
            why = "구간 내 출력 없음"
        elif not len(hits):
            why = "구간 내 무호흡 없음"
        else:
            delay, why = hits[0] - start, "검출"
        events.append(StopEvent(start, end, delay, why))
    return events


def display(session, name, counts, events, show_events):
    print(f"{session}  {name}  전체 {sum(counts.values())}갱신")
    for label in sorted({label for label, _ in counts}):
        cells = [counts[label, s] for s in (*STATES, MISSING)]
        print(f"  {label}: " + " ".join(f"{s} {n}" for s, n in zip((*STATES, MISSING), cells)))
    if show_events:
        for e in events:
            hit = f"첫 출력 {e.start + e.delay:.3f}, {e.delay:.1f}초" if np.isfinite(e.delay) else e.reason
            print(f"  사건 [{e.start:.3f}, {e.end:.3f}) {hit}")
    ok = [e.delay for e in events if np.isfinite(e.delay)]
    latency = f"중앙 {np.median(ok):.1f}초 최대 {max(ok):.1f}초" if len(ok) else ""
    print(f"  멈춤 검출 {len(ok)}/{len(events)}, 미검출 {len(events)-len(ok)}, 40초 이내 {sum(d <= 40 for d in ok)}/{len(events)} {latency}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("predictions", type=Path, help="판정 TSV 폴더. 상대 경로는 캐시 기준")
    p.add_argument("sessions", nargs="*")
    p.add_argument("--stream", default="both")
    p.add_argument("--cache", type=Path, default=common.OUT / "feat", help="전체 갱신 시각이 있는 후보 표 폴더")
    p.add_argument("--baseline", type=Path, default=Path("demo-ui"))
    p.add_argument("--baseline-replays", type=Path, help="추가 demo-ui 재생 기록 폴더 (<세션>/ticks.jsonl)")
    p.add_argument("--events", action="store_true", help="멈춤별 참값 시각, 검출 시각 또는 미검출 사유")
    args = p.parse_args()
    truth = score.load_truth()
    sessions = args.sessions or [s for s in labels.FIT if "home" not in s and "night" not in s]
    totals = [(Counter(), []), (Counter(), [])]
    paired = 0
    for s in sessions:
        if not truth.get(s):
            p.error(f"{s}: 참값 구간이 없음")
        grid, target = timeline(s, truth[s], args.cache)
        baseline_path = common.OUT / args.baseline / f"{s}.r1n2.tsv"
        if args.baseline == Path("demo-ui"):
            # 원본에서 전환 시각을 읽으면 5초 TSV 재격자화로 생기는 지연을 피할 수 있다.
            raw = Path("/mnt/tank/wifi-csi/recordings") / s / "ticks.jsonl"
            replay = common.OUT / "demo-ui-src" / s / "ticks.jsonl"
            sources = [raw, replay]
            if args.baseline_replays:
                sources.append(args.baseline_replays / s / "ticks.jsonl")
            baseline_path = next((p for p in sources if p.is_file()), baseline_path)
        paths = (baseline_path, common.OUT / args.predictions / f"{s}.{args.stream}.tsv")
        matched = all(path.is_file() for path in paths)
        paired += matched
        names = (f"{args.baseline.name}/r1n2", f"{args.predictions.name}/{args.stream}")
        for path, name, (all_counts, all_events) in zip(paths, names, totals):
            if not path.is_file():
                print(f"{s}  {name}  기록 없음 (비교 불가)")
                continue
            cadence = 10.0 if path.suffix == ".jsonl" else STEP
            counts, events = score_output(grid, target, truth[s], *load_output(path), cadence)
            display(s, f"{name} ({path.suffix[1:]})", counts, events, args.events)
            if matched:
                all_counts.update(counts)
                all_events.extend(events)
    if paired:
        for name, (counts, events) in zip(names, totals):
            display(f"공통 녹화 {paired}개 합계", name, counts, events, False)


if __name__ == "__main__":
    main()
