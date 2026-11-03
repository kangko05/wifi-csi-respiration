"""Ground truth of the 11-02 doll recordings (room 2 node 2) and the accuracy row of one judge replay.

The doll ran a fixed pattern from each doll-on marker: BREATH_S of breathing then a stop, CYCLE_S per
cycle. The doll's own clock was not recorded. The marker was pressed on the laptop after the doll had
been started from the iPad: a 20 s window score at 2 s steps folded over the ten A cycles puts the
breathing at -14..+86 s of each cycle (the 11-02 docs assumed 0..+100), so ON_LAG_S shifts every cycle
and the edges are known to about +-5 s. Tick accuracies drop MARGIN_S at each boundary. Times are unix
seconds; the day is 2026-11-02 KST.
"""

import datetime as dt
import statistics
from dataclasses import dataclass

from breathing.judge import State, Tick

TZ = dt.timezone(dt.timedelta(hours=9))
DAY = dt.date(2026, 11, 2)
BREATH_S = 100.0
CYCLE_S = 250.0
ON_LAG_S = 14.0  # the doll started this long before its doll-on marker (measured on A, see above)
MARGIN_S = 10.0

CALIBRATE = "20261102_114337_demo_calibrate"
SESSION1 = "20261102_115648_demo"
SESSION2 = "20261102_121157_demo"


def clock(hms: str) -> float:
    return dt.datetime.combine(DAY, dt.time.fromisoformat(hms), TZ).timestamp()


def fmt(t: float) -> str:
    return dt.datetime.fromtimestamp(t, TZ).strftime("%H:%M:%S")


@dataclass(frozen=True)
class Interval:
    start: float
    end: float

    def trimmed(self, start_margin: float = MARGIN_S, end_margin: float = MARGIN_S) -> "Interval":
        return Interval(self.start + start_margin, self.end - end_margin)

    def holds(self, t: float) -> bool:
        return self.start <= t < self.end


@dataclass(frozen=True)
class Truth:
    """Breathing and stop intervals of one recording span."""

    name: str
    breathing: tuple[Interval, ...]
    stops: tuple[Interval, ...]


def pattern(name: str, on_hms: str, cycles: int) -> Truth:
    on = clock(on_hms) - ON_LAG_S
    breathing = []
    stops = []

    for k in range(cycles):
        cycle_start = on + k * CYCLE_S
        breathing.append(Interval(cycle_start, cycle_start + BREATH_S))
        stops.append(Interval(cycle_start + BREATH_S, cycle_start + CYCLE_S))

    return Truth(name, tuple(breathing), tuple(stops))


CALIBRATION = Interval(clock("11:44:38"), clock("11:47:38"))
S1 = Truth("S1 continuous", (Interval(clock("11:58:40"), clock("12:10:16")),), ())
A = pattern("A morning spot", "12:21:26", 10)
B = pattern("B dressed", "13:07:27", 5)
C = pattern("C undressed+moved", "13:34:31", 3)


@dataclass(frozen=True)
class AccuracyRow:
    caught: int
    stops: int
    delays: tuple[float, ...]
    returns: tuple[float, ...]  # first BREATHING tick after each resume minus the resume time
    false_entries: tuple[float, ...]  # times of APNEA entries inside trimmed breathing intervals
    flutter_entries: int  # APNEA entries held 30 s or less
    breathing_ticks: int
    breathing_ok: int
    stop_ticks: int
    stop_ok: int
    late60_ticks: int
    late60_ok: int
    late120_ticks: int
    late120_ok: int

    @property
    def delay_text(self) -> str:
        return span_text(self.delays)

    @property
    def return_text(self) -> str:
        return span_text(self.returns)

    def pct(self, ok: int, total: int) -> str:
        return f"{100.0 * ok / total:3.0f}%" if total else "  -"

    @property
    def overall(self) -> str:
        return self.pct(self.breathing_ok + self.stop_ok, self.breathing_ticks + self.stop_ticks)


