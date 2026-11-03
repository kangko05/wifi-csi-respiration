"""Breathing line scoring per window and the Quiet baseline threshold.

A window is `window_s` of records ending on a `step_s` boundary of the wall clock. Per
subcarrier the amplitude is bin-averaged onto a `rate_hz` grid (empty bins forward-filled),
z-scored, Hann-tapered and turned into a power spectrum; the spectra are averaged over the
subcarriers. The score is the strongest bin inside the breathing band divided by the median
bin inside the search band. This is the metric that separated the 10-16 doll windows from
the empty room (ADR 0001).
"""

import json
import math
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace

import numpy as np

from breathing.sources import CsiRecord


@dataclass(frozen=True)
class JudgeConfig:
    """Every number the judge uses. Tune here, never inline."""

    window_s: float = 60.0
    step_s: float = 10.0
    rate_hz: float = 100.0
    search_band_hz: tuple[float, float] = (0.08, 0.8)
    # The doll demo band (demo.py and demo_ui.py pass it too): the lab room showed a 23-24/min floor line on 10-21.
    # For a sleeper the band was 8-24 (24 not 30: a 26-28/min periodic signal shows up in empty rooms, 10-18/10-19).
    breathing_band_rpm: tuple[float, float] = (10.0, 20.0)
    min_mean_amplitude: float = 1.0  # subcarriers quieter than this are dropped from the spectrum
    min_fill: float = 0.6  # a window whose grid is emptier than this is not scored (0.6 not 0.9: the bedroom main path dropped to 75% delivery on 10-19 23:20 and the judge must keep scoring)
    baseline_k: float = 3.0  # threshold = median + k * MAD of the Quiet baseline scores
    baseline_min_ratio: float = 1.5  # and never below this multiple of the median (a stationary room has a tiny MAD)
    # A baseline keeps at least this fraction of its windows after dropping motion and line windows, so a
    # disturbed calibration still yields a baseline and its `excluded` list says why it is wide.
    baseline_keep_ratio: float = 0.5
    # The threshold is at least this multiple of the highest kept calibration window, so an empty room declared
    # empty by the operator can never confirm BREATHING against its own calibration (11-02 and 11-03 did, on a
    # 14/min room component of 2.9-4.1 above a 2.0 threshold). 0 turns it off. The cost is honest NO_SIGNAL at
    # weak positions; measured in docs/20261103-variant-replay-results.md.
    baseline_cover_ratio: float = 0.0
    confirm_windows: int = 2  # consecutive line windows that confirm BREATHING
    # The stop rule (docs/20261102-criteria-hillclimb.md, chosen 11-02 by replay on every cached dataset). While
    # BREATHING, WEAK or APNEA, every stop_step_s the last stop_window_s is scored with the same line statistic. A
    # step whose motion is above the baseline motion threshold is not counted and breaks every run below.
    # 30 s (11-03 replay, docs/20261103-variant-replay-results.md): 20 s resolved 19-20/min so poorly that three of
    # five 11-03 stops were never claimed; 30 s (2/min bins) caught 5/5 and 2/2 on 11-03 and 18/18 on 11-02 with the
    # gate off, entry median 23-25 s against 13-18 s at 20 s.
    stop_window_s: float = 30.0
    stop_step_s: float = 5.0
    # A still step is lost below this absolute line score: the receiver's no-line level is 1.0-1.5 at every position
    # measured, so the floor does not follow the Quiet baseline.
    stop_floor: float = 2.0
    # APNEA when stop_lost_steps of the last stop_window_steps still steps are lost. 2 of 2 (about 20 s after the
    # stop) is the fast rule: 11-02 A 10/10, 0 false, 97 %, entry 18 s; 10-19 bed holds 10/11. The slow rule 9 of 11
    # (about 55 s) gave fewer APNEA entries during sleep (2 vs 36 per 6.4 h, no reference truth) but A 73 % and bed
    # holds 0/11; it stays selectable (`--stop-steps 9 11`). User decision 11-02 night: entry delay first.
    stop_window_steps: int = 2
    stop_lost_steps: int = 2
    # ...and only if breathing was seen before the loss: the median line of the stop_pre_steps still steps before
    # those stop_window_steps (2 min) is at least stop_pre_line_min. The same median over the latest stop_pre_steps
    # below it is WEAK: breathing too faint to claim a stop. Fewer than stop_pre_min_steps steps give no median.
    # 0.0 turns the gate off (11-03 replay): with it at 3.0 the judge held weak positions and 19-20/min breathing in
    # WEAK and claimed 11/18 (11-02) and 2/5 (11-03) stops; off, 18/18 and 5/5, at 4-5 false entries per session
    # against 2. 3.0 restores the gate (`--gate` is not exposed; set it here or in a replay variant).
    stop_pre_line_min: float = 0.0
    stop_pre_steps: int = 24
    stop_pre_min_steps: int = 12
    # The WEAK / stop gate ("was breathing seen before the loss") reads a line level. By default it is the
    # median of the 20 s stop-window lines over stop_pre_steps. At high rates (19-20/min) a 20 s window has
    # only ~6 cycles and resolves the line poorly, so that median stays below stop_pre_line_min and a real
    # stop is held in WEAK, never APNEA (2026-11-03 on-site). With this on, the gate reads the latest 60 s
    # window score instead (the confirmation window, which resolves 19-20/min cleanly): the loss run still
    # comes from the 20 s windows, so APNEA entry stays as fast while high-rate breathing is no longer hidden.
    gate_from_full_window: bool = False
    # A presence state (BREATHING, WEAK, APNEA) ends after this long without a 60 s line window and without motion:
    # the room is empty. Before this APNEA stayed on forever once the doll was switched off and people left
    # (10-21: 437 of 652 empty-room ticks APNEA). 0 turns it off.
    no_line_exit_s: float = 300.0
    stop_return_line: float = 3.0  # APNEA returns to BREATHING on stop_return_steps consecutive still steps at or above this
    stop_return_steps: int = 2
    waveform_band_hz: tuple[float, float] = (0.1, 0.6)  # the display waveform
    waveform_rate_hz: float = 20.0
    waveform_sections: int = 2  # cascaded 2nd-order Butterworth sections per band edge
    input_stale_s: float = 5.0  # no record for this long on a live source is "no input"
    # Records whose CSI is bit-identical to the previous one for this many frames in a row are a driver
    # freeze (10-23: packets, seq and RSSI kept moving while the IQ stayed fixed), not a still room: they
    # are dropped as input loss. 50 frames is 0.5 s at 100/s; healthy recordings never repeat a frame
    # (10-23 and 10-27 scans: distinct CSI count equal to the packet count in every 10 s block).
    frozen_frames: int = 50
    motion_band_hz: tuple[float, float] = (0.8, 5.0)
    motion_gate_ratio: float = 2.0
    # Lines the empty room itself carries (10-21 lab: 23-24/min; 11-03 meeting room: 21.7/min on every path, which
    # put the Quiet threshold at 4.4-5.1 instead of 2.5). A search-band bin at or above notch_ratio x the median
    # bin in at least notch_min_fraction of the calibration windows is a room line; bins within notch_width_rpm
    # of it are left out of the band maximum and the peak from then on. 2.5/min covers the Hann main lobe
    # (+-2 bins at 60 s), which spread the 21.7/min line into the 19 and 20/min bins.
    notch_ratio: float = 3.0
    notch_prominence: float = 2.0  # a line is at least this many times the bins three away (drift bumps are not)
    notch_min_fraction: float = 0.5
    notch_width_rpm: float = 2.5
    # How a Quiet baseline drops calibration windows that scored as a line (clip_baseline_windows). "all" drops
    # every window above the running threshold: on 11-03 that dropped 5 of 14 empty-room windows (2.9-5.9, slow
    # 5-9/min components and one 14/min) and put the threshold at 2.0, below the room, so the empty room itself
    # confirmed BREATHING. "band" drops only windows whose peak lies in the breathing band widened by one bin, so
    # the room's own slow and fast components stay in and lift the threshold. "off" drops motion windows only.
    baseline_clip: str = "all"
    # Which spectral peak a stop-rule step must have inside the breathing band (widened by one bin) to count as a
    # line; otherwise it is a lost step, whatever its score. "off": the score alone, so a 5-9/min room component
    # kept "breathing" alive (11-03). "step": the 20 s window's own search-band peak; measured 11-03, it is the
    # low-frequency drift in most steps and threw away 2 of 2 stops and 97 % of breathing ticks. "full": the
    # latest 60 s window's peak (1/min resolution), the same peak the BREATHING confirmation reads.
    stop_peak_band: str = "off"
    # The gate level when gate_from_full_window is a 60 s score, about 2.06 x the 20 s median (11-03, 807 ticks),
    # so stop_pre_line_min read on it opened the gate on 701/807 steps instead of 468/807. This is its own floor.
    gate_full_line_min: float = 6.0
    # Second APNEA path: this many consecutive 60 s windows without a line (score at or below the threshold or peak
    # out of band, motion windows excluded) while BREATHING or WEAK is APNEA, whatever the 20 s gate says. 0 turns
    # it off. 2 is about the pre-11-02 two-window rule (b5fc10f), which caught the 11-03 stops WEAK hid.
    stop_full_loss_windows: int = 0

    @property
    def stop_config(self) -> "JudgeConfig":
        """The same judge numbers on the stop rule's short windows."""
        return replace(self, window_s=self.stop_window_s, step_s=self.stop_step_s)


