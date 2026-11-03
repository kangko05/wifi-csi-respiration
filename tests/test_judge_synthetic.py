"""Tickets 02 and 03 and the stop rule on synthetic records: the line rule and the state machine
without a recording."""

import datetime as dt
import itertools
import json
import math
from collections.abc import Iterator
from dataclasses import replace

import pytest

from breathing import CsiRecord, Judge, JudgeConfig, QuietBaseline, State, synthetic_records
from breathing.check import apnea_deadline_s
from breathing.cli import main
from fake_stream import write_fake_session

CONFIG = JudgeConfig()
BREATHS_PER_MIN = 15.0
STRONG = 3.0  # 20 s line about 125 on these records
WEAK_AMPLITUDE = 0.15  # 20 s line median about 2.4: present, but below stop_pre_line_min
STOP = (180.0, 330.0)


@pytest.fixture(scope="module")
def baseline() -> QuietBaseline:
    return QuietBaseline.from_records(synthetic_records(240.0, None, seed=1), CONFIG)


def ticks(baseline, records):
    return list(Judge(CONFIG, baseline).run(records))


def states_after(ticks, time):
    return {t.state for t in ticks if t.time >= time}


def states_before(ticks, time):
    return {t.state for t in ticks if t.time < time}


def segments(*parts: tuple[float, float | None], seed: int = 10) -> Iterator[CsiRecord]:
    """One stream of back-to-back segments, each (duration s, breathing amplitude); an amplitude
    of None is a still chest."""
    start = 0.0
    streams = []

    for index, (duration, amplitude) in enumerate(parts):
        rate = None if amplitude is None else BREATHS_PER_MIN
        stream = synthetic_records(duration, rate, amplitude=amplitude or 1.0, start=start, seed=seed + index)
        streams.append(stream)
        start += duration

    return itertools.chain(*streams)


def with_motion(records, spans):
    """Records whose every subcarrier swings 20 % at 2 Hz inside `spans`: a body moving."""
    for record in records:
        if any(a <= record.time < b for a, b in spans):
            swing = 1.0 + 0.2 * math.sin(2.0 * math.pi * 2.0 * record.time)
            yield replace(record, h=(record.h * swing).astype(record.h.dtype))
        else:
            yield record


def first(ticks, state, after=-math.inf):
    return next(t for t in ticks if t.state is state and t.time > after)


def test_breathing_sine_is_confirmed_and_never_apnea(baseline):
    out = ticks(baseline, synthetic_records(180.0, BREATHS_PER_MIN, seed=2))

    first_window = CONFIG.window_s + CONFIG.confirm_windows * CONFIG.step_s
    assert states_after(out, first_window) == {State.BREATHING}
    assert State.APNEA not in {t.state for t in out}


def test_noise_only_stays_no_signal(baseline):
    out = ticks(baseline, synthetic_records(240.0, None, seed=3))

    assert {t.state for t in out} == {State.NO_SIGNAL}


def test_stop_after_strong_breathing_is_apnea_within_a_minute_then_breathing_again(baseline):
    out = ticks(baseline, segments((STOP[0], STRONG), (STOP[1] - STOP[0], None), (120.0, STRONG)))

    entry = first(out, State.APNEA)
    assert State.APNEA not in states_before(out, STOP[0])
    assert CONFIG.stop_window_s - 5.0 <= entry.time - STOP[0] <= apnea_deadline_s(CONFIG)

    back = first(out, State.BREATHING, after=entry.time)
    assert back.time - STOP[1] <= 15.0
    assert states_after(out, back.time) == {State.BREATHING}


def test_stop_after_weak_breathing_is_weak_never_apnea_with_the_gate_on(baseline):
    gated = replace(CONFIG, stop_pre_line_min=3.0)
    out = list(Judge(gated, baseline).run(segments((120.0, STRONG), (180.0, WEAK_AMPLITUDE), (150.0, None))))

    assert State.APNEA not in {t.state for t in out}
    weak = first(out, State.WEAK)
    assert weak.time < 300.0, "weak breathing itself is WEAK, before the stop"
    assert "line median" in weak.reason
    assert states_after(out, weak.time) == {State.WEAK}


def test_twenty_second_pause_stays_breathing(baseline):
    out = ticks(baseline, segments((180.0, STRONG), (20.0, None), (120.0, STRONG)))

    assert states_after(out, 80.0) == {State.BREATHING}


