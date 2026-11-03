"""Replay the 11-02 and 11-03 meeting-room doll sessions under judge and baseline variants.

For one day it loads the calibration recording once, builds a Quiet baseline per clip option
(`baseline_clip` "all" / "band" / "off", plus "all" with keep ratio 0.9), replays the calibration
recording itself against each baseline (an empty room must never confirm BREATHING), then loads each
demo session once and runs every (baseline option, judge variant) pair, printing the accuracy row of
`tools/doll_truth.py` against the day's truth.

11-02 truth is the doll pattern from `tools/doll_truth.py` (A, B, C). 11-03 truth is the stop and
resume reports the user gave in chat, copied into the sessions' `markers.txt` on 11-03 14:30: report
times, so every edge is late by up to 30 s and the margins below are 30 s. Two stops' ends and one
resume were not reported and are taken from the doll program (150 s stops).

    python tools/variant_replay.py 1103
    python tools/variant_replay.py 1102
"""

import argparse
import datetime as dt
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from breathing.judge import Judge, State  # noqa: E402
from breathing.scoring import JudgeConfig, QuietBaseline, window_scores  # noqa: E402
from breathing.sources import read_ari2_recording  # noqa: E402
from doll_truth import HEADER, Interval, Truth, accuracy, row_text  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RECORDINGS = ROOT / "recordings"
TZ = dt.timezone(dt.timedelta(hours=9))
ROOM = 2
NODE = 2
BAND = (10.0, 20.0)
REPORT_MARGIN_S = 30.0  # 11-03 edges are chat report times


def clock(day: dt.date, hms: str) -> float:
    return dt.datetime.combine(day, dt.time.fromisoformat(hms), TZ).timestamp()


def spans(day: dt.date, pairs: list[tuple[str, str]]) -> tuple[Interval, ...]:
    return tuple(Interval(clock(day, a), clock(day, b)) for a, b in pairs)


DAY_1103 = dt.date(2026, 11, 3)
DAY_1102 = dt.date(2026, 11, 2)

# 11-03 11:44 session. Breathing 0 is the continuous 15/min stretch before stops were programmed
# (12:14:57 report). Stops: 12:34:39 report "just started"; 12:39:31 report "the stop had started"
# (start taken 12:39:15); 12:43:32 from "30 s into the stop" at 12:44:02, end from the 150 s program;
# 12:49:20 report; 12:54:05 from "70 s into the stop" at 12:55:15. Resumes are the "breathing started"
# reports. Breathing 5 ends when the program was changed again (13:06:45).
TRUTH_1144 = Truth(
    "11-03 11:44",
    spans(DAY_1103, [("11:45:00", "12:14:57"), ("12:37:09", "12:39:15"), ("12:41:32", "12:43:32"),
                     ("12:46:30", "12:49:20"), ("12:50:47", "12:54:05"), ("12:56:22", "13:06:45")]),
    spans(DAY_1103, [("12:34:39", "12:37:09"), ("12:39:15", "12:41:32"), ("12:43:32", "12:46:02"),
                     ("12:49:20", "12:50:47"), ("12:54:05", "12:56:22")]),
)

# 11-03 13:13 session. Stop 1 start 13:20:00 from "entry took 90 s" (13:22:22) after the 13:21:30 APNEA;
# its end and the resume were not reported (150 s program). Stop 2 start 13:25:55 from "50 s in" (13:26:45),
# "100 s" (13:27:37), "130 s" (13:28:15). Truth ends when the user entered the room (13:30:13).
TRUTH_1313 = Truth(
    "11-03 13:13",
    spans(DAY_1103, [("13:16:30", "13:19:30"), ("13:22:30", "13:25:55"), ("13:28:25", "13:30:00")]),
    spans(DAY_1103, [("13:20:00", "13:22:30"), ("13:25:55", "13:28:25")]),
)

DAYS = {
    "1103": {
        "calibration": ("20261103_113833_demo_calibrate", ("11:39:34", "11:42:34"), DAY_1103),
        "sessions": {"20261103_114420_demo": (TRUTH_1144,), "20261103_131355_demo": (TRUTH_1313,)},
        "margin": REPORT_MARGIN_S,
    },
    "1102": {
        "calibration": ("20261102_114337_demo_calibrate", ("11:44:38", "11:47:38"), DAY_1102),
        "sessions": {"20261102_121157_demo": None},  # filled from doll_truth below
        "margin": None,
    },
}

