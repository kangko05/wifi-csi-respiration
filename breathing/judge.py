"""The Breathing module's judge: records in, one `Tick` per step and per state change out.

Presence is confirmed on 60 s windows: BREATHING after `confirm_windows` consecutive windows whose
spectral line score is above the Quiet baseline threshold. From then on the stop rule decides, on
short windows (`stop_window_s` every `stop_step_s`) scored with the same line statistic:

- BREATHING to APNEA when `stop_lost_steps` of the last `stop_window_steps` still steps score
  below the absolute `stop_floor`, and only if the median line of the `stop_pre_steps` still steps
  before them reached `stop_pre_line_min`: a stop is claimed only where breathing was seen.
- BREATHING to WEAK whenever that median (the `stop_pre_steps` still steps before the latest
  `stop_window_steps`) is below `stop_pre_line_min`: breathing too faint to claim a stop. WEAK
  goes back to BREATHING, or to APNEA on a loss run, once the median reaches it again.
- APNEA to BREATHING on `stop_return_steps` consecutive still steps at or above `stop_return_line`.

A step whose motion is above the baseline motion threshold is not counted and breaks every run.
Nothing leads back to NO_SIGNAL.

A live source also calls `heartbeat(now)` while nothing arrives; after `input_stale_s` the
judge reports "no input" with the state unchanged, once per step. A frozen CSI stream (the same
IQ values for `frozen_frames` records in a row) is dropped and reported the same way as
"frozen input": without this a freeze looks like a chest that stopped moving.
"""

import json
import math
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum

import numpy as np

from breathing.scoring import JudgeConfig, QuietBaseline, Window, Windower, WindowScore, peak_in_band
from breathing.sources import CsiRecord


class State(Enum):
    NO_SIGNAL = "NO_SIGNAL"
    BREATHING = "BREATHING"
    WEAK = "WEAK"  # someone is there, but the line is too faint to claim a stop
    APNEA = "APNEA"


@dataclass(frozen=True)
class Tick:
    time: float
    state: State
    score: float | None  # latest 60 s window score
    threshold: float | None
    peak_rpm: float | None
    line: bool  # Breathing line present in the latest 60 s window
    reason: str
    input_ok: bool  # False on a tick raised by input loss rather than by a window

    def to_json(self) -> str:
        return json.dumps(
            {
                "time": round(self.time, 3),
                "state": self.state.value,
                "score": None if self.score is None else round(self.score, 3),
                "threshold": (
                    None if self.threshold is None else round(self.threshold, 3)
                ),
                "peak_rpm": None if self.peak_rpm is None else round(self.peak_rpm, 2),
                "line": self.line,
                "reason": self.reason,
                "input_ok": self.input_ok,
            }
        )