def test_motion_steps_do_not_count_as_lost(baseline):
    """A stop with a 5 s movement every 20 s leaves no 20 s window without motion, so no still
    step is ever lost and the stop is never claimed."""
    parts = ((STOP[0], STRONG), (STOP[1] - STOP[0], None))
    bursts = [(start, start + 5.0) for start in range(int(STOP[0]) + 20, int(STOP[1]), 20)]
    out = ticks(baseline, with_motion(segments(*parts), bursts))

    assert State.APNEA not in {t.state for t in out}
    assert any(t.reason.startswith("motion") for t in out if t.time > STOP[0])
    assert State.APNEA in {t.state for t in ticks(baseline, segments(*parts))}


def test_empty_room_after_a_stop_returns_to_no_signal():
    config = replace(CONFIG, no_line_exit_s=120.0)
    quiet = QuietBaseline.from_records(synthetic_records(240.0, None, seed=1), config)
    out = list(Judge(config, quiet).run(segments((180.0, STRONG), (400.0, None))))

    entry = first(out, State.APNEA)
    back = first(out, State.NO_SIGNAL, after=entry.time)
    assert "no line or motion" in back.reason
    assert 120.0 <= back.time - 180.0 <= 120.0 + 2 * CONFIG.step_s + CONFIG.window_s
    assert states_after(out, back.time) == {State.NO_SIGNAL}


def test_cover_ratio_puts_the_threshold_above_every_calibration_window():
    config = replace(CONFIG, baseline_clip="off", baseline_cover_ratio=1.1)
    quiet = QuietBaseline.from_records(slow_room(), config)

    assert quiet.threshold >= 1.1 * max(quiet.scores)
    assert QuietBaseline.from_json(quiet.to_json()).threshold == pytest.approx(quiet.threshold)

    # the calibration stretch itself can then never confirm BREATHING
    states = {t.state for t in Judge(config, quiet).run(slow_room())}
    assert states == {State.NO_SIGNAL}


def test_breathing_that_never_resumes_stays_apnea(baseline):
    out = ticks(baseline, synthetic_records(400.0, BREATHS_PER_MIN, pauses=((120.0, 400.0),), seed=5))

    first_apnea = next(i for i, t in enumerate(out) if t.state is State.APNEA)
    assert {t.state for t in out[first_apnea:]} == {State.APNEA}
    assert out[-1].time >= 390.0


def test_noise_then_silence_stays_no_signal(baseline):
    records = itertools.chain(synthetic_records(120.0, None, seed=6),
                              synthetic_records(120.0, None, noise=0.0, start=120.0, seed=6))
    out = ticks(baseline, records)

    assert {t.state for t in out} == {State.NO_SIGNAL}


def test_without_baseline_every_tick_says_so():
    out = ticks(None, synthetic_records(120.0, BREATHS_PER_MIN, seed=7))

    assert out and {t.state for t in out} == {State.NO_SIGNAL}
    assert {t.reason for t in out if t.time >= CONFIG.window_s} == {"no baseline"}


def test_tick_json_carries_the_log_fields(baseline):
    out = ticks(baseline, synthetic_records(90.0, BREATHS_PER_MIN, seed=8))

    line = json.loads(out[-1].to_json())
    assert set(line) == {"time", "state", "score", "threshold", "peak_rpm", "line", "reason", "input_ok"}
    assert line["state"] == "BREATHING" and line["line"] is True
    assert abs(line["peak_rpm"] - BREATHS_PER_MIN) <= 1.0
    assert line["score"] > line["threshold"]


def with_input_gap(records, gap):
    """Drop the records inside `gap`, as a source that lost its link for a while delivers."""
    return (r for r in records if not gap[0] <= r.time < gap[1])


def test_input_gap_during_breathing_is_not_apnea(baseline):
    gap = (120.0, 600.0)
    out = ticks(baseline, with_input_gap(synthetic_records(900.0, BREATHS_PER_MIN, seed=5), gap))

    assert State.APNEA not in {t.state for t in out}
    assert out[-1].state is State.BREATHING


def test_twenty_second_input_gap_during_breathing_stays_breathing(baseline):
    gap = (200.0, 220.0)
    out = ticks(baseline, with_input_gap(segments((400.0, STRONG)), gap))

    assert states_after(out, 80.0) == {State.BREATHING}


def test_stop_right_after_an_input_gap_is_still_caught(baseline):
    """The gap breaks the runs but keeps the breathing seen before it, so the gate still holds."""
    gap = (170.0, 180.0)
    records = segments((STOP[0], STRONG), (STOP[1] - STOP[0], None))
    out = ticks(baseline, with_input_gap(records, gap))

    entry = first(out, State.APNEA)
    assert CONFIG.stop_window_s - 5.0 <= entry.time - STOP[0] <= apnea_deadline_s(CONFIG) + 10.0


