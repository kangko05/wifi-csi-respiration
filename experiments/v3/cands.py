"""v3 step 1 (2026-12-09): how far each feature, per input branch, separates breath candidates from non-breath periodic
candidates, on the owner's people units with holds. respiration/ and the older experiments are imported, never changed.

Truth comes from the breath -> hold change. For every hold of 15 s or more (hold = [a, b], L = b - a - 3):
  hold segment  [a + 3, b]
  pre segment   [a - 3 - L, a - 3]; the pair is dropped when it overlaps another hold or starts before the unit
Per link, branch and processing, the candidates of a segment are every local peak, 6..30 /min, of the summed spectrum
S(f) = sum over channels of the mean square of a least-squares sine + cosine fit at f (segment mean removed), read at
the true sample times on a 0.25 /min grid. A pre candidate at f gets ratio = S_hold(f) / S_pre(f):
  <= 0.25 breath (1), >= 0.5 not breath (0), between no label (-1). Every hold candidate is not breath (0).

Branches, each on its own (no value passes between them):
  amp    |H| per non-dead bin, pipeline.gain_correct over the pair's span
  cir    taps 0..3 (real, imag) of waveform._ht20_taps on H with its per-packet least-squares phase line removed
  phase  the same line removed, per carrier, the carrier's fixed phase over the pair's span taken out before the angle
Processing: "sg" = 100 Hz grid (value of the nearest packet, no interpolation) then pipeline.smooth (order 3,
1.0 s amp/phase, 0.31 s cir); "raw" = the packets as they are (Fourier at packet times, time-domain values on the
nearest-packet 100 Hz grid).

    H4_OUT=... H4_PT=... python -B cands.py list | all | <unit id>   -> $H4_OUT/v3/units/<unit>.tsv, <unit>.pairs.tsv
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "experiments" / "human_public"))
import lib  # noqa: E402  first: thread env, respiration path

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

import h4_fit  # noqa: E402
import home  # noqa: E402
import own  # noqa: E402
import pipeline  # noqa: E402
import waveform  # noqa: E402

sys.path.insert(0, str(REPO / "experiments" / "human_ext"))
import sg_extract  # noqa: E402

OUT = Path(os.environ["H4_OUT"]) / "v3"
UNITS = OUT / "units"

MIN_HOLD_S, SETTLE_S = 15.0, 3.0
BAND = (6.0, 30.0)  # /min
STEP = 0.25  # /min
BREATH_MAX, OTHER_MIN = 0.25, 0.5
GRID_HZ = 100.0
SG_S = {"amp": 1.0, "cir": 0.31, "phase": 1.0}
SG_ORDER = 3
MAX_GAP_S = 1.0
RING = np.r_[-8:-2, 3:9]  # cells of 1/L away, as features.Spectrum's stand_out ring (floor_bins 8, skip 2)
NEAR = np.linspace(-0.5, 0.5, 5)  # cells of 1/L around 2f and f/2

ID = ("unit", "person", "group", "link", "hold", "hold_s", "seg", "branch", "proc", "f_min", "power", "power_hold", "ratio", "label")
PER_CHANNEL = ("so", "rep", "cv", "count", "amp_cv", "rise", "rise_sd", "h2", "sub")
WHOLE = ("so_sum", "coh", "pattern2", "n_ch")
COLUMNS = ID + tuple(f"{n}_{s}" for n in PER_CHANNEL for s in ("med", "q4")) + WHOLE
PAIR_COLUMNS = ("unit", "group", "link", "hold", "hold_s", "kept", "why", "n_pre", "n_hold", "dt_med_ms", "gap_max_s")


# ---------- reading packets ----------

def unit_specs():
    """[(uid, group, links, holds, span)] for the criterion's 39 owner units (h4_fit.own_units)."""
    return [(uid, group, tuple(paths), holds, span) for uid, group, paths, holds, span, _ in h4_fit.own_units()]


def sources(uid, links, lo, hi):
    s = own.sessions()
    if uid in s:
        return {s[uid]["link"]: own.source(s[uid]["read"])}
    session, chunk = uid.rsplit(".", 1)
    a, b = sg_extract.NIGHT[chunk]
    return {k: home.batches(session, k, max(a, lo), min(b, hi)) for k in links}


