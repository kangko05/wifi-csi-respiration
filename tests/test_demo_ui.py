"""The demo page's one line: what the judge's latest tick turns into, and which saved baselines
the start button refuses."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import demo_ui  # noqa: E402

from breathing import JudgeConfig, QuietBaseline, synthetic_records  # noqa: E402

NOW = 1_000_000.0


def tick(**fields) -> dict:
    base = {"time": NOW - 3.0, "state": "BREATHING", "score": 9.1, "threshold": 2.7, "peak_rpm": 12.0,
            "line": True, "reason": "line", "input_ok": True}
    base.update(fields)
    return base


def view_of(tmp_path: Path, **fields) -> dict:
    (tmp_path / demo_ui.TICKS_FILE).write_text(json.dumps(tick(**fields)) + "\n", encoding="utf-8")
    return demo_ui.breathing_view(tmp_path, NOW)


def test_breathing_line_shows_the_rate(tmp_path):
    view = view_of(tmp_path)

    assert view["label"] == "호흡 있음"
    assert "12/분" in view["detail"]


def test_motion_window_is_shown_as_motion_and_names_the_held_state(tmp_path):
    view = view_of(tmp_path, reason="motion 1.52 > 1.27", line=False)

    assert view["label"] == "움직임"
    assert view["detail"].startswith("호흡 있음 유지")


def test_motion_in_apnea_keeps_apnea_in_the_detail(tmp_path):
    view = view_of(tmp_path, state="APNEA", reason="motion 1.52 > 1.27", line=False)

    assert view["label"] == "움직임"
    assert view["detail"].startswith("무호흡 유지")


def test_frozen_csi_is_not_shown_as_a_breathing_state(tmp_path):
    view = view_of(tmp_path, reason="frozen input", input_ok=False)

    assert view["label"] == "CSI 멈춤"


def test_input_loss_is_shown_as_input_loss(tmp_path):
    view = view_of(tmp_path, reason="no input", input_ok=False)

    assert view["label"] == "입력 끊김"


@pytest.fixture(scope="module")
def fresh_baseline() -> QuietBaseline:
    return QuietBaseline.from_records(synthetic_records(150.0, None, seed=1), JudgeConfig())


def test_weak_is_shown_as_weak_with_the_reason(tmp_path):
    view = view_of(tmp_path, state="WEAK", reason="line median 2.1 < 3 over 120 s")

    assert view["label"] == "신호 약함"
    assert "line median 2.1 < 3 over 120 s" in view["detail"]


def test_a_saved_baseline_is_accepted(tmp_path, fresh_baseline):
    path = tmp_path / "1_1.json"
    path.write_text(fresh_baseline.to_json(), encoding="utf-8")

    assert demo_ui.stale_baseline_reason(path) is None


def test_an_unreadable_baseline_must_be_remeasured(tmp_path):
    path = tmp_path / "1_1.json"
    path.write_text("{not json", encoding="utf-8")

    assert demo_ui.stale_baseline_reason(path) is not None


def test_recorder_command_follows_the_board_named_on_the_command_line():
    udp = demo_ui.RecorderSpec(3334, None, False, 1)
    main_esp = demo_ui.RecorderSpec(3334, "40ea16d9", False, 1)

    assert demo_ui.recorder_command("demo", udp) == ["tools/record_udp.py", "demo", "--port", "3334"]
    assert demo_ui.recorder_command("demo", main_esp) == ["tools/record_main.py", "40ea16d9", "demo"]


def test_baseline_file_is_named_after_room_and_node(tmp_path):
    spec = demo_ui.RecorderSpec(3334, "40ea16d9", False, 1)
    demo = demo_ui.Demo("demo", 100, 1, 3.0, 0.0, tmp_path, spec, demo_ui.threading.Lock())

    assert demo.baseline_file == tmp_path / "100_1.json"


def test_calibration_log_with_a_self_check_warning_is_surfaced(session_dir):
    log = session_dir / "calibrate.log"
    warning = ("baseline self-check: the calibration recording itself confirms BREATHING at 17:56:10 "
               "(score 26.10 / threshold 1.82, peak 15.0/min); the room has a periodic component")
    log.write_text("baseline windows=12 excluded=8 median=1.210\n" + warning + "\n", encoding="utf-8")

    assert demo_ui.self_check_warning(log) == warning


def test_quiet_calibration_log_has_no_warning(session_dir):
    log = session_dir / "calibrate.log"
    log.write_text("baseline windows=12 excluded=0 median=1.210\n", encoding="utf-8")

    assert demo_ui.self_check_warning(log) is None