def frozen_stream(records, frozen=(120.0, 180.0)):
    """The same records with the CSI held at its value from the start of `frozen` (a driver freeze:
    time, seq and RSSI keep moving, the IQ does not)."""
    held = None

    for record in records:
        if frozen[0] <= record.time < frozen[1]:
            held = record.h if held is None else held
            yield replace(record, h=held)
        else:
            yield record


def test_frozen_csi_is_reported_as_input_loss_not_apnea(baseline):
    frozen = (120.0, 180.0)
    out = ticks(baseline, frozen_stream(synthetic_records(300.0, BREATHS_PER_MIN, seed=5), frozen))

    assert State.APNEA not in {t.state for t in out}
    during = [t for t in out if frozen[0] + CONFIG.input_stale_s <= t.time < frozen[1]]
    assert during, "the freeze must be reported"
    assert {t.reason for t in during} == {"frozen input"}
    assert not any(t.input_ok for t in during)
    assert all(t.state is State.BREATHING for t in during)
    assert out[-1].state is State.BREATHING
    assert out[-1].input_ok


def with_room_line(records, breaths_per_min, swing=0.1):
    """Every subcarrier swings `swing` at `breaths_per_min`: a periodic signal the room carries on
    its own (11-03 meeting room: 21.7/min on every path while the room was empty)."""
    for record in records:
        factor = 1.0 + swing * math.sin(2.0 * math.pi * breaths_per_min / 60.0 * record.time)
        yield replace(record, h=(record.h * factor).astype(record.h.dtype))


def test_quiet_calibration_has_no_room_line(baseline):
    assert baseline.notch_rpm == ()


def test_room_line_far_from_the_band_is_notched_and_breathing_still_confirmed(baseline):
    noisy = QuietBaseline.from_records(with_room_line(synthetic_records(240.0, None, seed=1), 27.0), CONFIG)

    assert any(abs(rpm - 27.0) <= 1.0 for rpm in noisy.notch_rpm)
    assert noisy.band_lines == ()
    assert noisy.threshold < 1.3 * baseline.threshold

    result = ticks(noisy, with_room_line(segments((240.0, STRONG)), 27.0))

    assert State.BREATHING in states_after(result, 120.0)
    assert State.APNEA not in {t.state for t in result}


def test_room_line_at_the_band_edge_is_a_band_line_and_the_baseline_is_refused(capsys):
    # 11-03: a 21.7/min wind line. Notching it would take 19-20/min out of the 10-20 band, so it is
    # reported instead and the CLI refuses to write the baseline.
    from breathing.cli import _refused

    noisy = QuietBaseline.from_records(with_room_line(synthetic_records(240.0, None, seed=1), 22.0), CONFIG)

    assert any(abs(rpm - 22.0) <= 1.0 for rpm in noisy.band_lines)
    assert not any(abs(rpm - 22.0) <= 1.0 for rpm in noisy.notch_rpm)
    assert _refused(noisy, CONFIG)
    assert "baseline refused" in capsys.readouterr().err

    loaded = QuietBaseline.from_json(noisy.to_json())
    assert loaded.band_lines == noisy.band_lines


def slow_room(seed: int = 1):
    """An empty room that carries a 7/min component for part of the calibration (11-03: 5-9/min
    slow components in 5 of 14 empty-room windows)."""
    return itertools.chain(synthetic_records(150.0, None, seed=seed),
                           synthetic_records(90.0, 7.0, amplitude=1.5, start=150.0, seed=seed + 1))


def test_clip_band_keeps_the_room_slow_component_in_the_threshold():
    clip_all = QuietBaseline.from_records(slow_room(), replace(CONFIG, baseline_clip="all"))
    clip_band = QuietBaseline.from_records(slow_room(), replace(CONFIG, baseline_clip="band"))
    clip_off = QuietBaseline.from_records(slow_room(), replace(CONFIG, baseline_clip="off"))

    # "all" drops the slow windows as lines; "band" and "off" keep them, so their thresholds sit above the room.
    assert len(clip_all.excluded) > 0
    assert clip_band.excluded == ()
    assert clip_off.excluded == ()
    assert clip_band.threshold > clip_all.threshold
    assert clip_off.threshold == pytest.approx(clip_band.threshold)