def span_text(values: tuple[float, ...]) -> str:
    if not values:
        return "-"

    return f"{statistics.median(values):.0f} s ({min(values):.0f}~{max(values):.0f})"


def apnea_entries(ticks: list[Tick]) -> list[tuple[float, float, str]]:
    """(entry time, hold seconds, reason) of every APNEA entry; the last hold may run to the end."""
    entries = []

    for i, tick in enumerate(ticks):
        if tick.state is not State.APNEA or (i > 0 and ticks[i - 1].state is State.APNEA):
            continue

        left = next((u.time for u in ticks[i + 1:] if u.state is not State.APNEA), ticks[-1].time)
        entries.append((tick.time, left - tick.time, tick.reason))

    return entries


def accuracy(ticks: list[Tick], truths: tuple[Truth, ...]) -> AccuracyRow:
    """Ticks are the judge's input_ok ticks over a span that covers every truth."""
    ticks = [t for t in ticks if t.input_ok]
    entries = apnea_entries(ticks)
    breathing = [i.trimmed() for truth in truths for i in truth.breathing]
    stops = [i for truth in truths for i in truth.stops]

    caught = 0
    delays = []

    for stop in stops:
        first = next((t for t in ticks if stop.holds(t.time) and t.state is State.APNEA), None)

        if first is not None:
            caught += 1
            delays.append(first.time - stop.start)

    returns = []

    for truth in truths:
        for stop, resume in zip(truth.stops, truth.breathing[1:]):
            # the resume after a stop: the first BREATHING tick inside that breathing phase
            first = next((t for t in ticks if resume.holds(t.time) and t.state is State.BREATHING), None)

            if first is not None:
                returns.append(first.time - resume.start)

    false_entries = tuple(e[0] for e in entries if any(i.holds(e[0]) for i in breathing))
    flutter = sum(1 for e in entries if e[1] <= 30.0)

    def count(intervals: list[Interval], state: State) -> tuple[int, int]:
        inside = [t for t in ticks if any(i.holds(t.time) for i in intervals)]
        return len(inside), sum(1 for t in inside if t.state is state)

    breathing_ticks, breathing_ok = count(breathing, State.BREATHING)
    stop_ticks, stop_ok = count([s.trimmed() for s in stops], State.APNEA)
    late60_ticks, late60_ok = count([s.trimmed(60.0) for s in stops], State.APNEA)
    late120_ticks, late120_ok = count([s.trimmed(120.0) for s in stops], State.APNEA)

    return AccuracyRow(caught, len(stops), tuple(delays), tuple(returns), false_entries, flutter, breathing_ticks, breathing_ok,
                       stop_ticks, stop_ok, late60_ticks, late60_ok, late120_ticks, late120_ok)


HEADER = (f"{'설정':<26} {'멈춤 잡음':>7} {'진입 지연 중앙(범위)':>20} {'복귀 지연 중앙(범위)':>20} {'호흡 중 거짓':>8} "
          f"{'깜빡임(≤30 s)':>10} {'호흡 틱 BREATHING':>14} {'멈춤 틱 APNEA':>10} {'60 s 뒤':>7} {'120 s 뒤':>8} {'전체':>6}")


def row_text(label: str, row: AccuracyRow) -> str:
    text = (f"{label:<26} {row.caught:>3}/{row.stops:<3} {row.delay_text:>20} {row.return_text:>20} {len(row.false_entries):>8} "
            f"{row.flutter_entries:>10} {row.pct(row.breathing_ok, row.breathing_ticks):>14} "
            f"{row.pct(row.stop_ok, row.stop_ticks):>10} {row.pct(row.late60_ok, row.late60_ticks):>7} "
            f"{row.pct(row.late120_ok, row.late120_ticks):>8} {row.overall:>6}")

    if row.false_entries:
        text += "   false at " + ", ".join(fmt(t) for t in row.false_entries)

    return text