class StopRule:
    """The stop rule over still short-window steps, for the presence states.

    `_lines` holds the line scores of the latest still steps seen in BREATHING or WEAK, oldest
    first: up to `stop_pre_steps` before the latest `stop_window_steps`, then those. Their median
    before the latest `stop_window_steps` is the breathing level: below `stop_pre_line_min` the
    state is WEAK and no loss run is claimed; at or above it a loss run is APNEA, from WEAK as
    from BREATHING, since the level is then the gate itself. The level leaves out the latest
    steps so that a stop in progress reads as a loss run and not as weak breathing.

    `_lost` holds whether each of the latest `stop_window_steps` still steps was below
    `stop_floor`; a motion step or an input gap empties it, as it does the APNEA return count
    `_back`. Steps in APNEA are not kept in `_lines`; everything else stays, the claimed loss run
    included, exactly as in the replay that chose the rule (tools/criteria_score.py
    `run_detector`).
    """

    def __init__(self, config: JudgeConfig) -> None:
        self._config = config
        self._lines: deque[float] = deque(
            maxlen=config.stop_pre_steps + config.stop_window_steps
        )
        self._lost: deque[bool] = deque(maxlen=config.stop_window_steps)
        self._back = 0
        self._full_gate: float | None = None  # latest 60 s window score, used as the level when gate_from_full_window

    def clear(self) -> None:
        """A new presence segment: nothing seen before it counts."""
        self._lines.clear()
        self.break_runs()

    def break_runs(self) -> None:
        self._lost.clear()
        self._back = 0

    def step(self, state: State, line: float, in_band: bool = True) -> tuple[State, str]:
        """The state after one still step whose line score is `line`, and why. With
        `stop_peak_band`, a step whose peak is outside the band (`in_band` False) is read as
        line 0: a lost step, whatever its score."""
        config = self._config

        if config.stop_peak_band != "off" and not in_band:
            line = 0.0

        if state is State.APNEA:
            return self._return_step(line)

        self._lines.append(line)
        self._lost.append(line < config.stop_floor)

        lost = sum(self._lost)
        loss_run = (
            len(self._lost) == config.stop_window_steps
            and lost >= config.stop_lost_steps
        )
        level = self._level()
        run_text = f"{lost} of {config.stop_window_steps} steps below {config.stop_floor:g}"

        if level is None:
            return state, f"line {line:.1f}"

        if level < self._gate_min():
            weak_text = self._weak_text(level)

            if loss_run:
                return State.WEAK, f"{weak_text}: {run_text} not claimed"

            return State.WEAK, weak_text

        if loss_run:
            self._lost.clear()
            return State.APNEA, f"{run_text} after line median {level:.1f}"

        return State.BREATHING, f"line {line:.1f}, median {level:.1f}"

    def _return_step(self, line: float) -> tuple[State, str]:
        config = self._config
        self._back = self._back + 1 if line >= config.stop_return_line else 0
        count = f"{self._back}/{config.stop_return_steps}"

        if self._back < config.stop_return_steps:
            return State.APNEA, f"line {line:.1f}, return {count}"

        self._back = 0
        return (
            State.BREATHING,
            f"returned {count} at line >= {config.stop_return_line:g}",
        )

    def _gate_min(self) -> float:
        """The level the gate opens at: a 60 s score floor when the gate reads the 60 s window, the
        20 s median floor otherwise."""
        if self._config.gate_from_full_window:
            return self._config.gate_full_line_min

        return self._config.stop_pre_line_min

    def _weak_text(self, level: float) -> str:
        config = self._config

        if config.gate_from_full_window:
            return f"60 s score {level:.1f} < {config.gate_full_line_min:g}"

        span_s = (len(self._lines) - config.stop_window_steps) * config.stop_step_s
        return f"line median {level:.1f} < {config.stop_pre_line_min:g} over {span_s:.0f} s"

    def _level(self) -> float | None:
        """The breathing level the WEAK / stop gate compares against. By default the median line of
        the still steps before the latest `stop_window_steps`; with `gate_from_full_window` the latest
        60 s window score, which resolves high rates the 20 s windows cannot. None while too few steps
        are held (or no full-window score yet)."""
        if self._config.gate_from_full_window:
            return self._full_gate

        before = list(self._lines)[: -self._config.stop_window_steps]

        if len(before) < self._config.stop_pre_min_steps:
            return None

        return float(np.median(before))


class WaveformBuffer:
    """Display only: the latest `window_s` of amplitudes, bin-averaged onto a `waveform_rate_hz`
    grid, from which `window_waveform` draws the Breathing waveform."""

    def __init__(self, config: JudgeConfig) -> None:
        self._config = config
        self._cell_s = 1.0 / config.waveform_rate_hz
        self._cells: deque[tuple[float, np.ndarray]] = deque()
        self._cell_index: int | None = None
        self._cell_sum: np.ndarray | None = None
        self._cell_count = 0

    def feed(self, time: float, amplitude: np.ndarray) -> None:
        index = math.floor(time / self._cell_s)

        if self._cell_index is None:
            self._cell_index = index
            self._cell_sum = np.zeros_like(amplitude)

        if index > self._cell_index:
            mean = self._cell_sum / self._cell_count

            # Empty cells repeat the last mean.
            for closed in range(self._cell_index, index):
                self._push((closed + 1) * self._cell_s, mean)

            self._cell_index = index
            self._cell_sum = np.zeros_like(amplitude)
            self._cell_count = 0

        self._cell_sum += amplitude
        self._cell_count += 1

    def window_waveform(self) -> tuple[np.ndarray, np.ndarray]:
        """The buffered window projected and band-passed from scratch, in any state. Returns
        (cell times, waveform)."""
        if len(self._cells) < 2:
            return np.zeros(0), np.zeros(0)

        times = np.array([t for t, _ in self._cells])
        cells = np.stack([c for _, c in self._cells])
        mean, scale, sign = _fit_projection(cells)
        filters = _band_filters(self._config)
        waveform = np.array(
            [_run_filters(filters, _project(c, mean, scale, sign)) for c in cells]
        )

        return times, waveform

    def _push(self, cell_time: float, mean: np.ndarray) -> None:
        self._cells.append((cell_time, mean))

        while self._cells[0][0] < cell_time - self._config.window_s:
            self._cells.popleft()


