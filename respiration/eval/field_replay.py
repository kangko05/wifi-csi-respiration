"""회의실에서 학습한 모델을 집 인형과 침실 숨참기 녹화의 고정 구간에서 검증한다."""
import argparse
import csv
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import common
import hourly
import live2
import meeting_score
import numpy as np
import score

HOME = "20261120_100956_home_doll"
PERSON = "20261019_192030_night-20261019"


def interval(session, truth):
    if session == HOME:
        start = truth[0][0] - 90
        return start, start + 5400
    holds = [(a, b) for a, b, label, *_ in truth if label == "멈춤"]
    return min(a for a, _ in holds) - 120, max(b for _, b in holds) + 120


def replay(session, start, end, raw, model, dest):
    sources = {}
    for name in ("r1n2", "r2n2"):
        path = raw / f"{session}.{name}"
        host = np.load(path / "host_time_ns.npy", mmap_mode="r")
        lo, hi = host.searchsorted(np.array([start * 1e9, end * 1e9], dtype=host.dtype))
        if lo == hi:
            raise ValueError(f"{session}.{name}: 검증 구간에 패킷이 없습니다")
        sources[name] = common.batches(path, lo=lo, hi=hi)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        pending = Path(tmp) / dest.name
        with pending.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output, delimiter="\t")
            writer.writerow(["time_s", "state"])

            def save(time_s, state, link, ticks, elapsed_ms):
                writer.writerow([time_s, state])

            live2.run(sources, save, meeting_model=model)
        pending.replace(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--model", type=Path, default=common.REPO / "model.meeting.json")
    parser.add_argument("--raw", type=Path, default=common.RAW)
    parser.add_argument("--score-only", action="store_true", help="이미 생성한 고정 구간의 판정 TSV를 채점한다")
    args = parser.parse_args()
    truth = score.load_truth()
    args.directory.mkdir(parents=True, exist_ok=True)
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(hourly.HEADER)
    for session in (HOME, PERSON):
        start, end = interval(session, truth[session])
        dest = args.directory / f"{session}.both.tsv"
        if not args.score_only:
            replay(session, start, end, args.raw, args.model, dest)
        times, states = meeting_score.load_output(dest)
        if not len(times) or times[0] > start + 2 * live2.UPDATE_S or times[-1] < end - 2 * live2.UPDATE_S:
            raise ValueError(f"{dest}: 지정한 구간의 양 끝까지 재생한 기록이 필요합니다")
        for scope in (("전체", "침실") if session == PERSON else ("전체",)):
            rows = [(max(start, a), min(end, b), *r) for a, b, *r in truth[session]
                    if b > start and a < end and (scope == "전체" or r[2] == "person/bedroom")]
            counts = hourly.measure(rows, times, states)
            hourly.write_rows(writer, f"{session}/{scope}", counts)
            events = meeting_score.stop_events(rows, times, states)
            print(f"{session}/{scope} 40초 이내 {sum(e.delay <= 40 for e in events)}/{len(events)}", file=sys.stderr)


if __name__ == "__main__":
    main()