BASELINE_OPTIONS = {
    "clip all (현재)": {},
    "clip band": {"baseline_clip": "band"},
    "clip off": {"baseline_clip": "off"},
    "cover 1.1 (clip off)": {"baseline_clip": "off", "baseline_cover_ratio": 1.1},
}

JUDGE_VARIANTS = {
    "현재 (2/2, 20 s 게이트 3)": {},
    "봉우리 20 s": {"stop_peak_band": "step"},
    "봉우리 60 s": {"stop_peak_band": "full"},
    "멈춤 창 30 s": {"stop_window_s": 30.0},
    "60 s 게이트 6": {"gate_from_full_window": True},
    "게이트 없음": {"stop_pre_line_min": 0.0},
    "60 s 소실 2창 OR": {"stop_full_loss_windows": 2},
    "소실 2창 + 게이트 없음": {"stop_full_loss_windows": 2, "stop_pre_line_min": 0.0},
    "봉우리 60 s + 소실 2창 + 게이트 없음": {"stop_peak_band": "full", "stop_full_loss_windows": 2, "stop_pre_line_min": 0.0},
    "멈춤 창 30 s + 게이트 없음": {"stop_window_s": 30.0, "stop_pre_line_min": 0.0},
    "멈춤 창 30 s + 게이트 없음 + 봉우리 60 s": {"stop_window_s": 30.0, "stop_pre_line_min": 0.0, "stop_peak_band": "full"},
    "멈춤 창 30 s + 소실 2창": {"stop_window_s": 30.0, "stop_full_loss_windows": 2},
    "새 기본 (30 s, 게이트 없음, 빈방 종료 5분)": {},
    "새 기본 + 손실 3/3": {"stop_lost_steps": 3, "stop_window_steps": 3},
    "새 기본 + 손실 4/4": {"stop_lost_steps": 4, "stop_window_steps": 4},
    "새 기본, 빈방 종료 없음": {"no_line_exit_s": 0.0},
}

USB = Path("/run/media/kang/7EA3-A188/wifi-csi/recordings/meeting_313")

# Earlier meeting-room sessions (room 1 node 2). Their truth is weaker: 10-20 has one continuous doll stretch
# (11:36:18 on, 11:42:16 off) and one 3 min stretch (11:02:59 on, 11:06:20 stop then a person at 11:06:24);
# 10-21 has the doll on a 25-breath + 30 s stop program from 11:11:56 to 11:20:28 with no phase; 10-26 has the
# doll at 12/min with a 40 s stop every 30 breaths (190 s cycle) for 57 min, switched off and on with no marker.
WEAK_DAYS = {
    "1020": {
        "root": USB / "meeting_20261020",
        "room": 1, "node": 2,
        "calibration": ("20261020_104818_lab-20261020", ("11:17:01", "11:20:01"), dt.date(2026, 10, 20)),
        "session": "20261020_104818_lab-20261020",
        "breathing": [("11:03:30", "11:06:20"), ("11:36:48", "11:42:16")],
        "empty": [("10:51:13", "10:59:14"), ("11:16:29", "11:23:02")],
        "stops_program": None,
        "span": ("10:48:30", "11:44:00"),
    },
    "1021": {
        "root": USB / "meeting_20261021",
        "room": 1, "node": 2,
        "calibration": ("20261021_100957_lab-20261021", ("10:20:10", "10:26:37"), dt.date(2026, 10, 21)),
        "session": "20261021_100957_lab-20261021",
        "breathing": [],
        "empty": [("10:19:18", "10:26:42"), ("11:32:47", "12:10:00"), ("12:10:57", "12:20:42")],
        "stops_program": ("11:12:30", "11:20:28", 30.0),  # 25 breaths then 30 s stop, phase unknown
        "span": ("10:10:00", "12:21:00"),
    },
    "1026": {
        "root": USB,
        "room": 1, "node": 2,
        "calibration": ("20261026_122651_demo_calibrate", ("12:27:52", "12:30:52"), dt.date(2026, 10, 26)),
        "session": "20261026_123057_demo",
        "breathing": [],
        "empty": [],
        "stops_program": ("12:31:30", "13:28:00", 40.0),  # 30 breaths at 12/min then 40 s stop, 190 s cycle
        "span": ("12:31:00", "13:28:00"),
    },
}


def base_config() -> JudgeConfig:
    return replace(JudgeConfig(), breathing_band_rpm=BAND)


def load(session: str, root: Path = RECORDINGS, room: int = ROOM, node: int = NODE) -> list:
    print(f"loading {session} ...", file=sys.stderr, flush=True)
    return list(read_ari2_recording(root / session, room, node))