def packets(batches, lo, hi):
    """Batches -> dict of arrays for host times in [lo, hi]; board time unwrapped per boot, in seconds."""
    keep = {k: [] for k in ("host", "board", "boot", "csi", "agc", "fft")}
    for b in batches:
        host = b.host_ns.astype(np.float64) / 1e9
        m = (host >= lo) & (host <= hi)
        if not m.any():
            continue
        keep["host"].append(host[m]), keep["board"].append(b.board_time_us.astype(np.int64)[m])
        keep["boot"].append(np.full(int(m.sum()), b.boot_id)), keep["csi"].append(b.csi[m])
        keep["agc"].append(b.agc[m]), keep["fft"].append(b.fft_gain[m])
    if not keep["host"]:
        return None
    p = {k: np.concatenate(v) for k, v in keep.items()}
    board = p["board"].copy()
    for boot in np.unique(p["boot"]):
        i = np.flatnonzero(p["boot"] == boot)
        wraps = np.r_[0, np.cumsum(np.diff(board[i]) < -(1 << 31))]
        board[i] = board[i] + wraps * (1 << 32)
    p["board"] = board / 1e6
    return p


# ---------- branches ----------

def branches(p):
    """Packets of one pair span -> {branch: (n, C) real channels}. Each branch is computed on its own."""
    h = p["csi"].astype(np.complex128)
    out = {}
    live = np.flatnonzero(np.abs(h).max(axis=0) > 0)
    amp, _ = pipeline.gain_correct(np.abs(h[:, live]), p["agc"], p["fft"])
    out["amp"] = amp

    levels = np.abs(h).mean(axis=0)
    active = np.flatnonzero(levels > 0.05 * levels.max())
    active = active[active != 28]  # as waveform.measure: no channel estimate in the HT20 DC bin
    carriers = active - 28
    k = carriers - carriers.mean()
    ph = np.unwrap(np.angle(h[:, active]), axis=1)
    slope = ph @ k / np.dot(k, k)
    aligned = h[:, active] * np.exp(-1j * (ph.mean(axis=1, keepdims=True) + slope[:, None] * k))
    taps = waveform._ht20_taps(aligned, carriers)[:, :4]
    out["cir"] = np.c_[taps.real, taps.imag]
    still = aligned.mean(axis=0)
    out["phase"] = np.angle(aligned * np.conj(still / (np.abs(still) + 1e-12)))
    return out


def nearest_grid(t, x):
    """Value of the nearest packet at each 100 Hz grid time from the first packet (no interpolation)."""
    grid = np.arange(int(np.floor((t[-1] - t[0]) * GRID_HZ)) + 1) / GRID_HZ + t[0]
    r = np.clip(np.searchsorted(t, grid), 1, len(t) - 1)
    near = np.where(grid - t[r - 1] <= t[r] - grid, r - 1, r)
    return grid, x[near]


# ---------- spectrum and candidates ----------

def fit_power(t, x, hz):
    """Mean square of the least-squares sine + cosine fit at each frequency, per channel. x mean-removed. -> (F, C)."""
    w = 2 * np.pi * np.outer(hz, t)
    c, s = np.cos(w), np.sin(w)
    cc, ss, cs = (c * c).sum(1), (s * s).sum(1), (c * s).sum(1)
    xc, xs = c @ x, s @ x
    det = (cc * ss - cs * cs)[:, None]
    a = (ss[:, None] * xc - cs[:, None] * xs) / det
    b = (cc[:, None] * xs - cs[:, None] * xc) / det
    return 0.5 * (a * a + b * b)


def components(t, x, hz):
    """Hann-weighted Fourier component at hz per channel, weighted mean removed (shape.py rate_coherence)."""
    span = t[-1] - t[0]
    w = 0.5 - 0.5 * np.cos(2 * np.pi * (t - t[0]) / span) if span > 0 else np.ones(len(t))
    centred = x - (w @ x) / w.sum()
    return (np.exp(-2j * np.pi * hz * (t - t[0])) * w) @ centred


def peaks(spec):
    """Local maxima inside BAND of a spectrum read on FREQ (one cell beyond each end), as features.Spectrum.is_peak."""
    i = np.arange(1, len(spec) - 1)
    return i[(spec[i] >= spec[i - 1]) & (spec[i] > spec[i + 1])]


FREQ = np.arange(BAND[0] - STEP, BAND[1] + STEP + 1e-9, STEP)  # /min


# ---------- features ----------

def lag_corr(y, lag):
    """shape.py correlation_at_lag: energy-normalised autocorrelation at a fractional lag, per channel. y (T, C)."""
    lo = int(np.floor(lag))
    if lo + 1 >= len(y) - 2:
        return np.full(y.shape[1], np.nan)
    z = y - y.mean(axis=0)
    e = (z * z).sum(axis=0)
    a = (z[lo:] * z[:len(z) - lo]).sum(axis=0) / np.where(e > 0, e, np.nan)
    b = (z[lo + 1:] * z[:len(z) - lo - 1]).sum(axis=0) / np.where(e > 0, e, np.nan)
    return a + (lag - lo) * (b - a)


