"""Rehearsal report: per segment of a recording, did the path carry the Breathing line, and how did
the link look (AGC, RSSI, rate, frozen CSI).

usage: segment_report.py SESSION [--source ari2|frames] [--room 1] [--node 1]
                         [--baseline-file F | --baseline HH:MM:SS-HH:MM:SS]
                         [--segment NAME=HH:MM:SS-HH:MM:SS ...] [--band 10 20] [--tz +09:00]

Without --segment the segments run from each marker of markers.txt to the next one, so marking
"인형 켬", "멈춤", "재개", "사람 접근" during the rehearsal is enough. Without a baseline option
the Quiet baseline comes from the 기준선 시작/끝 markers; with no baseline at all the table keeps
the link columns and the raw scores (no line%). Run from the repository root.

Reading the table: `line%` is the judge's line (score above the threshold with the peak inside the
band), `score%` drops the peak condition, `motion%` is the share of windows the judge would gate
as motion. `agc` and `rssi` are medians over the segment's records; AGC 5-6 went with no line on
the case link (10-16, 10-19) and AGC 12 with a line (10-26). `frozen` counts frames inside runs of
bit-identical CSI at least `frozen_frames` long; the judge drops those as input loss.
"""

from __future__ import annotations

import argparse
import datetime as dt
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from breathing import CsiRecord, JudgeConfig, QuietBaseline, read_ari2_recording, read_frames_recording
from breathing.markers import BASELINE_END, BASELINE_START, read_markers
from breathing.scoring import WindowScore, window_scores


@dataclass(frozen=True)
class Segment:
    name: str
    start: float  # unix seconds
    end: float


def clock_on(anchor: float, tz: dt.timezone):
    """HH:MM:SS -> unix seconds on the day of `anchor` in `tz`."""
    day = dt.datetime.fromtimestamp(anchor, tz).date()

    def clock(hms: str) -> float:
        return dt.datetime.combine(day, dt.time.fromisoformat(hms), tz).timestamp()

    return clock


def interval(text: str, clock) -> tuple[float, float]:
    first, last = text.split("-")
    return clock(first), clock(last)


def segments_from_markers(session: Path, end_of_recording: float) -> list[Segment]:
    markers = sorted(read_markers(session), key=lambda m: m.time)
    out = []

    for i, marker in enumerate(markers):
        next_time = markers[i + 1].time if i + 1 < len(markers) else end_of_recording
        out.append(Segment(marker.text, marker.time, next_time))

    return out


def baseline_interval_from_markers(session: Path) -> tuple[float, float] | None:
    markers = read_markers(session)
    starts = [m.time for m in markers if m.has_label(BASELINE_START)]
    ends = [m.time for m in markers if m.has_label(BASELINE_END)]

    if not starts or not ends:
        return None

    return starts[0], min(e for e in ends if e > starts[0])


def frozen_frames(records: list[CsiRecord], min_run: int) -> int:
    """Frames inside runs of identical CSI at least `min_run` long."""
    total = 0
    run = 1

    for i in range(1, len(records) + 1):
        same = i < len(records) and records[i].h.tobytes() == records[i - 1].h.tobytes()

        if same:
            run += 1
            continue

        if run >= min_run:
            total += run

        run = 1

    return total


def inside_windows(scores: list[WindowScore], segment: Segment, window_s: float) -> list[WindowScore]:
    return [s for s in scores if segment.start <= s.end - window_s and s.end <= segment.end]


def inside_records(records: list[CsiRecord], segment: Segment) -> list[CsiRecord]:
    return [r for r in records if segment.start <= r.time < segment.end]