def weak_day(key: str) -> None:
    """The earlier meeting-room sessions: per baseline option and judge variant, how often the judge
    said APNEA, how long it held, how it behaved in the known breathing and empty stretches, and (10-26,
    10-21) how the APNEA entries line up with the doll's stop program."""
    day = WEAK_DAYS[key]
    session, (start_hms, end_hms), date = day["calibration"]
    records = load(session, day["root"], day["room"], day["node"])
    cal = [r for r in records if clock(date, start_hms) <= r.time < clock(date, end_hms)]

    if day["session"] != session:
        records = load(day["session"], day["root"], day["room"], day["node"])

    span = Interval(clock(date, day["span"][0]), clock(date, day["span"][1]))
    records = [r for r in records if span.holds(r.time)]
    breathing = spans(date, day["breathing"])
    empty = spans(date, day["empty"])
    program = day["stops_program"]

    print(f"\n## {key} {day['session']} (room {day['room']} node {day['node']})\n")
    print(f"{'기준선':<20} {'문턱':>6} {'중앙값':>6} {'창':>4} {'제외':>4} {'notch':>8} {'대역 선':>8}")
    quiets = {}

    for label, override in BASELINE_OPTIONS.items():
        config = replace(base_config(), **override)
        quiet = QuietBaseline.from_windows(window_scores(cal, config), config)
        quiets[label] = quiet
        notch = ",".join(f"{r:g}" for r in quiet.notch_rpm) or "-"
        band = ",".join(f"{r:g}" for r in quiet.band_lines) or "-"
        print(f"{label:<20} {quiet.threshold:>6.2f} {quiet.median:>6.2f} {len(quiet.scores):>4} {len(quiet.excluded):>4} {notch:>8} {band:>8}")

    header = (f"\n{'설정':<34} {'APNEA 진입':>9} {'유지 중앙(범위)':>16} {'호흡 구간 BREATHING':>16} {'호흡 구간 APNEA 진입':>14} "
              f"{'빈방 BREATHING 틱':>14} {'빈방 APNEA 틱':>12}")

    if program is not None:
        header += f" {'프로그램 구간 진입':>12} {'진입 간격 중앙':>10}"

    for base_label, quiet in quiets.items():
        print(f"\n### 기준선 {base_label} (문턱 {quiet.threshold:.2f})")
        print(header)

        for label, override in JUDGE_VARIANTS.items():
            config = replace(base_config(), **override)
            ticks = judge_ticks(records, config, quiet)
            entries = []

            for i, tick in enumerate(ticks):
                if tick.state is State.APNEA and (i == 0 or ticks[i - 1].state is not State.APNEA):
                    left = next((u.time for u in ticks[i + 1:] if u.state is not State.APNEA), ticks[-1].time)
                    entries.append((tick.time, left - tick.time))

            holds = sorted(h for _, h in entries)
            hold_text = f"{holds[len(holds) // 2]:.0f} s ({holds[0]:.0f}~{holds[-1]:.0f})" if holds else "-"
            in_breathing = [t for t in ticks if any(i.trimmed(30.0, 0.0).holds(t.time) for i in breathing)]
            breathing_pct = f"{100 * sum(t.state is State.BREATHING for t in in_breathing) / len(in_breathing):.0f}%" if in_breathing else "-"
            false_entries = sum(1 for e, _ in entries if any(i.trimmed(30.0, 0.0).holds(e) for i in breathing))
            in_empty = [t for t in ticks if any(i.holds(t.time) for i in empty)]
            empty_b = sum(t.state is State.BREATHING for t in in_empty)
            empty_a = sum(t.state is State.APNEA for t in in_empty)
            empty_text = f"{empty_b}/{len(in_empty)}" if in_empty else "-"
            empty_a_text = f"{empty_a}/{len(in_empty)}" if in_empty else "-"
            row = (f"{label:<34} {len(entries):>9} {hold_text:>16} {breathing_pct:>16} {false_entries:>14} "
                   f"{empty_text:>14} {empty_a_text:>12}")

            if program is not None:
                p_start, p_end, _stop_s = program
                window = Interval(clock(date, p_start), clock(date, p_end))
                inside = sorted(e for e, _ in entries if window.holds(e))
                gaps = [b - a for a, b in zip(inside, inside[1:])]
                gap_text = f"{sorted(gaps)[len(gaps) // 2]:.0f} s" if gaps else "-"
                row += f" {len(inside):>12} {gap_text:>10}"

            print(row)