@dataclass(frozen=True)
class WindowScore:
    end: float
    score: float
    peak_rpm: float
    active_bins: int
    fill: float  # fraction of grid bins that held a record
    motion: float = 0.0
    # The search-band spectrum the score was read from, power over the median search bin, so a
    # Quiet baseline can re-read its calibration windows after it has found the room lines.
    search_rpm: np.ndarray = field(default_factory=lambda: np.zeros(0), compare=False, repr=False)
    search_power: np.ndarray = field(default_factory=lambda: np.zeros(0), compare=False, repr=False)

    def lines(self, config: "JudgeConfig") -> np.ndarray:
        """Search-band bins (rpm) at or above notch_ratio x the median bin that are a local
        maximum: a peaked line, not the slow drift that lifts the lowest bins together."""
        power = self.search_power

        if len(power) < 3:
            return self.search_rpm[:0]

        above = power >= config.notch_ratio
        peaked = np.ones(len(power), dtype=bool)
        peaked[1:] &= power[1:] >= power[:-1]
        peaked[:-1] &= power[:-1] >= power[1:]
        peaked[0] = False  # the lowest search bin is where drift ends up, never a line

        # ...and it stands out of its surroundings: the slow drift that lifts the low bins together has bumps
        # that are local maxima but no higher than the bins three away. Edges compare with themselves.
        index = np.arange(len(power))
        around = np.maximum(power[np.clip(index - 3, 0, len(power) - 1)], power[np.clip(index + 3, 0, len(power) - 1)])
        peaked &= power >= config.notch_prominence * around

        # A line between two bins (11-03: 21.7/min) lifts both; the neighbour of a peak is part of it.
        beside_peak = np.zeros(len(power), dtype=bool)
        beside_peak[1:] |= peaked[:-1]
        beside_peak[:-1] |= peaked[1:]

        return self.search_rpm[above & (peaked | beside_peak)]