def report_line(segment: Segment, records: list[CsiRecord], scores: list[WindowScore], quiet: QuietBaseline | None,
                config: JudgeConfig, tz: dt.timezone) -> str:
    low, high = config.breathing_band_rpm
    name = segment.name[:22]
    span = f"{dt.datetime.fromtimestamp(segment.start, tz):%H:%M:%S}-{dt.datetime.fromtimestamp(segment.end, tz):%H:%M:%S}"

    if not records:
        return f"  {name:<22} {span:<17} {'no records':>8}"

    duration = max(segment.end - segment.start, 1e-9)
    rate = len(records) / duration
    agc = statistics.median(r.gain[0] for r in records)
    rssi = statistics.median(r.rssi for r in records)
    frozen = frozen_frames(records, config.frozen_frames)
    link = f"{len(records):>8} {rate:>6.0f} {agc:>5.0f} {rssi:>6.0f} {frozen:>7}"

    if not scores:
        return f"  {name:<22} {span:<17} {link} {0:>7}"

    if quiet is None:
        peak = statistics.median(s.peak_rpm for s in scores)
        windows = (f"{len(scores):>7} {'-':>6} {'-':>7} {'-':>8} {statistics.median(s.score for s in scores):>9.2f} "
                   f"{max(s.score for s in scores):>9.2f} {peak:>9.1f}")
        return f"  {name:<22} {span:<17} {link} {windows}"

    lines = [s for s in scores if s.score > quiet.threshold and low <= s.peak_rpm <= high]
    above = [s for s in scores if s.score > quiet.threshold]
    moving = [s for s in scores if s.motion > quiet.motion_threshold(config)]
    peak_source = lines or scores
    peak = statistics.median(s.peak_rpm for s in peak_source)
    windows = (f"{len(scores):>7} {100 * len(lines) / len(scores):>6.0f} {100 * len(above) / len(scores):>7.0f} "
               f"{100 * len(moving) / len(scores):>8.0f} {statistics.median(s.score for s in scores):>9.2f} "
               f"{max(s.score for s in scores):>9.2f} {peak:>9.1f}")
    return f"  {name:<22} {span:<17} {link} {windows}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session", type=Path)
    parser.add_argument("--source", choices=("ari2", "frames"), default="ari2")
    parser.add_argument("--room", type=int, default=1)
    parser.add_argument("--node", type=int, default=1, help="1 case link (default), 2 Main path")
    parser.add_argument("--baseline-file", type=Path)
    parser.add_argument("--baseline", metavar="HH:MM:SS-HH:MM:SS")
    parser.add_argument("--segment", action="append", default=[], metavar="NAME=HH:MM:SS-HH:MM:SS")
    parser.add_argument("--band", type=float, nargs=2, default=(10.0, 20.0), metavar=("LOW", "HIGH"))
    parser.add_argument("--tz", default="+09:00")
    args = parser.parse_args(argv)

    tz = dt.timezone(dt.timedelta(hours=int(args.tz[:3]), minutes=int(args.tz[0] + args.tz[4:6])))
    config = JudgeConfig(breathing_band_rpm=tuple(args.band))

    if args.source == "ari2":
        records = list(read_ari2_recording(args.session, args.room, args.node))
    else:
        records = list(read_frames_recording(args.session))

    if not records:
        print("no records", file=sys.stderr)
        return 2

    clock = clock_on(records[0].time, tz)

    if args.baseline_file is not None:
        quiet = QuietBaseline.from_json(args.baseline_file.read_text(encoding="utf-8"))
        baseline_note = f"file {args.baseline_file}"
    else:
        span = interval(args.baseline, clock) if args.baseline else baseline_interval_from_markers(args.session)

        if span is None:
            quiet = None
            baseline_note = "none (no --baseline-file, --baseline, or 기준선 시작/끝 markers): link columns and raw scores only"
        else:
            quiet = QuietBaseline.from_records((r for r in records if span[0] <= r.time < span[1]), config)
            baseline_note = f"{dt.datetime.fromtimestamp(span[0], tz):%H:%M:%S}-{dt.datetime.fromtimestamp(span[1], tz):%H:%M:%S}"

    if args.segment:
        segments = []

        for text in args.segment:
            name, _, span_text = text.partition("=")
            start, end = interval(span_text, clock)
            segments.append(Segment(name, start, end))
    else:
        segments = segments_from_markers(args.session, records[-1].time)

    if not segments:
        segments = [Segment("whole recording", records[0].time, records[-1].time)]

    scores = list(window_scores(records, config))
    duration_min = (records[-1].time - records[0].time) / 60.0

    print(f"{args.session.name}: {len(records)} records, {duration_min:.1f} min, "
          f"{dt.datetime.fromtimestamp(records[0].time, tz):%H:%M:%S}-{dt.datetime.fromtimestamp(records[-1].time, tz):%H:%M:%S}, "
          f"frozen frames {frozen_frames(records, config.frozen_frames)}")
    if quiet is None:
        print(f"baseline {baseline_note}")
    else:
        print(f"baseline {baseline_note}: threshold {quiet.threshold:.2f} (median {quiet.median:.2f}, MAD {quiet.mad:.2f}, "
              f"{len(quiet.scores)} windows, {len(quiet.excluded)} excluded)")
    print(f"band {config.breathing_band_rpm[0]:g}-{config.breathing_band_rpm[1]:g}/min, window {config.window_s:.0f} s, "
          f"line = score > threshold and peak in band")
    print()
    print(f"  {'segment':<22} {'span':<17} {'records':>8} {'pkt/s':>6} {'agc':>5} {'rssi':>6} {'frozen':>7} "
          f"{'windows':>7} {'line%':>6} {'score%':>7} {'motion%':>8} {'score med':>9} {'score max':>9} {'peak rpm':>9}")

    for segment in segments:
        print(report_line(segment, inside_records(records, segment), inside_windows(scores, segment, config.window_s),
                          quiet, config, tz))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