def test_clip_band_still_drops_a_breather_who_walked_into_the_calibration():
    intruded = itertools.chain(synthetic_records(150.0, None, seed=1),
                               synthetic_records(90.0, BREATHS_PER_MIN, amplitude=STRONG, start=150.0, seed=2))
    quiet = QuietBaseline.from_records(intruded, replace(CONFIG, baseline_clip="band"))

    assert len(quiet.excluded) > 0
    assert all("line" in w.reason for w in quiet.excluded)


def test_stop_rule_with_peak_band_reads_an_out_of_band_step_as_lost():
    from breathing.judge import StopRule

    config = replace(CONFIG, stop_peak_band="step")
    rule = StopRule(config)
    state = State.BREATHING

    for _ in range(config.stop_pre_min_steps + config.stop_window_steps):
        state, _reason = rule.step(state, 5.0, True)

    assert state is State.BREATHING

    for _ in range(config.stop_window_steps):
        state, reason = rule.step(state, 5.0, False)

    assert state is State.APNEA, reason

    plain = StopRule(CONFIG)
    state = State.BREATHING

    for _ in range(config.stop_pre_min_steps + 2 * config.stop_window_steps):
        state, _reason = plain.step(state, 5.0, False)

    assert state is State.BREATHING, "without the option the peak is not read"


def test_full_window_gate_has_its_own_floor():
    from breathing.judge import StopRule

    config = replace(CONFIG, gate_from_full_window=True)
    rule = StopRule(config)
    rule._full_gate = config.gate_full_line_min - 1.0
    state, reason = rule.step(State.BREATHING, 5.0)

    assert state is State.WEAK
    assert "60 s score" in reason

    rule._full_gate = config.gate_full_line_min + 1.0
    state, _reason = rule.step(State.BREATHING, 5.0)

    assert state is State.BREATHING


def test_full_loss_path_claims_a_stop_the_weak_gate_would_hide(baseline):
    config = replace(CONFIG, stop_full_loss_windows=2, stop_pre_line_min=3.0)
    records = segments((120.0, STRONG), (180.0, WEAK_AMPLITUDE), (150.0, None))
    out = list(Judge(config, baseline).run(records))

    assert State.APNEA not in states_before(out, 300.0)
    entry = first(out, State.APNEA)
    assert "60 s line lost" in entry.reason
    assert entry.time - 300.0 <= 2 * CONFIG.window_s + CONFIG.step_s


def test_room_line_survives_the_baseline_file(baseline):
    noisy = QuietBaseline.from_records(with_room_line(synthetic_records(240.0, None, seed=1), 22.0), CONFIG)
    loaded = QuietBaseline.from_json(noisy.to_json())

    assert loaded.notch_rpm == noisy.notch_rpm
    assert loaded.threshold == pytest.approx(noisy.threshold)


CALIBRATION_START = 1_792_400_000.0
CLI_TZ = dt.timezone(dt.timedelta(hours=9))  # the CLI's default --tz


def calibrate_from_fake_session(session_dir, breathing_s: float):
    """`baseline` over a fake session: 150 s of empty room, then `breathing_s` of a 15/min
    breather inside the same interval. Returns (exit code, the baseline file)."""
    write_fake_session(session_dir, baseline_s=150.0, breathe_s=max(breathing_s, 1.0), pauses=(),
                       start=CALIBRATION_START)

    first = dt.datetime.fromtimestamp(CALIBRATION_START, CLI_TZ).strftime("%H:%M:%S")
    last = dt.datetime.fromtimestamp(CALIBRATION_START + 150.0 + breathing_s, CLI_TZ).strftime("%H:%M:%S")
    out = session_dir / "baseline.json"

    code = main(["baseline", str(session_dir), "--source", "ari2", "--baseline", f"{first}-{last}",
                 "--out", str(out)])
    return code, out


def test_baseline_warns_when_its_own_calibration_confirms_breathing(session_dir, capsys):
    # 11-02 and 11-03: the empty-room calibration, judged against its own baseline, confirmed
    # BREATHING. The baseline is still written so the demo can go on.
    code, out = calibrate_from_fake_session(session_dir, breathing_s=90.0)
    err = capsys.readouterr().err

    assert code == 0
    assert out.exists()
    assert "baseline self-check: the calibration recording itself confirms BREATHING" in err
    assert "peak 15.0/min" in err


def test_baseline_of_a_quiet_room_has_no_self_check_warning(session_dir, capsys):
    code, out = calibrate_from_fake_session(session_dir, breathing_s=0.0)
    err = capsys.readouterr().err

    assert code == 0
    assert out.exists()
    assert "self-check" not in err