@dataclass(frozen=True)
class Window:
    end: float
    score: WindowScore | None
    note: str  # why there is no score: "warming" or "no input"


def uniform_grid(times: np.ndarray, values: np.ndarray, start: float, duration_s: float,
                 rate_hz: float) -> tuple[np.ndarray, float]:
    """Bin-average onto a uniform grid; empty bins take the previous filled bin."""
    n = int(round(duration_s * rate_hz))
    index = np.floor((times - start) * rate_hz + 1e-6).astype(int)  # a record on a bin edge belongs to that bin
    inside = (index >= 0) & (index < n)
    index = index[inside]
    v = values[inside].astype(np.float64)
    bin_starts = np.flatnonzero(np.r_[True, index[1:] != index[:-1]])
    bin_lengths = np.diff(np.r_[bin_starts, len(index)])
    means = np.add.reduceat(v, bin_starts, axis=0) / bin_lengths[:, None]
    filled = index[bin_starts]
    source = np.maximum(np.searchsorted(filled, np.arange(n), side="right") - 1, 0)
    return means[source], len(filled) / n


def peak_in_band(peak_rpm: float, config: JudgeConfig, window_s: float) -> bool:
    """Whether a spectral peak lies in the breathing band widened by one FFT bin of a `window_s` window."""
    bin_rpm = 60.0 / window_s
    low, high = config.breathing_band_rpm
    return low - bin_rpm <= peak_rpm <= high + bin_rpm