class Biquad:
    """One 2nd-order IIR section, direct form I."""

    def __init__(
        self, b: tuple[float, float, float], a: tuple[float, float, float]
    ) -> None:
        self._b = tuple(v / a[0] for v in b)
        self._a = tuple(v / a[0] for v in a)
        self._x = [0.0, 0.0]
        self._y = [0.0, 0.0]

    def process(self, x: float) -> float:
        b0, b1, b2 = self._b
        _, a1, a2 = self._a
        y = (
            b0 * x
            + b1 * self._x[0]
            + b2 * self._x[1]
            - a1 * self._y[0]
            - a2 * self._y[1]
        )
        self._x = [x, self._x[0]]
        self._y = [y, self._y[0]]
        return y

    @classmethod
    def butterworth(cls, kind: str, cutoff_hz: float, rate_hz: float) -> "Biquad":
        """Audio EQ cookbook low-pass or high-pass with the Butterworth Q."""
        w0 = 2.0 * math.pi * cutoff_hz / rate_hz
        alpha = math.sin(w0) / (2.0 * math.sqrt(0.5))
        c = math.cos(w0)

        if kind == "lowpass":
            b = ((1.0 - c) / 2.0, 1.0 - c, (1.0 - c) / 2.0)
        else:
            b = ((1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0)

        return cls(b, (1.0 + alpha, -2.0 * c, 1.0 - alpha))


def _fit_projection(cells: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-subcarrier mean and scale of a window, and the sign that aligns each subcarrier
    with the window's first principal component."""
    mean = cells.mean(axis=0)
    scale = cells.std(axis=0) + 1e-9
    z = (cells - mean) / scale
    principal = np.linalg.eigh(z.T @ z)[1][:, -1]
    return mean, scale, np.where(principal < 0.0, -1.0, 1.0)


def _project(
    cell: np.ndarray, mean: np.ndarray, scale: np.ndarray, sign: np.ndarray
) -> float:
    return float(((cell - mean) / scale) @ sign) / len(cell)


def _band_filters(config: JudgeConfig) -> list[Biquad]:
    return [
        Biquad.butterworth(kind, cutoff, config.waveform_rate_hz)
        for kind, cutoff in (
            ("highpass", config.waveform_band_hz[0]),
            ("lowpass", config.waveform_band_hz[1]),
        )
        for _ in range(config.waveform_sections)
    ]


def _run_filters(filters: list[Biquad], x: float) -> float:
    for biquad in filters:
        x = biquad.process(x)

    return x


class Judge:
    """One judge per input stream. `baseline=None` keeps NO_SIGNAL with reason "no baseline"."""

    def __init__(self, config: JudgeConfig, baseline: QuietBaseline | None) -> None:
        self.config = config
        self.baseline = baseline
        self.state = State.NO_SIGNAL
        self._windower = Windower(config, self._notch_rpm)
        self._stop_windower = Windower(config.stop_config, self._notch_rpm)
        self._stop_rule = StopRule(config)
        self._waveform = WaveformBuffer(config)
        self._streak = 0  # consecutive 60 s line windows while NO_SIGNAL
        self._full_lost = 0  # consecutive 60 s windows without a line while BREATHING or WEAK
        self._presence_seen: float | None = None  # end of the last 60 s window with a line or motion while present
        self._last_score: WindowScore | None = None
        self._last_line = False
        self._last_input: float | None = (
            None  # time of the latest record, or of the first heartbeat before any
        )
        self._input_since: float | None = (
            None  # first record of the current stretch of continuous input
        )
        self._last_tick_time = -math.inf
        self._last_h: bytes | None = (
            None  # CSI of the latest record, to spot a frozen stream
        )
        self._frozen_run = 0  # consecutive records whose CSI equalled the one before

    def feed(self, record: CsiRecord) -> Tick | None:
        if self._frozen(record):
            return self._stale_tick(record.time)

        if self._last_input is None or self._input_since is None:
            self._input_since = record.time
        elif record.time - self._last_input >= self.config.input_stale_s:
            self._resume_after_gap(record.time)

        self._last_input = record.time
        amplitude = np.abs(record.h).astype(np.float64)
        self._waveform.feed(record.time, amplitude)

        # The stop step first: a 60 s window on the same record that confirms BREATHING
        # must not be judged by a stop rule that has not started yet.
        stop_window = self._stop_windower.feed(record.time, amplitude)
        stop_tick = None if stop_window is None else self._judge_stop_step(stop_window)

        window = self._windower.feed(record.time, amplitude)
        full_tick = None if window is None else self._judge_window(window)

        return full_tick or stop_tick

    def _resume_after_gap(self, time: float) -> None:
        """Input loss never changes the state (spec). Windows before and after the loss are not
        consecutive, so every run restarts and no window reaching into the loss is judged."""
        self._windower = Windower(self.config, self._notch_rpm)
        self._stop_windower = Windower(self.config.stop_config, self._notch_rpm)
        self._stop_rule.break_runs()
        self._streak = 0
        self._full_lost = 0
        self._input_since = time

    def _frozen(self, record: CsiRecord) -> bool:
        """True once the CSI has repeated for `frozen_frames` records; such records carry no
        measurement and are not fed, so the stream looks like input loss until it thaws.
        """
        h = record.h.tobytes()

        if h == self._last_h:
            self._frozen_run += 1
        else:
            self._last_h = h
            self._frozen_run = 0

        return self._frozen_run >= self.config.frozen_frames

    def heartbeat(self, now: float) -> Tick | None:
        """A live source's pulse while no record arrives. Reports "no input" once per step
        after `input_stale_s`; the state never changes here."""
        if self._last_input is None:
            self._last_input = now

        return self._stale_tick(now)

    def _stale_tick(self, now: float) -> Tick | None:
        if self.input_ok(now) or now - self._last_tick_time < self.config.step_s:
            return None

        frozen = self._frozen_run >= self.config.frozen_frames
        return self._tick(now, "frozen input" if frozen else "no input", input_ok=False)

    def input_age(self, now: float) -> float:
        """Seconds since the latest record (infinite before the first)."""
        return math.inf if self._last_input is None else now - self._last_input

    def input_ok(self, now: float) -> bool:
        return self.input_age(now) < self.config.input_stale_s

    def window_waveform(self) -> tuple[np.ndarray, np.ndarray]:
        """Display only: (times, Breathing waveform) of the buffered window."""
        return self._waveform.window_waveform()

    def run(self, records: Iterable[CsiRecord]) -> Iterator[Tick]:
        for record in records:
            tick = self.feed(record)

            if tick is not None:
                yield tick

    def _motion_threshold(self) -> float:
        return self.baseline.motion_threshold(self.config)

    @property
    def _notch_rpm(self) -> tuple[float, ...]:
        """Room lines of the baseline, skipped by every window this judge scores."""
        return () if self.baseline is None else self.baseline.notch_rpm

    def _judge_stop_step(self, window: Window) -> Tick | None:
        """One short-window step of the stop rule; None outside the presence states, for an
        unscored window, and for a window that starts before the input resumed."""
        score = window.score

        if self.state is State.NO_SIGNAL:
            return None

        # An unfilled window is a hole in the still steps, as an input gap is.
        if score is None or window.end - self.config.stop_window_s < self._input_since:
            self._stop_rule.break_runs()
            return None

        if score.motion > self._motion_threshold():
            self._stop_rule.break_runs()
            return self._tick(
                window.end,
                f"motion {score.motion:.2f} > {self._motion_threshold():.2f}",
            )

        if self.config.gate_from_full_window:
            self._stop_rule._full_gate = None if self._last_score is None else self._last_score.score

        self.state, reason = self._stop_rule.step(self.state, score.score, self._step_in_band(score))
        return self._tick(window.end, reason)

    def _step_in_band(self, score: WindowScore) -> bool:
        """The band test of one stop step, per `stop_peak_band`: the step's own 20 s peak, or the
        latest 60 s window's peak (True before any 60 s window has scored)."""
        if self.config.stop_peak_band == "step":
            return peak_in_band(score.peak_rpm, self.config, self.config.stop_window_s)

        if self.config.stop_peak_band == "full":
            return self._last_score is None or peak_in_band(self._last_score.peak_rpm, self.config, self.config.window_s)

        return True

    def _judge_window(self, window: Window) -> Tick | None:
        """One 60 s window: the display score always, the NO_SIGNAL to BREATHING confirmation
        only while NO_SIGNAL (the stop rule ticks in every other state)."""
        confirm = self.config.confirm_windows
        low, high = self.config.breathing_band_rpm
        score = window.score

        motion = (
            score is not None
            and self.baseline is not None
            and score.motion > self._motion_threshold()
        )
        line = (
            not motion
            and self.baseline is not None
            and score is not None
            and score.score > self.baseline.threshold
            and low <= score.peak_rpm <= high
        )
        self._last_score = score
        self._last_line = line

        if self.state is not State.NO_SIGNAL:
            exit_tick = self._judge_exit(window, line, motion)

            if exit_tick is not None:
                return exit_tick

        if self.state in (State.BREATHING, State.WEAK):
            return self._judge_full_loss(window, line, motion)

        self._full_lost = 0

        if self.state is not State.NO_SIGNAL:
            return None

        if motion:
            self._streak = 0
            return self._tick(
                window.end,
                f"motion {score.motion:.2f} > {self._motion_threshold():.2f}",
            )

        self._streak = self._streak + 1 if line else 0

        if self._streak >= confirm:
            self.state = State.BREATHING
            self._streak = 0
            self._presence_seen = window.end
            self._stop_rule.clear()
            return self._tick(window.end, f"confirmed {confirm}/{confirm}")

        if self.baseline is None:
            reason = "no baseline"
        elif score is None:
            reason = window.note
        else:
            reason = f"line {self._streak}/{confirm}" if line else "no line"

        return self._tick(window.end, reason)

    def _judge_exit(self, window: Window, line: bool, motion: bool) -> Tick | None:
        """Back to NO_SIGNAL after `no_line_exit_s` of 60 s windows with neither a line nor motion:
        nobody is there any more. Every run of the stop rule ends with it."""
        limit = self.config.no_line_exit_s

        if limit <= 0 or window.score is None:
            return None

        if line or motion or self._presence_seen is None:
            self._presence_seen = window.end
            return None

        if window.end - self._presence_seen < limit:
            return None

        self.state = State.NO_SIGNAL
        self._streak = 0
        self._full_lost = 0
        self._presence_seen = None
        self._stop_rule.clear()
        return self._tick(window.end, f"no line or motion for {limit:.0f} s")

    def _judge_full_loss(self, window: Window, line: bool, motion: bool) -> Tick | None:
        """The second APNEA path on 60 s windows (`stop_full_loss_windows`): consecutive windows
        without a line while BREATHING or WEAK. A motion window or an unscored window breaks the
        run, as it breaks the 20 s runs."""
        limit = self.config.stop_full_loss_windows

        if limit <= 0:
            return None

        if line or motion or window.score is None:
            self._full_lost = 0
            return None

        self._full_lost += 1

        if self._full_lost < limit:
            return None

        self._full_lost = 0
        self.state = State.APNEA
        self._stop_rule.break_runs()
        return self._tick(window.end, f"60 s line lost {limit} windows")

    def _tick(self, time: float, reason: str, input_ok: bool = True) -> Tick:
        score = self._last_score
        self._last_tick_time = time
        return Tick(
            time=time,
            state=self.state,
            score=None if score is None else score.score,
            threshold=None if self.baseline is None else self.baseline.threshold,
            peak_rpm=None if score is None else score.peak_rpm,
            line=self._last_line,
            reason=reason,
            input_ok=input_ok,
        )
