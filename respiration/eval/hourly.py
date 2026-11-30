"""참값 구간에서 연속 오판 사건, 노출 시간, 40초 이내 멈춤 검출을 센다.

python eval/hourly.py PREDICTIONS [SESSION ...] [--stream both]
기본은 회의실 검증 목록 전체다. 누락된 예측 파일은 오류로 처리한다.
"""
import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import labels
import meeting_score as ms
import score

WRONG = {"숨": ("무호흡",), "멈춤": ("호흡",), "빈방": ("호흡", "무호흡")}

HEADER = ["녹화", "참값", "표기시간_h", "거짓호흡진입", "거짓무호흡진입", "새오경보", "새오경보/h", "오판구간", "구간/h", "오판_분", "확정출력_%", "정답시간_%"]


def measure(truth, times, states, cadence=ms.STEP):
    # 참값의 시작·끝, 출력 변경, 출력 만료 시각에서만 상태가 바뀐다.
    changes = defaultdict(Counter)
    for start, end, label, *_ in truth:
        changes[start][label] += 1
        changes[end][label] -= 1
    edges = np.unique(np.concatenate((list(changes), times, times + cadence)))
    starts = edges[:-1]
    output = np.full(len(starts), ms.MISSING, dtype=object)
    if len(times):
        index = times.searchsorted(starts, side="right") - 1
        fresh = (index >= 0) & (starts - times[index] < cadence)
        output[fresh] = states[index[fresh]]
    totals = Counter()
    active = Counter()
    previous_error = None
    previous_state = ms.MISSING
    for t, duration, state in zip(starts, np.diff(edges), output):
        if t in changes:
            active.update(changes[t])
            active = +active
        label = next(iter(active)) if len(active) == 1 else None
        error = None
        if label in WRONG or label == "움직임":
            totals[label, "seconds"] += duration
            if state in ("호흡", "무호흡"):
                totals[label, "called"] += duration
            if state in WRONG.get(label, ()):
                error = (label, state)
                totals[label, "wrong"] += duration
                if state != previous_state:
                    totals[label, "alarms"] += 1
                    totals[label, state, "alarms"] += 1
                if error != previous_error:
                    totals[label, "episodes"] += 1
        previous_error = error
        previous_state = state
    return totals


def write_rows(writer, name, totals):
    for label in (*WRONG, "합계"):
        group = WRONG if label == "합계" else (label,)
        sec, called, wrong, episodes, alarms = (sum(totals[k, stat] for k in group)
                                        for stat in ("seconds", "called", "wrong", "episodes", "alarms"))
        hours = sec / 3600
        writer.writerow([name, label, f"{hours:.5f}",
                         sum(totals[k, "호흡", "alarms"] for k in group),
                         sum(totals[k, "무호흡", "alarms"] for k in group), alarms,
                         f"{alarms / hours:.3f}" if hours else "", episodes,
                         f"{episodes / hours:.3f}" if hours else "",
                         f"{wrong / 60:.2f}", f"{100 * called / sec:.1f}" if sec else "",
                         f"{100 * (called - wrong) / sec:.1f}" if sec and label in ("숨", "멈춤") else ""])


def evaluate(directory, sessions, stream, truth, writer=None):
    total = Counter()
    events = []
    for session in sessions:
        times, states = ms.load_output(directory / f"{session}.{stream}.tsv")
        if session not in truth:
            raise ValueError(f"{session}: 참값이 없습니다")
        intervals = truth[session]
        counts = measure(intervals, times, states)
        if writer:
            write_rows(writer, session, counts)
        total.update(counts)
        events.extend(ms.stop_events(intervals, times, states))
    if writer:
        write_rows(writer, "전체", total)
    return total, events


def release_checks(counts, events, reference_counts, reference_events, limit):
    reasons = []
    exposure = sum(counts[label, "seconds"] for label in WRONG)
    alarms = sum(counts[label, "alarms"] for label in WRONG)
    if not exposure or alarms * 3600 > limit * exposure:
        reasons.append("시간당 새 오경보 기준 미달")
    for label in WRONG:
        if not counts[label, "seconds"]:
            reasons.append(f"{label} 참값 없음")
            continue
        # 빈방에서 무호흡을 내도 사람의 멈춤을 확인한 것으로 채점하지 않는다.
        if counts[label, "wrong"] > reference_counts[label, "wrong"]:
            reasons.append(f"{label} 오판 시간 증가")
        if label != "빈방":
            correct = counts[label, "called"] - counts[label, "wrong"]
            reference = reference_counts[label, "called"] - reference_counts[label, "wrong"]
            if correct < reference:
                reasons.append(f"{label} 정답 시간 감소")
    if counts["움직임", "called"] > reference_counts["움직임", "called"]:
        reasons.append("움직임 중 호흡·무호흡 출력 시간 증가")
    if not events or not any(e.delay <= 40 for e in events):
        reasons.append("40초 안에 검출한 실제 멈춤 없음")
    elif sum(e.delay <= 40 for e in events) < sum(e.delay <= 40 for e in reference_events):
        reasons.append("40초 이내 멈춤 검출 감소")
    return reasons


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("sessions", nargs="*")
    p.add_argument("--stream", default="both")
    p.add_argument("--compare", type=Path, help="같은 녹화의 기준 예측과 실사용 기준을 검사한다")
    p.add_argument("--limit", type=float, default=1.0, help="비교 시 허용할 시간당 오경보")
    p.add_argument("--labels", choices=("field", "without-nov2", "historical"), default="field",
                   help="기본은 11/2의 전원 표기 및 11/24의 점검 대상 인형 구간을 제외한다")
    args = p.parse_args()
    if not np.isfinite(args.limit) or args.limit < 0:
        p.error("시간당 기준은 0 이상의 유한한 수여야 합니다")
    truth = score.load_truth()
    if args.labels != "historical":
        session = "20261102_121157_demo"
        truth[session] = [r for r in truth[session] if not (r[5] == "마커" and r[4].startswith("doll/켬"))]
    if args.labels == "field":
        session = "20261124_152733_meeting_doll"
        truth[session] = [r for r in truth[session] if not r[4].startswith("doll/")]
    sessions = args.sessions or labels.MEETING_SESSIONS
    if len(set(sessions)) != len(sessions):
        p.error("같은 녹화를 여러 번 셀 수 없습니다")
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(HEADER)
    total, events = evaluate(args.directory, sessions, args.stream, truth, writer)
    delays = np.array([s.delay for s in events])
    print(f"40초 이내 멈춤 {np.sum(delays <= 40)}/{len(events)}, 전체 검출 {np.isfinite(delays).sum()}/{len(events)}",
          file=sys.stderr)
    print(f"움직임 {total['움직임', 'seconds'] / 60:.2f}분 중 확정 출력 {total['움직임', 'called'] / 60:.2f}분", file=sys.stderr)
    if args.compare:
        baseline, old_events = evaluate(args.compare, sessions, args.stream, truth)
        failed = release_checks(total, events, baseline, old_events, args.limit)
        print(" / ".join(failed) if failed else "지정한 녹화에서 기준 충족", file=sys.stderr)
        return int(bool(failed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