def kept_bins(rpm: np.ndarray, notch_rpm: tuple[float, ...], config: JudgeConfig) -> np.ndarray:
    """Bins farther than notch_width_rpm from every room line."""
    keep = np.ones(len(rpm), dtype=bool)

    for line in notch_rpm:
        keep &= np.abs(rpm - line) > config.notch_width_rpm

    return keep


def score_from_spectrum(search_rpm: np.ndarray, normalized: np.ndarray, config: JudgeConfig,
                        notch_rpm: tuple[float, ...] = ()) -> tuple[float, float]:
    """(score, peak rpm) of a search-band spectrum already divided by its median bin. The band
    maximum and the peak skip the room lines; a window left without band bins scores zero."""
    keep = kept_bins(search_rpm, notch_rpm, config)
    band = keep & (search_rpm >= config.breathing_band_rpm[0]) & (search_rpm <= config.breathing_band_rpm[1])

    if not band.any() or not keep.any():
        return 0.0, 0.0

    score = float(normalized[band].max())
    peak_rpm = float(search_rpm[keep][np.argmax(normalized[keep])])
    return score, peak_rpm


def score_window(times: np.ndarray, amplitude: np.ndarray, end: float, config: JudgeConfig,
                 notch_rpm: tuple[float, ...] = ()) -> WindowScore:
    """`amplitude` is records x subcarriers for the records inside [end - window_s, end)."""
    active = amplitude.mean(axis=0) >= config.min_mean_amplitude
    grid, fill = uniform_grid(times, amplitude[:, active], end - config.window_s, config.window_s, config.rate_hz)
    z = (grid - grid.mean(axis=0)) / (grid.std(axis=0) + 1e-9)
    z = z - z.mean(axis=0)
    taper = np.hanning(len(z))[:, None]
    power = (np.abs(np.fft.rfft(z * taper, axis=0)) ** 2).mean(axis=1)
    rpm = np.fft.rfftfreq(len(z), d=1.0 / config.rate_hz) * 60.0

    low, high = config.search_band_hz
    search = (rpm >= low * 60.0) & (rpm <= high * 60.0)
    noise = np.median(power[search])

    if noise <= 0.0:  # a flat window scores zero
        return WindowScore(end=end, score=0.0, peak_rpm=0.0, active_bins=int(active.sum()), fill=fill,
                           motion=motion_rms(grid, config))

    search_rpm = rpm[search]
    normalized = power[search] / noise
    score, peak_rpm = score_from_spectrum(search_rpm, normalized, config, notch_rpm)
    return WindowScore(end=end, score=score, peak_rpm=peak_rpm, active_bins=int(active.sum()), fill=fill,
                       motion=motion_rms(grid, config), search_rpm=search_rpm, search_power=normalized)