def breaths(y, fs, period_s):
    """features.breaths without the band passes: tops, troughs, rise and depth read on y itself. -> 5 values or nan."""
    tops, _ = signal.find_peaks(y, distance=max(1, int(0.6 * period_s * fs)))
    if len(tops) < 4:
        return (np.nan,) * 5
    gaps = np.diff(tops) / fs
    half = max(1, int(0.25 * period_s * fs))
    rises, depths = [], []
    for a, b in zip(tops[:-1], tops[1:]):
        lo = a + int(np.argmin(y[a:b]))
        hi_a = max(0, a - half) + int(np.argmax(y[max(0, a - half):a + half + 1]))
        hi_b = max(0, b - half) + int(np.argmax(y[max(0, b - half):b + half + 1]))
        if hi_b > hi_a:
            rises.append((hi_b - lo) / (hi_b - hi_a))
            depths.append(0.5 * (y[hi_a] + y[hi_b]) - y[lo])
    cv, count = float(gaps.std() / gaps.mean()), float(len(gaps) * period_s / (len(y) / fs))
    if len(rises) < 3:
        return cv, count, np.nan, np.nan, np.nan
    rises, depths = np.array(rises), np.array(depths)
    amp_cv = float(depths.std() / depths.mean()) if depths.mean() > 0 else np.nan
    return cv, count, amp_cv, float(abs(rises.mean() - 0.5)), float(rises.std())


def med_q4(v):
    v = v[np.isfinite(v)]
    if not len(v):
        return np.nan, np.nan
    return float(np.median(v)), float(v[v >= np.quantile(v, 0.75)].mean())