def baselines(day: dict) -> dict[str, QuietBaseline]:
    """One Quiet baseline per clip option from the day's calibration interval, each checked by
    replaying the calibration recording against itself."""
    session, (start_hms, end_hms), date = day["calibration"]
    records = load(session)
    start = clock(date, start_hms)
    end = clock(date, end_hms)
    inside = [r for r in records if start <= r.time < end]
    out = {}

    print(f"\n## 기준선 ({session} {start_hms}~{end_hms})\n")
    print(f"{'클리핑':<20} {'문턱':>6} {'중앙값':>6} {'창':>4} {'제외':>4} {'notch':>10} {'대역 선':>8}  빈방 재생")

    for label, override in BASELINE_OPTIONS.items():
        config = replace(base_config(), **override)
        quiet = QuietBaseline.from_windows(window_scores(inside, config), config)
        states = [t.state for t in Judge(config, quiet).run(records)]
        confirmed = any(s is State.BREATHING for s in states)
        verdict = "BREATHING 확정 (거짓)" if confirmed else "NO_SIGNAL 유지"
        notch = ",".join(f"{r:g}" for r in quiet.notch_rpm) or "-"
        band = ",".join(f"{r:g}" for r in quiet.band_lines) or "-"
        print(f"{label:<20} {quiet.threshold:>6.2f} {quiet.median:>6.2f} {len(quiet.scores):>4} {len(quiet.excluded):>4} "
              f"{notch:>10} {band:>8}  {verdict}")
        out[label] = quiet

    return out


def judge_ticks(records: list, config: JudgeConfig, quiet: QuietBaseline) -> list:
    return [t for t in Judge(config, quiet).run(records) if t.input_ok]


def session_tables(session: str, truths: tuple[Truth, ...], quiets: dict[str, QuietBaseline], margin: float | None) -> None:
    records = load(session)

    if margin is not None:
        truths = tuple(Truth(t.name, tuple(i for i in t.breathing), tuple(i for i in t.stops)) for t in truths)

    print(f"\n## {session}\n")

    for base_label, quiet in quiets.items():
        print(f"### 기준선 {base_label} (문턱 {quiet.threshold:.2f})\n")
        print(HEADER)

        for label, override in JUDGE_VARIANTS.items():
            config = replace(base_config(), **override)
            ticks = judge_ticks(records, config, quiet)
            row = accuracy(ticks, truths) if margin is None else accuracy_with_margin(ticks, truths, margin)
            print(row_text(label, row))

        print()


def accuracy_with_margin(ticks: list, truths: tuple[Truth, ...], margin: float):
    """doll_truth.accuracy with wider interval trims, for report-time edges."""
    import doll_truth

    saved = doll_truth.MARGIN_S
    doll_truth.MARGIN_S = margin
    doll_truth.Interval.trimmed.__defaults__ = (margin, margin)

    try:
        return accuracy(ticks, truths)
    finally:
        doll_truth.MARGIN_S = saved
        doll_truth.Interval.trimmed.__defaults__ = (saved, saved)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("day", choices=sorted(DAYS) + sorted(WEAK_DAYS))
    parser.add_argument("--session", help="only this demo session")
    parser.add_argument("--variants", nargs="*", help="only these judge variants (names as in JUDGE_VARIANTS)")
    parser.add_argument("--current-baseline-only", action="store_true", help="skip the clip band / off baselines")
    parser.add_argument("--baselines", nargs="*", help="only these baseline options (names as in BASELINE_OPTIONS)")
    args = parser.parse_args()

    if args.baselines:
        for name in list(BASELINE_OPTIONS):
            if name not in args.baselines:
                del BASELINE_OPTIONS[name]

    if args.variants:
        for name in list(JUDGE_VARIANTS):
            if name not in args.variants:
                del JUDGE_VARIANTS[name]

    if args.current_baseline_only:
        for name in list(BASELINE_OPTIONS)[1:]:
            del BASELINE_OPTIONS[name]

    if args.day in WEAK_DAYS:
        weak_day(args.day)
        return 0

    day = DAYS[args.day]

    if args.day == "1102":
        import doll_truth

        day["sessions"]["20261102_121157_demo"] = (doll_truth.A, doll_truth.B, doll_truth.C)

    quiets = baselines(day)

    for session, truths in day["sessions"].items():
        if args.session and session != args.session:
            continue

        session_tables(session, truths, quiets, day["margin"])

    return 0


if __name__ == "__main__":
    sys.exit(main())