def motion_rms(grid: np.ndarray, config: JudgeConfig) -> float:
    """Relative-amplitude RMS (%) of the window inside motion_band_hz, averaged over subcarriers."""
    rel = grid / (grid.mean(axis=0) + 1e-9) - 1.0
    spec = np.fft.rfft(rel * np.hanning(len(rel))[:, None], axis=0)
    hz = np.fft.rfftfreq(len(rel), d=1.0 / config.rate_hz)
    low, high = config.motion_band_hz
    spec[(hz < low) | (hz >= high)] = 0.0
    return float(100.0 * np.sqrt((np.fft.irfft(spec, n=len(rel), axis=0) ** 2).mean()))


class Windower:
    """Buffers (time, amplitude) and scores one window at every step_s boundary crossed."""

    def __init__(self, config: JudgeConfig, notch_rpm: tuple[float, ...] = ()) -> None:
        self._config = config
        self._notch_rpm = notch_rpm
        self._times: deque[float] = deque()
        self._amplitudes: deque[np.ndarray] = deque()
        self._boundary: float | None = None
        self._first_time: float | None = None

    def feed(self, time: float, amplitude: np.ndarray) -> Window | None:
        step = self._config.step_s
        boundary = math.floor(time / step) * step

        if self._boundary is None:
            self._boundary = boundary
            self._first_time = time

        self._times.append(time)
        self._amplitudes.append(amplitude)

        if boundary <= self._boundary:
            return None

        self._boundary = boundary
        start = boundary - self._config.window_s

        while self._times and self._times[0] < start:
            self._times.popleft()
            self._amplitudes.popleft()

        inside = sum(1 for t in self._times if t < boundary)
        note = "warming" if self._first_time > start else "no input"

        if inside == 0:
            return Window(boundary, None, note)

        times = np.fromiter(self._times, dtype=np.float64, count=len(self._times))[:inside]
        amplitude = np.stack([self._amplitudes[i] for i in range(inside)])
        score = score_window(times, amplitude, boundary, self._config, self._notch_rpm)

        if score.fill < self._config.min_fill:
            return Window(boundary, None, note)

        return Window(boundary, score, "")


def window_scores(records: Iterable[CsiRecord], config: JudgeConfig,
                  notch_rpm: tuple[float, ...] = ()) -> Iterator[WindowScore]:
    """The score of every scorable window of a record stream, in order."""
    windower = Windower(config, notch_rpm)

    for record in records:
        window = windower.feed(record.time, np.abs(record.h))

        if window is not None and window.score is not None:
            yield window.score


@dataclass(frozen=True)
class ExcludedWindow:
    """A calibration window the Quiet baseline did not learn from, and why."""

    end: float
    score: float
    motion: float
    reason: str

    def to_dict(self) -> dict:
        return {"end": self.end, "score": self.score, "motion": self.motion, "reason": self.reason}

    @classmethod
    def from_dict(cls, data: dict) -> "ExcludedWindow":
        return cls(end=float(data["end"]), score=float(data["score"]), motion=float(data["motion"]), reason=str(data["reason"]))