class Segment:
    """One segment of one branch and processing: fourier samples (tf, xf) and the 100 Hz series y for time-domain values."""

    def __init__(self, t, x, branch, proc):
        x = x - x.mean(axis=0)
        grid, g = nearest_grid(t, x)
        if proc == "sg":
            g = pipeline.smooth(g, int(SG_S[branch] * GRID_HZ) // 2 * 2 + 1, SG_ORDER)
            g = g - g.mean(axis=0)
            self.tf, self.xf = grid - grid[0], g
        else:
            self.tf, self.xf = t - t[0], x
        self.y = g
        self.L = self.tf[-1]
        self.spec_ch = fit_power(self.tf, self.xf, FREQ / 60)
        self.spec = self.spec_ch.sum(axis=1)

    def power_at(self, f_hz):
        return fit_power(self.tf, self.xf, np.atleast_1d(f_hz))

    def features(self, f_hz):
        cell = 1.0 / self.L
        ring = f_hz + RING * cell
        ring = ring[ring > cell]
        p = self.power_at(np.r_[f_hz, ring, 2 * f_hz + NEAR * cell, f_hz / 2 + NEAR * cell])
        p0, pr = p[0], p[1:1 + len(ring)]
        p2, ph = p[1 + len(ring):6 + len(ring)], p[6 + len(ring):]
        with np.errstate(divide="ignore", invalid="ignore"):
            so = p0 / np.median(pr, axis=0)
            h2 = p2.max(axis=0) / p0
            sub = ph.max(axis=0) / p0
            so_sum = p0.sum() / np.median(pr.sum(axis=1))
        period = 1.0 / f_hz
        rep = lag_corr(self.y, period * GRID_HZ) - lag_corr(self.y, 0.5 * period * GRID_HZ)
        br = np.array([breaths(self.y[:, k], GRID_HZ, period) for k in range(self.y.shape[1])])
        c = components(self.tf, self.xf, f_hz)
        den = (np.abs(c) ** 2).sum()
        coh = float(np.abs((c ** 2).sum()) / den) if den > 0 else np.nan
        per = {"so": so, "rep": rep, "cv": br[:, 0], "count": br[:, 1], "amp_cv": br[:, 2], "rise": br[:, 3],
               "rise_sd": br[:, 4], "h2": h2, "sub": sub}
        out = [v for n in PER_CHANNEL for v in med_q4(np.asarray(per[n], float))]
        return out + [float(so_sum), coh, self.pattern2(f_hz), self.xf.shape[1]]

    def pattern2(self, f_hz):
        """shape.py pattern_kept with two parts: |v_a^H v_b| / (|v_a| |v_b|) of the per-channel components."""
        mid = self.tf[-1] / 2
        v = []
        for m in (self.tf < mid, self.tf >= mid):
            if m.sum() < 4:
                return np.nan
            v.append(components(self.tf[m], self.xf[m], f_hz))
        na, nb = np.linalg.norm(v[0]), np.linalg.norm(v[1])
        return float(abs(np.vdot(v[0], v[1])) / (na * nb)) if na > 0 and nb > 0 else np.nan


# ---------- one unit ----------

def pairs(holds, start):
    """[(index, a, b, pre_lo, pre_hi, why)] for holds >= MIN_HOLD_S; why is '' for a kept pair."""
    out = []
    for i, (a, b, note) in enumerate(holds):
        if b - a < MIN_HOLD_S:
            continue
        L = b - a - SETTLE_S
        lo, hi = a - SETTLE_S - L, a - SETTLE_S
        why = ""
        if "제외" in note or "숨 쉼" in note:
            why = "note: " + note
        elif lo < start:
            why = "직전 구간이 단위 시작 앞"
        elif any(j != i and x < hi and y > lo for j, (x, y, _) in enumerate(holds)):
            why = "직전 구간이 다른 참기와 겹침"
        out.append((i, a, b, lo, hi, why))
    return out


def run(uid):
    UNITS.mkdir(parents=True, exist_ok=True)
    done = UNITS / f"{uid}.tsv"
    if done.exists():
        return uid, "skip"
    spec = next(u for u in unit_specs() if u[0] == uid)
    _, group, links, holds, span = spec
    todo = pairs(holds, span[0] if span else -np.inf)
    lo = min((p[3] for p in todo), default=0) - 2
    hi = max((p[2] for p in todo), default=0) + 2
    rows, plog = [], []
    for link, src in sources(uid, links, lo, hi).items():
        pk = packets(src, lo, hi)
        first = pk["host"][0] if pk is not None else np.inf
        for i, a, b, plo, phi, why in todo:
            hold_s = round(b - a, 2)
            base = (uid, group, link, i, hold_s)
            if not why and pk is None:
                why = "패킷 없음"
            if not why and span is None and plo < first:
                why = "직전 구간이 녹화 시작 앞"
            if why:
                plog.append((*base, 0, why, 0, 0, np.nan, np.nan))
                continue
            m = (pk["host"] >= plo) & (pk["host"] <= b)
            sel = {k: v[m] for k, v in pk.items()}
            seg_masks = {"pre": sel["host"] <= phi, "hold": sel["host"] >= a + SETTLE_S}
            n_pre, n_hold = int(seg_masks["pre"].sum()), int(seg_masks["hold"].sum())
            dts = [np.diff(sel["board"][mm]) for mm in seg_masks.values() if mm.sum() > 1]
            dt_med = float(np.median(np.concatenate(dts))) * 1e3 if dts else np.nan
            gap = float(max(d.max() for d in dts)) if len(dts) == 2 else np.nan
            if len(np.unique(sel["boot"])) > 1:
                why = "구간 안에서 재부팅"
            elif min(n_pre, n_hold) < 0.5 * (b - a - SETTLE_S) * 50:
                why = "패킷 부족"
            elif any((d <= 0).any() for d in dts):
                why = "보드 시각이 안 늘어남"
            elif gap > MAX_GAP_S:
                why = f"끊김 {gap:.2f} s"
            plog.append((*base, int(not why), why, n_pre, n_hold, dt_med, gap))
            if why:
                continue
            chans = branches(sel)
            for branch, x in chans.items():
                for proc in ("sg", "raw"):
                    seg = {s: Segment(sel["board"][mm], x[mm], branch, proc) for s, mm in seg_masks.items()}
                    for s, sg in seg.items():
                        for j in peaks(sg.spec):
                            f = FREQ[j] / 60
                            power = float(sg.spec[j])
                            if s == "pre":
                                ph = float(seg["hold"].power_at(f).sum())
                                ratio = ph / power if power > 0 else np.nan
                                label = 1 if ratio <= BREATH_MAX else 0 if ratio >= OTHER_MIN else -1
                            else:
                                ph, ratio, label = np.nan, np.nan, 0
                            rows.append((*base[:1], "미기록", group, link, i, hold_s, s, branch, proc, FREQ[j], power, ph, ratio, label,
                                         *sg.features(f)))
    tmp = done.with_suffix(".part")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\t".join(COLUMNS) + "\n")
        for r in rows:
            fh.write("\t".join(fmt(v) for v in r) + "\n")
    with open(UNITS / f"{uid}.pairs.tsv", "w", encoding="utf-8") as fh:
        fh.write("\t".join(PAIR_COLUMNS) + "\n")
        for r in plog:
            fh.write("\t".join(fmt(v) for v in r) + "\n")
    tmp.rename(done)
    return uid, f"{len(rows)} rows, pairs kept {sum(r[5] for r in plog)}/{len(plog)}"


def fmt(v):
    if isinstance(v, (float, np.floating)):
        return "nan" if not np.isfinite(v) else f"{v:.6g}"
    return str(v)


def with_long_holds():
    return [u[0] for u in unit_specs() if any(b - a >= MIN_HOLD_S for a, b, _ in u[3])]


if __name__ == "__main__":
    arg = sys.argv[1]
    if arg == "list":
        print("\n".join(with_long_holds()))
    elif arg == "all":
        with ProcessPoolExecutor(int(os.environ.get("V3_PROCS", "8"))) as pool:
            for uid, msg in pool.map(run, with_long_holds()):
                print(uid, msg, flush=True)
    else:
        print(*run(arg), flush=True)