@dataclass(frozen=True)
class QuietBaseline:
    """Window scores recorded at the judge's place with no breathing source; the threshold
    is median + k * MAD so one noisy window does not set it. `from_windows` first finds the
    lines the room carries on its own (`room_lines`, kept in `notch_rpm` and skipped by every
    score read against this baseline), re-reads the windows without them, then drops the windows
    that were still not quiet (see `clip_baseline_windows`) and lists them in `excluded`."""

    scores: tuple[float, ...]
    k: float
    min_ratio: float
    cover_ratio: float = 0.0  # threshold is also at least this x the highest kept score (0: off)
    motions: tuple[float, ...] = ()
    excluded: tuple[ExcludedWindow, ...] = ()
    window_s: float | None = None  # window length the scores were taken on; None in files written before 10-27
    notch_rpm: tuple[float, ...] = ()  # room lines (rpm) found in the calibration; empty in files written before 11-03
    # Room lines inside the breathing band (widened by notch_width_rpm). They are not notched: notching them would
    # hide a breather at that rate (11-03: a 21.7/min wind line would have taken 19-20/min out of the 10-20 band).
    # A baseline with band lines is refused by the CLI; the cause in the room has to go first.
    band_lines: tuple[float, ...] = ()

    @property
    def motion_level(self) -> float | None:
        return float(np.median(self.motions)) if self.motions else None

    def motion_threshold(self, config: JudgeConfig) -> float:
        """Windows above this are motion. Infinite when the gate is off or the baseline has no motion levels."""
        if config.motion_gate_ratio <= 0.0 or self.motion_level is None:
            return math.inf

        return config.motion_gate_ratio * self.motion_level

    @property
    def median(self) -> float:
        return float(np.median(self.scores))

    @property
    def mad(self) -> float:
        return float(np.median(np.abs(np.array(self.scores) - self.median)))

    @property
    def threshold(self) -> float:
        return max(self.median + self.k * self.mad, self.min_ratio * self.median, self.cover_ratio * max(self.scores))

    @classmethod
    def from_scores(cls, scores: Iterable[float], config: JudgeConfig) -> "QuietBaseline":
        scores = tuple(scores)

        if not scores:
            raise ValueError(f"baseline needs more than {config.window_s:.0f} s of records")

        return cls(scores=scores, k=config.baseline_k, min_ratio=config.baseline_min_ratio,
                   cover_ratio=config.baseline_cover_ratio)

    @classmethod
    def from_windows(cls, windows: Iterable[WindowScore], config: JudgeConfig) -> "QuietBaseline":
        windows = tuple(windows)

        if not windows:
            raise ValueError(f"baseline needs more than {config.window_s:.0f} s of records")

        notch_rpm, band_lines = room_lines(windows, config)

        if notch_rpm:
            windows = tuple(rescored(w, config, notch_rpm) for w in windows)

        kept, excluded = clip_baseline_windows(windows, config)
        quiet = cls.from_scores((w.score for w in kept), config)
        return cls(scores=quiet.scores, k=quiet.k, min_ratio=quiet.min_ratio, cover_ratio=quiet.cover_ratio,
                   motions=tuple(w.motion for w in kept), excluded=excluded, window_s=config.window_s,
                   notch_rpm=notch_rpm, band_lines=band_lines)

    @classmethod
    def from_records(cls, records: Iterable[CsiRecord], config: JudgeConfig) -> "QuietBaseline":
        return cls.from_windows(window_scores(records, config), config)

    def to_dict(self) -> dict:
        return {"k": self.k, "min_ratio": self.min_ratio, "cover_ratio": self.cover_ratio, "median": self.median, "mad": self.mad,
                "threshold": self.threshold, "scores": list(self.scores), "motions": list(self.motions),
                "excluded": [w.to_dict() for w in self.excluded], "window_s": self.window_s,
                "notch_rpm": list(self.notch_rpm), "band_lines": list(self.band_lines)}

    def to_json(self) -> str:
        return json.dumps(self.to_dict())

    @classmethod
    def from_dict(cls, data: dict) -> "QuietBaseline":
        """Files written before 11-02 also hold a `fast_return` baseline; nothing reads it now."""
        window_s = data.get("window_s")
        return cls(scores=tuple(float(s) for s in data["scores"]), k=float(data["k"]), min_ratio=float(data["min_ratio"]),
                   cover_ratio=float(data.get("cover_ratio", 0.0)),
                   motions=tuple(float(m) for m in data.get("motions", ())),
                   excluded=tuple(ExcludedWindow.from_dict(w) for w in data.get("excluded", ())),
                   window_s=None if window_s is None else float(window_s),
                   notch_rpm=tuple(float(r) for r in data.get("notch_rpm", ())),
                   band_lines=tuple(float(r) for r in data.get("band_lines", ())))

    @classmethod
    def from_json(cls, text: str) -> "QuietBaseline":
        return cls.from_dict(json.loads(text))


def room_lines(windows: tuple[WindowScore, ...], config: JudgeConfig) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """Search-band bins (rpm, 0.1 resolution) that are a line in at least notch_min_fraction of
    the calibration windows: something in the room, not a chest, that beats at that rate. Returns
    (lines to notch, lines inside the breathing band widened by notch_width_rpm)."""
    counts: dict[float, int] = {}

    for window in windows:
        for rpm in window.lines(config):
            key = round(float(rpm), 1)
            counts[key] = counts.get(key, 0) + 1

    needed = max(1, math.ceil(config.notch_min_fraction * len(windows)))
    lines = sorted(rpm for rpm, count in counts.items() if count >= needed)
    low, high = config.breathing_band_rpm
    notch: list[float] = []
    in_band: list[float] = []

    # Adjacent bins are one line (a line between two bins lifts both); the line goes where any of its bins goes.
    cluster: list[float] = []

    for rpm in lines + [math.inf]:
        if cluster and rpm - cluster[-1] > 1.1:
            touches_band = any(low - config.notch_width_rpm <= r <= high + config.notch_width_rpm for r in cluster)
            (in_band if touches_band else notch).extend(cluster)
            cluster = []

        if rpm != math.inf:
            cluster.append(rpm)

    return tuple(notch), tuple(in_band)


def rescored(window: WindowScore, config: JudgeConfig, notch_rpm: tuple[float, ...]) -> WindowScore:
    """The same window read again with the room lines skipped."""
    if len(window.search_rpm) == 0:
        return window

    score, peak_rpm = score_from_spectrum(window.search_rpm, window.search_power, config, notch_rpm)
    return replace(window, score=score, peak_rpm=peak_rpm)


def clip_baseline_windows(windows: Iterable[WindowScore],
                          config: JudgeConfig) -> tuple[list[WindowScore], tuple[ExcludedWindow, ...]]:
    """Splits calibration windows into the ones a Quiet baseline may learn from and the ones it
    must not.

    Motion first: a window whose motion RMS is above `motion_gate_ratio` x the median motion of
    all windows is dropped, because a moving body stirs the breathing band as well. Then lines:
    a window whose score is above the threshold the remaining windows would give (median + k *
    MAD, floored by min_ratio) is dropped, and this repeats until no kept window would count as
    a line against the baseline it is part of. `baseline_clip` narrows this to windows whose
    peak lies in the breathing band ("band") or turns it off ("off"). Dropping stops at
    `baseline_keep_ratio` of the windows; the highest offenders go first."""
    kept = list(windows)
    floor = max(1, math.ceil(config.baseline_keep_ratio * len(kept)))
    excluded: list[ExcludedWindow] = []

    def drop(candidates: list[WindowScore], reason: str) -> None:
        room = len(kept) - floor
        dropped = set(candidates[:room])

        for window in candidates[:room]:
            excluded.append(ExcludedWindow(window.end, window.score, window.motion, reason.format(window=window)))

        kept[:] = [w for w in kept if w not in dropped]

    if config.motion_gate_ratio > 0.0:
        motion_limit = config.motion_gate_ratio * float(np.median([w.motion for w in kept]))
        moving = sorted((w for w in kept if w.motion > motion_limit), key=lambda w: w.motion, reverse=True)
        drop(moving, f"motion {{window.motion:.2f}} > {motion_limit:.2f}")

    def clippable(window: WindowScore) -> bool:
        if config.baseline_clip == "band":
            return peak_in_band(window.peak_rpm, config, config.window_s)

        return config.baseline_clip == "all"

    while config.baseline_clip != "off" and len(kept) > floor:
        quiet = QuietBaseline.from_scores((w.score for w in kept), config)
        lines = sorted((w for w in kept if w.score > quiet.threshold and clippable(w)), key=lambda w: w.score, reverse=True)

        if not lines:
            break

        drop(lines, f"line {{window.score:.2f}} > {quiet.threshold:.2f}")

    excluded.sort(key=lambda w: w.end)
    return kept, tuple(excluded)
